"""Wildcard look-ups and recursive searches for secret_reads.py. Reads names on disk and never opens a file.

    brace_words(word, budget)                  ->  the words the shell makes of `{a,b}` and `{1..3}`
    wildcard_hit(word, folder, budget)         ->  a listed path the wildcard matches, or None
    grep_words(argv, at), find_words(argv, at) ->  (roles of the words, Search or None)
    search_hit(search, folder, budget)         ->  a listed file the search would read, or None

Refused is raised when the answer is not clear from the text, or a limit is reached.

Spec: docs/features/git-guard-folder-checks-and-secret-reads.md, B-R2, "Search filters", "The rg rule" and
"Limits of the folder search". Looks for the names in secret_names.py only.
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import collections
import fnmatch
import os
import re
import time

from secret_names import is_listed
from shell_segments import program

MAX_ENTRIES = 50000   # both read at call time, one budget for the whole command line
MAX_SECONDS = 2.0
BRACE_BUDGET = 2000000    # characters written out of braces, for the whole command line
BRACE_STEP_COST = 100     # added for each word, so that many short words count too
MAX_SEQUENCE_TEXT = 40    # a longer `{..}` is not a sequence

# What a word of a step is to the secret check. A word without a role is a file word.
FILE, TEXT, PROGRAM, PICK, LEAVE = "file", "text", "program", "pick", "leave"

GO_ON = "name a smaller folder or add an exclude"
GIT_GO_ON = "drop --untracked or --no-index, or name a smaller folder"   # git grep has no exclude of its own
TOO_BIG = "too many files to check for secret names: " + GO_ON
UNCLEAR_FOLDER = ("the folder of this search is not clear from the text: write the folder out; if it is still "
                  "refused, " + GO_ON)
UNCLEAR_FILTER = "a filter of this search is not clear from the text: " + GO_ON + " written as a plain name"
TOO_MANY_BRACES = "too many brace alternatives to check for secret names: write the files out"

GREP_SHORT = "efABCmdD"
GREP_LONG = ("--regexp", "--file", "--after-context", "--before-context", "--context", "--max-count",
             "--directories", "--devices", "--label", "--binary-files", "--include", "--exclude",
             "--include-dir", "--exclude-dir")
RG_SHORT = "efgtTABCmMdEjr"
RG_LONG = ("--regexp", "--file", "--glob", "--iglob", "--type", "--type-not", "--type-add", "--type-clear",
           "--after-context", "--before-context", "--context", "--max-count", "--max-columns", "--max-depth",
           "--maxdepth", "--encoding", "--threads", "--replace", "--max-filesize", "--sort", "--sortr",
           "--ignore-file", "--pre", "--pre-glob", "--context-separator", "--field-match-separator",
           "--field-context-separator", "--path-separator", "--colors", "--color", "--engine",
           "--dfa-size-limit", "--regex-size-limit", "--hostname-bin", "--hyperlink-format", "--generate")
# These print no file text. The exception: --files next to --json, where a later --json cancels --files.
RG_NO_SEARCH = ("--version", "-V", "--help", "-h", "--type-list", "--files")
# Every long option of grep: it accepts any start of a name that fits only one of them.
GREP_LONG_NAMES = GREP_LONG + (
    "--recursive", "--dereference-recursive", "--basic-regexp", "--extended-regexp", "--fixed-strings",
    "--perl-regexp", "--ignore-case", "--invert-match", "--word-regexp", "--line-regexp", "--count",
    "--color", "--colour", "--files-with-matches", "--files-without-match", "--only-matching", "--quiet",
    "--silent", "--no-messages", "--byte-offset", "--with-filename", "--no-filename", "--line-number",
    "--line-buffered", "--initial-tab", "--null", "--null-data", "--text", "--decompress", "--mmap",
    "--help", "--version")
GREP_NUMBER_ONLY = ("--context",)   # its value is optional, so only a number is taken as one
GREP_RECURSIVE = ("-r", "-R", "--recursive", "--dereference-recursive")
GREP_DIRECTORIES = ("-d", "--directories")
KNOWN_VALUES = ("-e", "--regexp", "-f", "--file")   # their separate value is never a folder
GIT_GREP_SHORT = "efABCm"
GIT_GREP_LONG = ("--max-count", "--max-depth", "--threads", "--context", "--after-context",
                 "--before-context")
FIND_LEADING = ("-H", "-L", "-P", "-E", "-X", "-d", "-s", "-x")
FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")
FIND_NOT = ("!", "-not")
FIND_OR = ("-o", "-or", ",")
FIND_NEVER_READS = ("rm", "rmdir", "unlink", "chmod", "chown", "chgrp", "ls", "du", "stat", "touch")
RECURSE_WORDS = ("recurse", "--directories=recurse", "-drecurse")

VAR_REF_RE = re.compile(r"\$\{[^}]*\}|\$[A-Za-z_]\w*|\$[0-9?*#@!$-]")
VAR_BEFORE_DOT_RE = re.compile(r"(?:%s)(?=\.)" % VAR_REF_RE.pattern)
WILDCARD_RE = re.compile(r"[*?]|\[[^\]/]+\]")
SEQUENCE_RE = re.compile(r"^(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.(-?\d+))?$")
BRACE_CHOICE_RE = re.compile(r"[{,]([^{},]*)")
# A bracket expression; `[[:alpha:]]` holds a second pair that fnmatch does not read.
BRACKET_RE = re.compile(r"\[[!^]?\]?(?:[^\[\]]|\[[:.=]\w+[:.=]\])*\]")
QUERY_RE = re.compile(r"\?[\w.%+\[\]-]+=.*")            # `?name=value` of a web address
PATHSPEC_RE = re.compile(r"^:(?:\(([^)]*)\)|([!^/]*):?)(.*)$", re.DOTALL)
RECURSIVE_FLAG_RE = re.compile(r"^(-[A-Za-z]*[rR][A-Za-z]*|--recursive)$")
UNCLEAR_CHARS = frozenset("{[\\, $`")

# flag: "-x" or "--long"; value: its value or None; at: index of the word that holds the value;
# raw: the option word without a joined `=value`; separate: the value is a word of its own
Option = collections.namedtuple("Option", "flag value at raw separate")
# paths: the folder words; add_current: the current folder may be searched too; reads(name, path as typed)
# and skips(name): what the filters leave; base: the folder word of `git -C`; shallow: plain grep, which
# reads only the folders it is given, one level of them; pipes: with no folder it reads a pipe (rg);
# git: the words are git pathspecs
Search = collections.namedtuple("Search", "paths add_current reads skips base shallow pipes git",
                                defaults=(False, False, False))


class Refused(Exception):
    """The command is refused; the message is the one-line reason."""


class Budget:
    def __init__(self):
        self.left = MAX_ENTRIES
        self.brace_left = BRACE_BUDGET
        self.deadline = time.monotonic() + MAX_SECONDS

    def spend(self):
        self.left -= 1
        if self.left < 0 or time.monotonic() >= self.deadline:
            raise Refused(TOO_BIG)


def _entries(folder, budget):
    """The entries of a folder, each counted. An unreadable folder has none: the command cannot read it."""
    try:
        with os.scandir(folder) as found:
            for entry in found:
                budget.spend()
                yield entry
    except OSError:
        return


# ------------------------------------------------------------------ braces

def _sequence(body):
    """The choices of `1..9` or `a..c`, or None when the body is no sequence."""
    found = SEQUENCE_RE.match(body)
    if not found:
        return None
    first, last, step = found.groups()
    letters = first.isalpha()
    if letters != last.isalpha():
        return None
    start, stop = (ord(first), ord(last)) if letters else (int(first), int(last))
    size, way = abs(int(step or 1)) or 1, 1 if stop >= start else -1
    numbers = range(start, stop + way, size * way)
    if letters:
        return (chr(number) for number in numbers)
    padded = any(re.match(r"-?0\d", end) for end in (first, last))
    width = max(len(first), len(last)) if padded else 0
    return (str(number).zfill(width) for number in numbers)


def _choices(word, start, end, commas):
    """What the group from `{` at start to `}` at end stands for, or None when the shell leaves it as it is."""
    if commas:
        edges = [start] + commas + [end]
        return (word[left + 1:right] for left, right in zip(edges, edges[1:]))
    return _sequence(word[start + 1:end]) if end - start <= MAX_SEQUENCE_TEXT else None


def _first_group(word):
    """(start, end, choices) of the first group that closes and expands, or None. One pass over the word."""
    opened, last_space = [], -1
    for i, ch in enumerate(word):
        if ch == "{":
            opened.append((i, []))
        elif ch == "," and opened:
            opened[-1][1].append(i)
        elif ch.isspace():
            last_space = i
        elif ch == "}" and opened:
            start, commas = opened.pop()
            # A space inside means the braces were quoted; `${x}` is a variable.
            if last_space > start or word[start - 1:start] == "$":
                continue
            choices = _choices(word, start, i, commas)
            if choices is not None:
                return start, i + 1, choices
    return None


def _filled_in(word, start, end, choices):
    return (word[:start] + choice + word[end:] for choice in choices)


def _is_hidden(path):
    return any(part.startswith(".") and part not in (".", "..") for part in path.split("/"))


def _says_env_or_secret(path):
    lowered = path.lower()
    return "env" in lowered or "secret" in lowered


def _could_be_secret(word):
    return _is_hidden(word) or _says_env_or_secret(word)


def brace_words(word, budget, strict=False):
    """The words the shell makes of a word with braces. Past the budget the rest is not written out: that
    refuses a search (strict), and any other word only when it could hold a listed name."""
    if "{" not in word:
        yield word
        return
    waiting = [iter((word,))]   # one level per group, so nothing recurses
    while waiting:
        current = next(waiting[-1], None)
        if current is None:
            waiting.pop()
            continue
        budget.brace_left -= len(current) + BRACE_STEP_COST
        if budget.brace_left < 0:
            if strict or any(_could_be_secret(part) for part in [word] + BRACE_CHOICE_RE.findall(word)):
                raise Refused(TOO_MANY_BRACES)
            return
        group = _first_group(current)
        if group is None:
            yield current
        else:
            waiting.append(_filled_in(current, *group))


# ------------------------------------------------------------------ paths and wildcards

def without_substitutions(word):
    """The word with every `$(...)` and backtick substitution taken out."""
    kept, depth, ticked, i = [], 0, False, 0
    while i < len(word):
        ch = word[i]
        if ch == "`":
            ticked = not ticked
        elif word.startswith("$(", i):
            depth += 1
            i += 1
        elif depth:
            depth += {"(": 1, ")": -1}.get(ch, 0)
        elif not ticked:
            kept.append(ch)
        i += 1
    return "".join(kept)


def has_wildcard(word):
    return bool(WILDCARD_RE.search(VAR_REF_RE.sub("", word)))


def _is_unclear_path(word):
    return "$" in word or "`" in word or re.match(r"~[^/]", word) is not None


def resolve(word, folder):
    """The full path a written-out word names from `folder`, or None when the text does not give it."""
    if _is_unclear_path(word):
        return None
    path = os.path.expanduser(word)
    if os.path.isabs(path):
        return path
    return None if folder is None else os.path.join(folder, path)


def _below(folders, budget):
    """The folders and every folder under them, hidden ones left out, as `**/` matches."""
    found = list(folders)
    for folder in found:  # grows while it is walked
        found.extend(entry.path for entry in _entries(folder, budget)
                     if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False))
    return found


def _fnmatch_part(part):
    """A path part as fnmatch reads it: a `[[:alpha:]]` class counts as any one character."""
    part = BRACKET_RE.sub(lambda found: "?" if "[:" in found.group(0) else found.group(0), part)
    return part.replace("[^", "[!")


def _fill(folders, part, budget):
    if not has_wildcard(part):
        return [path for path in (os.path.join(f, part) for f in folders) if os.path.lexists(path)]
    try:
        pattern = re.compile(fnmatch.translate(_fnmatch_part(part)), re.IGNORECASE)
    except re.error:  # a range such as [z-a]: the shell matches no name with it either
        return []
    return [entry.path
            for folder in folders for entry in _entries(folder, budget)
            if pattern.match(entry.name) and (part.startswith(".") or not entry.name.startswith("."))]


def expand(word, folder, budget):
    """The paths on disk that a wildcard word matches, its braces already written out. A `..` is left in, so
    that it means what it means to the system behind a link."""
    path = os.path.expanduser(word)
    found = ["/" if os.path.isabs(path) else folder]
    parts = [part for part in path.split("/") if part]
    for number, part in enumerate(parts):
        deep = part == "**" and number + 1 < len(parts)
        found = _below(found, budget) if deep else _fill(found, part, budget)
    return found


def _wildcard_paths(word):
    """(path, its parts that hold a wildcard) for each path written in a word with an unclear folder. Spaces
    split too, so that the `*` of a query or a sentence stands alone."""
    # A variable in front of a dot, as in `$f.test.ts`, stands for the start of the name: no dot file.
    named = VAR_BEFORE_DOT_RE.sub("_", without_substitutions(word))
    for piece in VAR_REF_RE.sub("", named).split():
        parts = [QUERY_RE.sub("", part) for part in piece.split("/")]
        wild = [part for part in parts if WILDCARD_RE.search(part)]
        if wild:
            yield "/".join(parts), wild


def wildcard_hit(word, folder, budget):
    if resolve(word, folder) is None:
        # `env` or `secret` anywhere in the path counts; a leading dot only where the wildcard is.
        if any(_says_env_or_secret(path) or any(map(_is_hidden, wild)) for path, wild in _wildcard_paths(word)):
            raise Refused("the folder of a wildcard that could match a secret file is not clear from the "
                          "text: write the folder out")
        return None
    return next((path for path in expand(word, folder, budget) if is_listed(path)), None)


# ------------------------------------------------------------------ the options of a search

def _full_flag(flag, long_names):
    """grep takes the start of a long option for the whole name, when only one fits."""
    if flag in long_names:
        return flag
    fitting = [name for name in long_names if name.startswith(flag)]
    return fitting[0] if len(fitting) == 1 else flag


def read_options(argv, start, short_values, long_values, long_names=(), number_only=()):
    """(options, indexes of the other words). A value may be joined to its option or be the next word."""
    options, others = [], []
    i = start
    while i < len(argv):
        word = argv[i]
        if word == "--":
            others.extend(range(i + 1, len(argv)))
            break
        if word.startswith("--"):
            typed, equals, value = word.partition("=")
            flag = _full_flag(typed, long_names)
            separate = (not equals and flag in long_values and i + 1 < len(argv)
                        and (flag not in number_only or argv[i + 1].isdigit()))
            if separate:
                i += 1
                value = argv[i]
            options.append(Option(flag, value if equals or separate else None, i, typed, separate))
        elif word.startswith("-") and len(word) > 1:
            i = _read_short(argv, i, short_values, options)
        else:
            others.append(i)
        i += 1
    return options, others


def _read_short(argv, i, short_values, options):
    """Add the options of one `-abc` word; return the index of the last word used."""
    word = argv[i]
    for place in range(1, len(word)):
        flag = "-" + word[place]
        if word[place] not in short_values:
            options.append(Option(flag, None, i, word, False))
            continue
        rest = word[place + 1:]
        if not rest and i + 1 < len(argv):
            options.append(Option(flag, argv[i + 1], i + 1, word, True))
            return i + 1
        options.append(Option(flag, rest or None, i, word, False))
        break
    return i


def _plain(pattern):
    if UNCLEAR_CHARS.intersection(pattern) or pattern.endswith("/"):
        raise Refused(UNCLEAR_FILTER)
    return pattern


def _any_match(name, patterns):
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def _any_match_folded(name, patterns):
    return any(fnmatch.fnmatchcase(name.lower(), pattern.lower()) for pattern in patterns)


def _picked(pattern):
    """A filter that picks files is compared by the part behind the last `/`."""
    return pattern.rsplit("/", 1)[-1]


def _leaving(patterns):
    """A filter that leaves files out does not count when it holds a `/`."""
    return [pattern for pattern in patterns if "/" not in pattern]


def _grep_filters(options):
    values = {"--include": [], "--exclude": [], "--exclude-dir": []}
    for option in options:
        if option.flag in values and option.value is not None:
            if option.value.startswith("!"):
                raise Refused(UNCLEAR_FILTER)
            values[option.flag].append(_plain(option.value))
    # The two greps on this Mac answer --include next to --exclude differently.
    if values["--include"] and values["--exclude"]:
        raise Refused(UNCLEAR_FILTER)
    includes = values["--include"]
    picks = [_picked(pattern) for pattern in includes]
    files, folders = _leaving(values["--exclude"]), _leaving(values["--exclude-dir"])

    def reads(name, typed):
        # The Mac's grep also matches --include against the whole path as it was typed.
        picked = not picks or _any_match_folded(name, picks) or _any_match_folded(typed, includes)
        return picked and not _any_match(name, files)

    return reads, lambda name: _any_match(name, folders)


def _rg_filters(options):
    """Only one `!` glob, alone among filters, leaves anything out (the rg rule)."""
    globs = [o for o in options if o.flag in ("-g", "--glob", "--iglob") and o.value is not None]
    for glob in globs:
        _plain(glob.value)
    other = any(o.flag in ("-t", "-T", "--glob-case-insensitive", "--ignore-file", "--iglob")
                or o.flag.startswith("--type") or (o.flag == "-g" and o.raw != "-g") for o in options)
    left_out = []
    if len(globs) == 1 and not other and globs[0].value.startswith("!"):
        left_out = _leaving([globs[0].value[1:]])
    # rg's glob drops folders of that name as well as files.
    return (lambda name, typed: not _any_match(name, left_out)), (lambda name: _any_match(name, left_out))


def _adds_current(options, known_values=KNOWN_VALUES):
    """True when an option has its value as a separate word, which can look like a folder."""
    for option in options:
        known = option.flag in known_values or (
            option.flag in ("-g", "--glob") and (option.value or "").startswith("!"))
        if option.separate and not known:
            return True
    return False


def _search_roles(options, others, has_pattern):
    roles = {}
    if has_pattern and others and not any(o.flag in ("-e", "--regexp", "-f", "--file") for o in options):
        roles[others.pop(0)] = TEXT
    for option in options:
        if option.flag in ("-e", "--regexp"):
            roles[option.at] = TEXT
        elif option.flag in ("--exclude", "--exclude-dir"):
            roles[option.at] = LEAVE
        elif option.flag in ("-g", "--glob") and (option.value or "").startswith("!"):
            roles[option.at] = LEAVE
        elif option.flag in ("--include", "-g", "--glob", "--iglob"):
            roles[option.at] = PICK
    return roles


def _read_all(name, typed):
    return True


def _skip_none(name):
    return False


def _rg_words(argv, at):
    options, others = read_options(argv, at + 1, RG_SHORT, RG_LONG)
    flags = {option.flag for option in options}
    roles = _search_roles(options, others, "--files" not in flags)
    cancelled = "--files" in flags and "--json" in flags   # --files then no longer counts as printing no text
    if flags.intersection(RG_NO_SEARCH) - ({"--files"} if cancelled else set()):
        return roles, None
    reads, skips = _rg_filters(options)
    paths = [argv[i] for i in others]
    # Cancelled, the first word is a pattern and no folder: the current folder may be searched as well.
    add_current = cancelled or _adds_current(options)
    return roles, Search(paths, add_current, reads, skips, None, pipes=True)


def grep_words(argv, at):
    """Roles and search of a grep, egrep, fgrep, rgrep or rg step whose command word is argv[at]."""
    command = argv[at]
    name = command.rsplit("/", 1)[-1].lower()
    if name == "rg":
        return _rg_words(argv, at)
    options, others = read_options(argv, at + 1, GREP_SHORT, GREP_LONG, GREP_LONG_NAMES, GREP_NUMBER_ONLY)
    flags = {option.flag for option in options}
    roles = _search_roles(options, others, True)
    directories = {option.value for option in options if option.flag in GREP_DIRECTORIES}
    recursive = name == "rgrep" or bool(flags.intersection(GREP_RECURSIVE)) or "recurse" in directories
    # Only the bare word is Claude's own `grep`, which reads a folder without -r; the others say
    # "Is a directory".
    shallow = not recursive and command == "grep" and "skip" not in directories
    if not (recursive or shallow):
        return roles, None
    try:
        reads, skips = _grep_filters(options)
    except Refused:
        if recursive:
            raise
        reads, skips = _read_all, _skip_none   # a plain grep of files is not refused for its filters
    paths = [argv[i] for i in others]
    add_current = recursive and _adds_current(options, KNOWN_VALUES + GREP_DIRECTORIES)
    return roles, Search(paths, add_current, reads, skips, None, shallow=shallow)


def git_grep_words(argv, at, base):
    """The same for `git grep`, argv[at] being `grep`. Only --no-index and --untracked read the folder."""
    options, others = read_options(argv, at + 1, GIT_GREP_SHORT, GIT_GREP_LONG)
    roles = _search_roles(options, others, True)
    if not any(option.flag in ("--no-index", "--untracked") for option in options):
        return roles, None
    paths = [argv[i] for i in others]
    return roles, Search(paths, _adds_current(options), _read_all, _skip_none, base, git=True)


# ------------------------------------------------------------------ find

def _exec_end(argv, start):
    for i in range(start, len(argv)):
        if argv[i] == ";" or (argv[i] == "+" and argv[i - 1] == "{}"):
            return i
    return len(argv)


def _find_filters(picks, left_out):
    for pattern in picks + left_out:
        _plain(pattern)
    picks = [_picked(pattern) for pattern in picks]
    left_out = _leaving(left_out)
    return lambda name, typed: (all(_any_match_folded(name, [pick]) for pick in picks)
                                and not _any_match(name, left_out))


def find_words(argv, at):
    """(roles, Search or None, the spans of the -exec commands) of a find step."""
    i, paths = at + 1, []
    while i < len(argv) and argv[i] in FIND_LEADING:
        i += 1
    while i < len(argv) and not argv[i].startswith("-") and argv[i] not in ("(", ")", "!", ","):
        paths.append(argv[i])
        i += 1
    roles, spans, picks, left_out = {}, [], [], []
    counts, negated = True, False
    while i < len(argv):
        word = argv[i]
        if word in FIND_EXEC:
            end = _exec_end(argv, i + 1)
            spans.append((i + 1, end))
            i, negated = end + 1, False
            continue
        if word in FIND_OR or word == "--" or (word == "(" and negated):
            counts = False
        if word in ("-name", "-iname") and i + 1 < len(argv):
            roles[i + 1] = LEAVE if negated else PICK
            # Behind the first -exec a filter no longer decides what that command is handed.
            if not spans and not negated:
                picks.append(argv[i + 1])
            elif not spans and word == "-name":
                left_out.append(argv[i + 1])
            i += 1
        negated = not negated if word in FIND_NOT else False
        i += 1
    readers = [(start, end) for start, end in spans
               if start < end and program(argv[start]) not in FIND_NEVER_READS]
    if not readers:
        return roles, None, spans
    # A command that walks folders itself reads what find's filters did not hand to it.
    walks = any(RECURSIVE_FLAG_RE.match(argv[j]) or argv[j] in RECURSE_WORDS + ("rg", "find", "tar")
                for start, end in readers for j in range(start, end))
    reads = _find_filters(picks, left_out) if counts and not walks else _read_all
    return roles, Search(paths, False, reads, _skip_none, None), spans


# ------------------------------------------------------------------ the search itself

def pathspec(word):
    """(leaves files out, counted from the repository top, the path) of a git word that starts with `:`."""
    found = PATHSPEC_RE.match(word)
    if not found:
        return None
    long_form, short_form, path = found.groups()
    words, signs = (long_form or "").split(","), short_form or ""
    return "exclude" in words or "!" in signs or "^" in signs, "top" in words or "/" in signs, path


def _repository_top(folder):
    while folder:
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        parent = os.path.dirname(folder)
        folder = parent if parent != folder else None
    return None


def _roots_of(word, search, base, budget):
    """[(path, path as typed)] that one folder word of a search stands for."""
    spec = pathspec(word) if search.git else None
    if spec:
        leaves_out, from_top, word = spec
        if leaves_out:
            return []
        if from_top:
            base = _repository_top(base)
            if base is None:
                raise Refused(UNCLEAR_FOLDER)
        word = word or "."
    full = resolve(word, base)
    if full is None:
        # A plain grep reads an unclear word as one file, unless it can only be a folder.
        folder_for_sure = not _is_unclear_path(word) and (word in (".", "..") or word.endswith("/"))
        if search.shallow and not folder_for_sure:
            return []
        raise Refused(UNCLEAR_FOLDER)
    if has_wildcard(word):
        absolute = os.path.isabs(os.path.expanduser(word))
        return [(match, match if absolute else os.path.relpath(match, base))
                for match in expand(word, base, budget)]
    return [(full, word)] if os.path.exists(full) else []


def _search_roots(search, folder, budget):
    base = folder if search.base is None else resolve(search.base, folder)
    roots = []
    for word in search.paths:
        for alternative in brace_words(word, budget, strict=True):
            roots.extend(_roots_of(alternative, search, base, budget))
    if not search.shallow and (search.add_current or not roots):
        if base is None:
            raise Refused(UNCLEAR_FOLDER)
        roots.append((base, "."))
    # realpath, not normpath: behind a link `..` is the parent of the link's target.
    return list(dict.fromkeys((os.path.realpath(path), typed) for path, typed in roots))


def _walk(root, typed, search, budget):
    if os.path.isfile(root):
        return root if is_listed(root) and search.reads(os.path.basename(root), typed) else None
    if is_listed(root):
        return root
    folders = collections.deque([(root, typed.rstrip("/"))])
    while folders:
        folder, shown = folders.popleft()
        for entry in _entries(folder, budget):
            path = shown + "/" + entry.name
            if entry.is_dir(follow_symlinks=False):
                if not search.shallow and not search.skips(entry.name):
                    folders.append((entry.path, path))
            elif is_listed(entry.path) and search.reads(entry.name, path):
                return entry.path
    return None


def search_hit(search, folder, budget):
    try:
        return _first_hit(search, folder, budget)
    except Refused as refused:
        if not search.git:
            raise
        raise Refused(str(refused).replace(GO_ON, GIT_GO_ON)) from None


def _first_hit(search, folder, budget):
    for root, typed in _search_roots(search, folder, budget):
        if search.shallow and not os.path.isdir(root):
            continue   # a file a plain grep names is checked by its name
        hit = _walk(root, typed, search, budget)
        if hit:
            return hit
    return None
