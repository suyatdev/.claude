"""The B1 checks on a command's text that secret-command-guard runs after its ten patterns.

    refusal(command, cwd)  ->  None, or a one-line reason

It reads redirect targets, variables, `for` lists, quoted program text, heredocs and here-strings fed to a shell
or interpreter, braces, wildcards, `cd` and searches. Words that are only writing (commit messages, search
patterns, `echo` text and so on) are left alone. There is no reader of its own: words come from the shared lexer.

A command that NAMES a file is refused for the names in secret_names.py and for the older names that
classify-secret-command.py knows. Wildcards and folder searches look for the first kind only.

Spec: docs/features/git-guard-folder-checks-and-secret-reads.md, B-R2 and "Contract, Part B".
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import bisect
import collections
import importlib.util
import itertools
import os
import re

from secret_folder_search import (FILE, GIT_GO_ON, LEAVE, PICK, PROGRAM, TEXT, Budget, Refused, brace_words,
                                  find_words, git_grep_words, grep_words, has_wildcard, pathspec, read_options,
                                  resolve, search_hit, wildcard_hit, without_substitutions)
from secret_names import is_listed
from shell_segments import ASSIGN_RE, OPS, WRAPPERS, _is_redirect, _lex, program


def _older_names():
    """classify-secret-command.py's own matcher, so its patterns are written only once."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "classify-secret-command.py")
    spec = importlib.util.spec_from_file_location("classify_secret_command", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.matches_dotfile


older_label = _older_names()

# `<<MARK`, `<<-MARK`, `<<'MARK'`; not `<<<` and not the shift in `1<<2`.
HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(?:'([^'\n]+)'|\"([^\"\n]+)\"|\\?([A-Za-z_][\w.-]*))")
SPACED_QUOTES_RE = re.compile(r"'[^']*\s[^']*'|\"[^\"]*\s[^\"]*\"")
LINE_WORDS_RE = re.compile(r"[\s;&|()<>{}=`$'\"]+")
SHELL_RE = re.compile(r"^(sh|bash|zsh|dash|ksh|csh|tcsh|fish)$")
INTERPRETER_RE = re.compile(r"^(python[0-9.]*|node|nodejs|deno|bun|ruby|perl|php|lua|osascript|rscript|swift|"
                            r"tclsh)$")
FED_BY_HEREDOC = ("ssh", "source", "eval", "stdin")
QUOTED_RE = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"|`([^`\n]*)`")
PROGRAM_WORDS_RE = re.compile(r"[\s;&|<>\"'`]+")
NAME_PARTS_RE = re.compile(r"[=@:,]")   # `--env-file=x`, `f=@x`, `<rev>:<path>`, `a,b`
# perl `qx(...)` and ruby `%x(...)` run a shell command, so their delimiters end a word.
SHELL_QUOTE_RE = re.compile(r"(?<![A-Za-z0-9_])(?:qx|%x)(?=[^\w\s])")
SHELL_QUOTE_SPLIT_RE = re.compile(r"[\s;&|<>\"'`(){}\[\]!#]+")
# `${X:-word}`, `${X-word}`, `${X:=word}`, `${X:+word}`: the shell may hand over the word.
DEFAULT_RE = re.compile(r"\$\{\w+(?:\[[^\]{}]*\])?:?[-=+]([^{}]*)\}")
MAX_NESTED_DEFAULTS = 8
SETTER_RE = re.compile(r"^([A-Za-z_]\w*)(?:\[[^\]]*\])?\+?=")
NAME_RE = re.compile(r"^([A-Za-z_]\w*)(?:\?.*)?$")   # `read "name?prompt"` of zsh
REFERENCE_RE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
ZSH_SUFFIXES = (":", "[")   # `$W:h` is a modifier and `$W[1]` a subscript in zsh; `${W}:h` is neither
MAX_FILLED_CHARS = 4096     # a word that would grow past this is not filled in: it stays unclear
NOT_PLAIN = frozenset("$`*?[{ \t\n")
SHELL_CODE_RE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
CODE_RE = re.compile(r"^-[A-Za-z]*[ceE]$")
CODE_LONG = ("--eval", "--command", "--print")
CODE_BY_PROGRAM = {"node": "-p", "php": "-r"}

