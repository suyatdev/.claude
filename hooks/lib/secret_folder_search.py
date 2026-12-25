"""Wildcard look-ups and recursive searches for secret_reads.py. Reads names on disk and never opens a file.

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

MAX_ENTRIES = 50000   # both read at call time, one budget for the whole command line
MAX_SECONDS = 2.0

# What a word of a step is to the secret check. A word without a role is a file word.
FILE, TEXT, PROGRAM, PICK, LEAVE = "file", "text", "program", "pick", "leave"

GO_ON = "name a smaller folder or add an exclude"
TOO_BIG = "too many files to check for secret names: " + GO_ON
UNCLEAR_FOLDER = "the folder of this search is not clear from the text: " + GO_ON
UNCLEAR_FILTER = "a filter of this search is not clear from the text: " + GO_ON + " written as a plain name"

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
RG_NO_SEARCH = ("--version", "-V", "--help", "-h", "--type-list")
GIT_GREP_SHORT = "efABCm"
GIT_GREP_LONG = ("--max-count", "--max-depth", "--threads", "--context", "--after-context",
                 "--before-context")
FIND_LEADING = ("-H", "-L", "-P", "-E", "-X", "-d", "-s", "-x")
FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")
FIND_NOT = ("!", "-not")
FIND_OR = ("-o", "-or", ",")

VAR_REF_RE = re.compile(r"\$\{[^}]*\}|\$[\w?*#@!$-]")
WILDCARD_RE = re.compile(r"[*?]|\[[^\]/]+\]")
BRACES_RE = re.compile(r"(?<!\$)\{([^{}]*,[^{}]*)\}")
MAX_BRACE_WORDS = 64
RECURSIVE_FLAG_RE = re.compile(r"^(-[A-Za-z]*[rR][A-Za-z]*|--recursive)$")
UNCLEAR_CHARS = frozenset("{[\\, $`")

# flag: "-x" or "--long"; value: its value or None; at: index of the word that holds the value;
# raw: the option word without a joined `=value`; separate: the value is a word of its own
Option = collections.namedtuple("Option", "flag value at raw separate")
# paths: the folder words; add_current: the current folder may be searched too; reads/skips: what the
# filters leave; base: the folder word of `git -C`
Search = collections.namedtuple("Search", "paths add_current reads skips base")


class Refused(Exception):
    """The command is refused; the message is the one-line reason."""


class Budget:
    def __init__(self):
        self.left = MAX_ENTRIES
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


# ------------------------------------------------------------------ paths and wildcards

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


def _braces(word):
    words, done = [word], []
    while words and len(words) + len(done) <= MAX_BRACE_WORDS:
        current = words.pop()
        found = BRACES_RE.search(current)
        if not found:
            done.append(current)
            continue
        head, tail = current[:found.start()], current[found.end():]
        words.extend(head + choice + tail for choice in found.group(1).split(","))
    return done + words


def _below(folders, budget):
    """The folders and every folder under them, hidden ones left out, as `**/` matches."""
    found = list(folders)
    for folder in found:  # grows while it is walked
        found.extend(entry.path for entry in _entries(folder, budget)
                     if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False))
    return found


def _fill(folders, part, budget):
    if not has_wildcard(part):
        return [path for path in (os.path.join(f, part) for f in folders) if os.path.lexists(path)]
    try:
        pattern = re.compile(fnmatch.translate(part.replace("[^", "[!")), re.IGNORECASE)
    except re.error:  # a range such as [z-a]: the shell matches no name with it either
        return []
    return [entry.path
            for folder in folders for entry in _entries(folder, budget)
            if pattern.match(entry.name) and (part.startswith(".") or not entry.name.startswith("."))]


def expand(word, folder, budget):
    """The paths on disk that a wildcard word matches."""
    matches = []
    for alternative in _braces(word):
        path = os.path.expanduser(alternative)
        found = ["/" if os.path.isabs(path) else folder]
        parts = [part for part in path.split("/") if part]
        for number, part in enumerate(parts):
            deep = part == "**" and number + 1 < len(parts)
            found = _below(found, budget) if deep else _fill(found, part, budget)
        matches.extend(os.path.normpath(match) for match in found)
    return matches


def _could_be_secret(word):
    lowered = word.lower()
    hidden = any(part.startswith(".") and part not in (".", "..") for part in word.split("/"))
    return hidden or "env" in lowered or "secret" in lowered


def wildcard_hit(word, folder, budget):
    if _is_unclear_path(word) or resolve(word, folder) is None:
        if _could_be_secret(word):
            raise Refused("the folder of a wildcard that could match a secret file is not clear from the "
                          "text: write the folder out")
        return None
    return next((path for path in expand(word, folder, budget) if is_listed(path)), None)


# ------------------------------------------------------------------ the options of a search

def read_options(argv, start, short_values, long_values):
    """(options, indexes of the other words). A value may be joined to its option or be the next word."""
    options, others = [], []
    i = start
    while i < len(argv):
        word = argv[i]
        if word == "--":
            others.extend(range(i + 1, len(argv)))
            break
        if word.startswith("--"):
            flag, equals, value = word.partition("=")
            separate = not equals and flag in long_values and i + 1 < len(argv)
            if separate:
                i += 1
                value = argv[i]
            options.append(Option(flag, value if equals or separate else None, i, flag, separate))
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
    picks = [_picked(pattern) for pattern in values["--include"]]
    files, folders = _leaving(values["--exclude"]), _leaving(values["--exclude-dir"])
    return (lambda name: (not picks or _any_match_folded(name, picks)) and not _any_match(name, files),
            lambda name: _any_match(name, folders))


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
    return (lambda name: not _any_match(name, left_out)), (lambda name: _any_match(name, left_out))


def _adds_current(options):
    """True when an option has its value as a separate word, which can look like a folder."""
    for option in options:
        known = option.flag in ("-e", "--regexp", "-f", "--file") or (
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


def grep_words(argv, at):
    """Roles and search of a grep, egrep, fgrep, rgrep or rg step whose command word is argv[at]."""
    name = argv[at].rsplit("/", 1)[-1].lower()
    is_rg = name == "rg"
    options, others = read_options(argv, at + 1, RG_SHORT if is_rg else GREP_SHORT,
                                   RG_LONG if is_rg else GREP_LONG)
    flags = {option.flag for option in options}
    roles = _search_roles(options, others, not (is_rg and "--files" in flags))
    if is_rg:
        searches = not flags.intersection(RG_NO_SEARCH)
    else:
        searches = name == "rgrep" or bool(flags & {"-r", "-R", "--recursive", "--dereference-recursive"})
    if not searches:
        return roles, None
    reads, skips = (_rg_filters if is_rg else _grep_filters)(options)
    paths = [argv[i] for i in others]
    return roles, Search(paths, _adds_current(options), reads, skips, None)


def git_grep_words(argv, at, base):
    """The same for `git grep`, argv[at] being `grep`. Only --no-index and --untracked read the folder."""
    options, others = read_options(argv, at + 1, GIT_GREP_SHORT, GIT_GREP_LONG)
    roles = _search_roles(options, others, True)
    if not any(option.flag in ("--no-index", "--untracked") for option in options):
        return roles, None
    paths = [argv[i] for i in others]
    return roles, Search(paths, _adds_current(options), lambda name: True, lambda name: False, base)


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
    return lambda name: (all(_any_match_folded(name, [pick]) for pick in picks)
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
            if not negated:
                picks.append(argv[i + 1])
            elif word == "-name":
                left_out.append(argv[i + 1])
            i += 1
        negated = not negated if word in FIND_NOT else False
        i += 1
    if not spans:
        return roles, None, spans
    # A command that walks folders itself reads what find's filters did not hand to it.
    walks = any(RECURSIVE_FLAG_RE.match(argv[j]) or argv[j] in ("rg", "find", "tar")
                for start, end in spans for j in range(start, end))
    reads = _find_filters(picks, left_out) if counts and not walks else lambda name: True
    return roles, Search(paths, False, reads, lambda name: False, None), spans


# ------------------------------------------------------------------ the search itself

def _walk(root, search, budget):
    if os.path.isfile(root):
        return root if is_listed(root) and search.reads(os.path.basename(root)) else None
    if is_listed(root):
        return root
    folders = collections.deque([root])
    while folders:
        for entry in _entries(folders.popleft(), budget):
            if entry.is_dir(follow_symlinks=False):
                if not search.skips(entry.name):
                    folders.append(entry.path)
            elif is_listed(entry.path) and search.reads(entry.name):
                return entry.path
    return None


def _search_roots(search, folder, budget):
    base = folder if search.base is None else resolve(search.base, folder)
    roots = []
    for word in search.paths:
        full = resolve(word, base)
        if full is None:
            raise Refused(UNCLEAR_FOLDER)
        if has_wildcard(word):
            roots.extend(expand(word, base, budget))
        elif os.path.exists(full):
            roots.append(full)
    if search.add_current or not roots:
        if base is None:
            raise Refused(UNCLEAR_FOLDER)
        roots.append(base)
    return list(dict.fromkeys(os.path.normpath(root) for root in roots))


def search_hit(search, folder, budget):
    for root in _search_roots(search, folder, budget):
        hit = _walk(root, search, budget)
        if hit:
            return hit
    return None