KEYWORDS = ("do", "then", "else", "elif", "if", "while", "until", "!")
# Words that run the command behind them, with the options of theirs that take a separate value.
WRAPPER_VALUES = {
    "sudo": ("-u", "-g", "-h", "-p", "-C", "-D"), "env": ("-u", "-C"), "nice": (), "stdbuf": (),
    "xargs": ("-I", "-n", "-P", "-L", "-s", "-E", "-J", "-R", "-S", "-a", "-d"),
    "timeout": ("-s", "-k"), "gtimeout": ("-s", "-k"), "noglob": (), "caffeinate": ("-t", "-w"), "time": ("-o",),
}
SSH_VALUE_LETTERS = "bcDeEFIiJLlmOopPQRSWw"
PIPES = ("|", "|&")
SUBSHELLING = PIPES + ("&",)   # a step in front of one of these sets nothing for the rest of the line
DECLARING = ("export", "declare", "typeset", "local", "readonly", "let")
READING_NAMES = ("read", "unset", "getopts", "mapfile", "readarray", "vared")
BLOCK_OPENERS = ("if", "for", "while", "until", "case", "select")
BLOCK_CLOSERS = ("fi", "done", "esac")
MAX_EXEC_COMMANDS = 64   # -exec commands of one find, nested ones included
MAX_SHOWN = 80
SHOWN_HEAD = 20

EXEC_WORDS = ("-exec", "-execdir", "-ok", "-okdir")
OPEN, CLOSE, STEP = "open", "close", "step"


# ------------------------------------------------------------------ heredocs

def _names_runner(words):
    names = [program(word) for word in words]
    return any(SHELL_RE.match(n) or INTERPRETER_RE.match(n) or n in FED_BY_HEREDOC for n in names)


def _feeds_program(line):
    """True when a shell or an interpreter stands on the line that starts a heredoc."""
    return _names_runner(LINE_WORDS_RE.split(SPACED_QUOTES_RE.sub(" ", line)))


def _lines_by_text(lines):
    """For each text, the numbers of its lines, in order: as typed, and without leading tabs (for `<<-`)."""
    typed, untabbed = collections.defaultdict(list), collections.defaultdict(list)
    for number, line in enumerate(lines):
        typed[line].append(number)
        untabbed[line.lstrip("\t")].append(number)
    return typed, untabbed


def _first_from(numbers, start):
    at = bisect.bisect_left(numbers, start)
    return numbers[at] if at < len(numbers) else None


def split_heredocs(command):
    """(the command without heredoc bodies, the bodies that are program text)."""
    lines = command.split("\n")
    typed, untabbed = _lines_by_text(lines)
    kept, bodies, started, i = [], [], "", 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        if line.endswith("\\"):
            started += line[:-1]
            continue
        whole, started = started + line, ""
        for dash, single, double, bare in HEREDOC_RE.findall(whole):
            mark = single or double or bare
            end = _first_from((untabbed if dash else typed).get(mark, ()), i)
            if end is None:  # no closing line: leave the text in, so that it is read
                continue
            if _feeds_program(whole):
                bodies.append("\n".join(lines[i:end]))
            i = end + 1
    return "\n".join(kept), bodies


# ------------------------------------------------------------------ steps

class Step:
    def __init__(self):
        self.words = []    # as the lexer gives them, redirections taken out
        self.inputs = []   # input redirection targets
        self.here = []     # here-strings
        self.dropped = []  # other redirect targets: not read, but may hold `$(`
        self.parens = []   # each `)` of an operator: a quoted `")"` lexes the same
        self.before = ""   # the operator in front of the step, "" for the start, `;` or a new line
        self.after = ""    # the same behind it
        self.glued = set()  # words that start with `/` behind a substitution: their folder may come from it
        self.grouped = False  # inside a `{ }` group, a function body among them
        self.open_parens = 0

    def other_tokens(self):
        return self.inputs + self.here + self.dropped + self.parens


def _unwrap(words):
    """The index of the command word: behind keywords, assignments and wrappers."""
    i = 0
    while i < len(words):
        word = words[i]
        name = program(word)
        if ASSIGN_RE.match(word) or word in KEYWORDS:
            i += 1
        elif name == "command" and words[i + 1:i + 2] in (["-v"], ["-V"]):
            break  # it looks the name up and runs nothing
        elif name in WRAPPER_VALUES or name in WRAPPERS:
            takes_value = WRAPPER_VALUES.get(name, ())
            i += 1
            while i < len(words) and (words[i].startswith("-") or words[i][:1].isdigit()
                                      or words[i] in ("{}", "proxy")):
                i += 2 if words[i] in takes_value else 1
        else:
            break
    return i


def _command_name(words):
    head = _unwrap(words)
    return program(words[head]) if head < len(words) else ""


def _is_find_word(step, token):
    """`\\(`, `\\)` and `\\;` lex like the operators; inside a find they are its words."""
    if token not in ("(", ")", ";") or _command_name(step.words) != "find":
        return False
    if token == "(":
        step.open_parens += 1
        return True
    if token == ")":
        step.open_parens -= 1
        return step.open_parens >= 0
    for word in reversed(step.words):
        if word in (";", "+"):
            return False
        if word in EXEC_WORDS:
            return True
    return False


def _connector(token, step):
    """What an operator token puts between two commands: its part behind the last parenthesis."""
    joint = token[max(token.rfind("("), token.rfind(")")) + 1:].rstrip(";")
    if not joint and not step.words and step.before in PIPES:
        return step.before   # a new line behind a pipe
    return joint


def _steps(tokens):
    """(STEP, step), and (OPEN, None) / (CLOSE, None) around a subshell or substitution."""
    step, outer, target, closed, braces = Step(), [], None, False, 0
    for token in tokens:
        behind_substitution, closed = closed, False
        is_operator = bool(token) and token != "{}" and all(ch in OPS for ch in token)
        if target is not None:
            wanted, target = target, None
            if not is_operator:
                wanted.append(token)
                continue
        if not is_operator or _is_find_word(step, token):
            if behind_substitution and token.startswith("/"):
                step.glued.add(len(step.words))
            step.words.append(token)
        elif _is_redirect(token):
            if step.words and step.words[-1].isdigit():
                step.words.pop()
            reads = token.endswith("<>") or (token.endswith("<") and not token.endswith("<<"))
            target = step.inputs if reads else step.here if token.endswith("<<<") else step.dropped
        else:
            joint = _connector(token, step)
            for ch in token:
                if ch == "(":
                    inside = "<" in token or ">" in token or bool(step.words and step.words[-1].endswith("$"))
                    if not inside:
                        step.after = joint
                        yield STEP, step
                    # The step around a substitution goes on behind its `)`.
                    outer.append(step if inside else None)
                    step = Step()
                    yield OPEN, None
                elif ch == ")":
                    step.parens.append(ch)
                    step.after = joint
                    yield STEP, step
                    yield CLOSE, None
                    around = outer.pop() if outer else None
                    closed = around is not None and token.endswith(")")
                    step = around or Step()
                elif ch not in "<>":
                    step.after, step.grouped = joint, braces > 0
                    yield STEP, step
                    step = Step()
                    braces += {"{": 1, "}": -1}.get(ch, 0)
            if not closed:
                step.before = joint
    yield STEP, step
    for waiting in outer:
        if waiting is not None:
            yield STEP, waiting


# ------------------------------------------------------------------ names

def _show(word):
    """The word for a reason line; a long one keeps its end, where the file name is."""
    text = " ".join(word.split())
    if len(text) <= MAX_SHOWN:
        return text
    return text[:SHOWN_HEAD] + "..." + text[SHOWN_HEAD + 3 - MAX_SHOWN:]


def _names_secret(word):
    return any(is_listed(part, in_text=True) or older_label(part)
               for part in dict.fromkeys([word] + NAME_PARTS_RE.split(word)))


def _check_name(word, where="names a secret file"):
    if _names_secret(word):
        raise Refused("%s (%s)" % (where, _show(word)))


def _with_defaults(word):
    for _level in range(MAX_NESTED_DEFAULTS):
        word, found = DEFAULT_RE.subn(lambda match: match.group(1), word)
        if not found:
            break
    return word


def _spellings(word, budget):
    """The word as the shell may hand it over: `${X:-default}` read as the default, braces written out."""
    for form in dict.fromkeys((word, _with_defaults(word))):
        yield from brace_words(form, budget)


def _open_shell_groups(text):
    """Blank the parentheses that group shell commands; those of a call such as print(x) stay."""
    chars, stack = list(text), []
    for i, ch in enumerate(text):
        if ch == "(":
            stack.append(i == 0 or text[i - 1] in "$<>(;&| \t\n\"'`")
            if stack[-1]:
                chars[i] = " "
        elif ch == ")" and (not stack or stack.pop()):
            chars[i] = " "
    return "".join(chars)


def _check_program(text, budget):
    """A listed name as a quoted string, a shell word, or part of a path."""
    words = ["".join(groups) for groups in QUOTED_RE.findall(text)]
    words += PROGRAM_WORDS_RE.split(_open_shell_groups(text))
    if SHELL_QUOTE_RE.search(text):
        words += SHELL_QUOTE_SPLIT_RE.split(text)
    where = "program text names a secret file"
    for word in dict.fromkeys(words):
        _check_name(word, where)
        if "{" in word:
            for spelling in _spellings(word, budget):
                _check_name(spelling, where)


def _is_substitution(word):
    return "$(" in word or "`" in word


# ------------------------------------------------------------------ what the line knows so far

def _set_names(words):
    """The variables a step sets, by any means."""
    head = _unwrap(words)
    command = program(words[head]) if head < len(words) else ""
    assigning = words if command in DECLARING else words[:head] + list(
        itertools.takewhile(SETTER_RE.match, words[head:]))
    names = [found.group(1) for found in map(SETTER_RE.match, assigning) if found]
    if command in ("for", "select"):
        named = words[head + 1:head + 2]
    elif command in READING_NAMES or (command == "printf" and "-v" in words):
        named = words[head + 1:]
    else:
        named = []
    return names + [found.group(1) for found in map(NAME_RE.match, named) if found]


class Variables:
    """The variables whose value the text gives: set once on the line, to plain text, in a step of its own
    that runs in this shell and in no `if` or loop."""

    def __init__(self, steps):
        self.times = collections.Counter(name for step in steps for name in _set_names(step.words))
        self.known, self.blocks = {}, 0
        # `eval` and `source` can set anything.
        self.trusted = not any("eval" in step.words[:_unwrap(step.words)]
                               or _command_name(step.words) in ("source", ".") for step in steps)

    def learn(self, step, in_backticks):
        leading = step.words[:_unwrap(step.words) + 1]
        self.blocks += sum(word in BLOCK_OPENERS for word in leading)
        self.blocks -= sum(word in BLOCK_CLOSERS for word in leading)
        words = step.words[1:] if step.words[:1] == ["export"] else step.words
        if self.blocks or step.grouped or in_backticks or not self.trusted:
            return
        if step.before or step.after in SUBSHELLING:
            return
        if not all(ASSIGN_RE.match(word) for word in words):
            return
        for word in words:
            name, _equals, value = word.partition("=")
            plain = value and not NOT_PLAIN.intersection(value) and not re.match(r"~[^/]", value)
            if plain and self.times[name] == 1:
                self.known[name] = value

    def _value(self, found):
        name = found.group(1) or found.group(2)
        if name in self.known:
            return self.known[name]
        if name == "HOME" and not self.times[name]:
            return os.environ.get(name) or found.group(0)
        return found.group(0)

    def fill(self, word, as_bash=False):
        """The word with `$HOME` and the known variables written out; anything else stays. So does a name that
        zsh would read together with what follows it, unless the word is read as bash does."""
        if self.times["HOME"] and (word == "~" or word.startswith("~/")):
            word = "$HOME" + word[1:]

        def value(found):
            if not as_bash and found.group(2) and word.startswith(ZSH_SUFFIXES, found.end()):
                return found.group(0)
            return self._value(found)

        # Counted before anything is built: a short line can ask for gigabytes.
        size = len(word) + sum(len(value(found)) - len(found.group(0)) for found in REFERENCE_RE.finditer(word))
        return word if size > MAX_FILLED_CHARS else REFERENCE_RE.sub(value, word)

    def readings(self, word):
        """The word as zsh and as bash fill it in, for a look-up on disk; mostly they are the same."""
        return dict.fromkeys((self.fill(word), self.fill(word, as_bash=True)))

    def forget_after(self, count):
        """Drop what was learned since `known` held count names. A name is learned once, so the newest go."""
        while len(self.known) > count:
            self.known.popitem()


def _clear_closers(tokens):
    """The closers that show as such: more `)` than `(` in a word, or an odd number of backticks."""
    for token in tokens:
        if token.count(")") > token.count("("):
            yield ")"
        if token.count("`") % 2:
            yield "`"


def _possible_closers(tokens):
    """Every word that could close: it holds a `)` or a backtick. A quoted one beside the closing one hides
    it from the count above, and with the quotes gone the two cannot be told apart."""
    for token in tokens:
        if ")" in token:
            yield ")"
        if "`" in token:
            yield "`"


class OpenSubstitution:
    """A `$(` or backtick that a word opened and no later word has closed. One with nothing behind it that
    `closers` counts, as in `grep '$('`, is quoted text and opens nothing."""

    def __init__(self, tokens, closers):
        self.depth, self.ticked, self.closers = 0, False, closers
        self.ahead = collections.Counter(closers(tokens))   # counted once, so that the line is read once

    def is_open(self):
        return self.depth > 0 or self.ticked

    def passed(self, tokens):
        self.ahead.subtract(self.closers(tokens))

    def read(self, word):
        was_open = self.is_open()
        self.passed((word,))
        if self.depth or "$(" in word:
            self.depth = max(0, self.depth + word.count("(") - word.count(")"))
        # A word with a space was quoted: a lone backtick in it is text.
        if word.count("`") % 2 and not any(ch.isspace() for ch in word):
            self.ticked = not self.ticked
        if not was_open:
            if not self.ahead[")"]:
                self.depth = 0
            if not self.ahead["`"]:
                self.ticked = False


class Line:
    def __init__(self, folder, budget, variables, closers):
        self.folder, self.budget, self.variables = folder, budget, variables
        self.substitution = OpenSubstitution(closers, _clear_closers)
        # Errs towards refusing, so it only adds checks: variables are still learned by `substitution`.
        self.possible = OpenSubstitution(closers, _possible_closers)
        self.here = []   # here-strings of the pipeline so far


# ------------------------------------------------------------------ one file word

def _check_wildcard(word, line):
    for reading in line.variables.readings(word):
        hit = wildcard_hit(reading, line.folder, line.budget)
        if hit:
            raise Refused("a wildcard matches a secret file (%s)" % _show(hit))


def _check_file(word, line):
    if _is_substitution(word):
        _check_program(word, line.budget)
        for spelling in _spellings(word, line.budget):
            if has_wildcard(without_substitutions(spelling)):  # what stands around it is a path
                _check_wildcard(spelling, line)
        return
    _check_name(word)
    for spelling in _spellings(word, line.budget):
        _check_name(spelling)
        if has_wildcard(spelling):
            _check_wildcard(spelling, line)


# ------------------------------------------------------------------ what each word is

def _code_roles(words, roles):
    """The word behind -c or -e of a shell or interpreter is program text."""
    runner = ""
    for i, word in enumerate(words):
        name = program(word)
        if SHELL_RE.match(name) or INTERPRETER_RE.match(name):
            runner = name
        elif runner and word.startswith("-"):
            is_shell = bool(SHELL_RE.match(runner))
            flag_re = SHELL_CODE_RE if is_shell else CODE_RE
            own = CODE_BY_PROGRAM.get(runner)
            if word.startswith(tuple(flag + "=" for flag in CODE_LONG)):
                roles[i] = PROGRAM
            elif flag_re.match(word) or word in CODE_LONG or own == word:
                code = next((j for j in range(i + 1, len(words)) if not words[j].startswith("-")), None)
                if code is not None:
                    roles[code] = PROGRAM
            elif not is_shell and word[:2] in ("-c", "-e", own) and re.search(r"[\s('\";]", word):
                roles[i] = PROGRAM


def _values_as_text(words, start, short_values, long_values, flags, roles):
    options, _others = read_options(words, start, short_values, long_values)
    for option in options:
        if option.flag in flags and option.value is not None:
            roles[option.at] = TEXT


def _git_roles(words, head, roles):
    """Roles for a git step; returns the search of `git grep`, if it is one."""
    i, base = head + 1, None
    while i < len(words) and words[i].startswith("-"):
        takes_value = words[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace")
        if words[i] == "-C" and i + 1 < len(words):
            base = words[i + 1]
        i += 2 if takes_value else 1
    if i >= len(words):
        return None
    command = words[i]
    for j in range(i + 1, len(words)):
        spec = pathspec(words[j])
        if spec and spec[0]:
            roles[j] = LEAVE
    if command == "grep":
        found, search = git_grep_words(words, i, base)
        roles.update(found)
        return search
    if command in ("commit", "tag", "merge", "notes", "stash"):
        _values_as_text(words, i + 1, "mFCc", ("--message", "--trailer", "--author"),
                        ("-m", "--message", "--trailer", "--author"), roles)
    elif command in ("log", "show", "diff", "rev-list", "shortlog"):
        searched = ("--grep", "--author", "--committer", "-S", "-G")
        _values_as_text(words, i + 1, "SGn", searched[:3], searched, roles)
    return None


def _gh_roles(words, head, roles):
    """A title or body of a pull request, issue or release, a search and a jq filter are writing."""
    group = words[head + 1] if head + 1 < len(words) else ""
    # The letters are the options of gh that take a value, so that a `q` in a value is not read as -q.
    _values_as_text(words, head + 1, "qRFfHXpt", ("--jq",), ("-q", "--jq"), roles)
    if group == "search":
        roles.update((i, TEXT) for i in range(head + 2, len(words)))
    elif group in ("pr", "issue"):
        flags = ("--title", "-t", "--body", "-b", "--search", "-S")
        _values_as_text(words, head + 2, "tbSRFHBalmr", ("--title", "--body", "--search"), flags, roles)
    elif group == "release":
        flags = ("--title", "-t", "--notes", "-n")
        _values_as_text(words, head + 2, "tnRF", ("--title", "--notes"), flags, roles)


def _ssh_roles(words, head, roles):
    i = head + 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if len(words[i]) == 2 and words[i][1] in SSH_VALUE_LETTERS else 1
    roles.update((j, PROGRAM) for j in range(i + 1, len(words)))


def _sed_awk_roles(words, head, roles):
    is_sed = program(words[head]).endswith("sed")
    options, others = read_options(words, head + 1, "ef" if is_sed else "efFv",
                                   ("--expression", "--file", "--source"))
    for option in options:
        if option.flag in ("-e", "--expression", "--source"):
            roles[option.at] = TEXT
    if is_sed:
        # BSD sed takes the backup ending of -i as a word of its own: '' or .bak
        for option in options:
            after = option.at + 1
            if option.raw == "-i" and after in others and re.match(r"^(\.[^/]*)?$", words[after]):
                others.remove(after)
    has_script_option = any(o.flag in ("-e", "-f", "--expression", "--file", "--source") for o in options)
    if others and not has_script_option:
        roles[others[0]] = TEXT


def _jq_roles(words, head, roles):
    i, has_filter = head + 1, False
    while i < len(words):
        word = words[i]
        if word in ("--arg", "--argjson", "--slurpfile", "--rawfile", "--argfile"):
            roles[i + 1] = TEXT
            if word in ("--arg", "--argjson"):
                roles[i + 2] = TEXT
            i += 3
        elif word.startswith("-") and len(word) > 1:
            has_filter = has_filter or word in ("-f", "--from-file")
            i += 2 if word in ("-f", "--from-file", "-L", "--indent") else 1
        else:
            if not has_filter:
                roles[i], has_filter = TEXT, True
            i += 1


def _command_roles(words, head):
    """(roles, search, the spans of the -exec commands) of one command."""
    roles, search, spans = {}, None, []
    for i, word in enumerate(words):
        if word.startswith(("--exclude=", "--exclude-dir=")):
            roles[i] = LEAVE
    if head >= len(words):
        return roles, search, spans
    name = program(words[head])
    _code_roles(words, roles)
    if name in ("echo", "printf") and "-v" not in words[head:]:
        roles.update((i, TEXT) for i in range(head + 1, len(words)))
    elif name == "git":
        search = _git_roles(words, head, roles)
    elif name == "gh":
        _gh_roles(words, head, roles)
    elif name in ("grep", "egrep", "fgrep", "rgrep", "rg"):
        found, search = grep_words(words, head)
        roles.update(found)
    elif name == "find":
        found, search, spans = find_words(words, head)
        roles.update(found)
    elif name in ("sed", "gsed", "awk", "gawk", "nawk", "mawk"):
        _sed_awk_roles(words, head, roles)
    elif name == "jq":
        _jq_roles(words, head, roles)
    elif name == "ssh":
        _ssh_roles(words, head, roles)
    return roles, search, spans


def _roles(words, head):
    """({word index: role}, the search this step runs or None). A word without a role is a file word."""
    roles, search, spans = _command_roles(words, head)
    pending, read = list(spans), 0
    while pending:   # the command behind -exec has its own patterns and scripts; a list, not recursion
        start, end = pending.pop()
        read += 1
        if read > MAX_EXEC_COMMANDS:
            raise Refused("too many -exec commands in one find to check")
        command = words[start:end]
        inner, _search, nested = _command_roles(command, _unwrap(command))
        roles.update((start + i, role) for i, role in inner.items())
        pending.extend((start + left, start + right) for left, right in nested)
    return roles, search


# ------------------------------------------------------------------ one step, then the line

def _after_cd(command, line):
    """The folder the next step runs in; None when the text does not give it."""
    if not command or command[0] != "cd":
        return line.folder
    args = [word for word in command[1:] if word not in ("-L", "-P", "-e", "--")]
    target = line.variables.fill(args[0] if args else "~")
    if target == "-" or has_wildcard(target):
        return None
    full = resolve(target, line.folder)
    return os.path.normpath(full) if full is not None and os.path.isdir(full) else None


def _check_word(word, role, line, assigned):
    opened_earlier = line.substitution.is_open()
    may_be_inside = opened_earlier or line.possible.is_open()
    line.substitution.read(word)
    line.possible.read(word)
    substitution = _is_substitution(word)
    if substitution or may_be_inside or role == PROGRAM:
        _check_program(word, line.budget)
    if may_be_inside:  # a command word of that substitution, whatever this step takes it for
        _check_file(word.strip("`)"), line)
    if opened_earlier:
        return
    if role == PICK and not substitution:
        _check_name(word)
    elif role == FILE:
        _check_file(word.partition("=")[2] if assigned else word, line)


def _check_here_strings(step, line):
    """A here-string is program text when a shell or an interpreter stands on the way it takes."""
    if not step.words and not step.here:
        return
    if step.before not in PIPES:
        line.here = []
    line.here += step.here
    if line.here and _names_runner(step.words):
        for text in line.here:
            _check_program(text, line.budget)
        line.here = []


def _reads_pipe(step, head, search):
    """rg with no folder behind a pipe reads the pipe; behind xargs it is handed files instead."""
    return (search.pipes and not search.paths and step.before in PIPES and not step.inputs
            and all(program(word) != "xargs" for word in step.words[:head]))


def _check_search(step, head, search, line):
    if _reads_pipe(step, head, search):
        return
    paths = [reading for path in search.paths for reading in line.variables.readings(path)]
    base = search.base if search.base is None else line.variables.fill(search.base)
    hit = search_hit(search._replace(paths=paths, base=base), line.folder, line.budget)
    if hit:
        advice = GIT_GO_ON if search.git else "leave it out with an exclude, or name a smaller folder"
        raise Refused("this search would read a secret file (%s): %s" % (_show(hit), advice))


def _check_step(step, line):
    for word in step.dropped + step.here:
        if _is_substitution(word):
            _check_program(word, line.budget)
    for word in step.inputs:
        _check_file(word, line)
    _check_here_strings(step, line)
    words = step.words
    head = _unwrap(words)
    roles, search = _roles(words, head)
    for i, word in enumerate(words):
        role = roles.get(i, FILE)
        _check_word(word, role, line, i < head and bool(ASSIGN_RE.match(word)))
        if role == FILE and i in step.glued:
            _check_file("$()" + word, line)
    for tracked in (line.substitution, line.possible):
        tracked.passed(step.other_tokens())
    if "eval" in words[:head]:
        _check_program(" ".join(words[head:]), line.budget)
    if search:
        _check_search(step, head, search, line)
    line.folder = _after_cd(words[head:], line)
    line.variables.learn(step, line.substitution.ticked)


def _unlexed_closers(text, tokens):
    """A closer for each of `)` and backtick that the text holds more often than the tokens do. The lexer can
    take for a comment what bash reads as a quoted `#` inside `$(...)`, so one lost there may close anything."""
    return [closer for closer in (")", "`") if text.count(closer) > sum(token.count(closer) for token in tokens)]


def _check_line(text, tokens, folder, budget):
    events = list(_steps(tokens))
    steps = [step for event, step in events if event == STEP]
    written = (token for step in steps for token in step.words + step.other_tokens())
    closers = list(itertools.chain(written, _unlexed_closers(text, tokens)))
    line = Line(folder, budget, Variables(steps), closers)
    saved = []
    for event, step in events:
        if event == OPEN:
            saved.append((line.folder, len(line.variables.known)))
        elif event == CLOSE:
            if saved:
                line.folder, known_before = saved.pop()
                line.variables.forget_after(known_before)
        else:
            _check_step(step, line)


def refusal(command, cwd):
    """None when the new checks pass the command, else a one-line reason."""
    budget = Budget()
    text, bodies = split_heredocs(command)
    try:
        for body in bodies:
            _check_program(body, budget)
        tokens = _lex(text)
        if tokens is None:  # no words to be had: read all of it as program text, look nothing up
            _check_program(text, budget)
        else:
            _check_line(text, tokens, cwd or os.getcwd(), budget)
    except Refused as refused:
        return str(refused)
    return None
