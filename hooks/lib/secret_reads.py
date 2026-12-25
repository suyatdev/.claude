"""The B1 checks on a command's text that secret-command-guard runs after its ten patterns.

    refusal(command, cwd)  ->  None, or a one-line reason

It reads redirect targets, variables, `for` lists, quoted program text, heredocs fed to a shell or interpreter,
wildcards, `cd` and recursive searches. Words that are only writing (commit messages, search patterns, `echo`
text and so on) are left alone. There is no reader of its own: words come from the shared lexer.

A command that NAMES a file is refused for the names in secret_names.py and for the older names that
classify-secret-command.py knows. Wildcards and folder searches look for the first kind only.

Spec: docs/features/git-guard-folder-checks-and-secret-reads.md, B-R2 and "Contract, Part B".
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import importlib.util
import os
import re

from secret_folder_search import (FILE, LEAVE, PICK, PROGRAM, TEXT, Budget, Refused, find_words,
                                  git_grep_words, grep_words, has_wildcard, read_options, resolve, search_hit,
                                  wildcard_hit)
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
SHELL_CODE_RE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
CODE_RE = re.compile(r"^-[A-Za-z]*[ceE]$")
CODE_LONG = ("--eval", "--command", "--print")
CODE_BY_PROGRAM = {"node": "-p", "php": "-r"}

KEYWORDS = ("do", "then", "else", "elif", "if", "while", "until", "!")
# Words that run the command behind them, with the options of theirs that take a separate value.
WRAPPER_VALUES = {
    "sudo": ("-u", "-g", "-h", "-p", "-C", "-D"), "env": ("-u", "-C"), "nice": (), "stdbuf": (),
    "xargs": ("-I", "-n", "-P", "-L", "-s", "-E", "-J", "-R", "-S", "-a", "-d"),
    "timeout": ("-s", "-k"), "gtimeout": ("-s", "-k"), "noglob": (), "caffeinate": ("-t", "-w"),
}
SSH_VALUE_LETTERS = "bcDeEFIiJLlmOopPQRSWw"
MAX_SHOWN = 80

OPEN, CLOSE, STEP = "open", "close", "step"


# ------------------------------------------------------------------ heredocs

def _feeds_program(line):
    """True when a shell or an interpreter stands on the line that starts a heredoc."""
    words = LINE_WORDS_RE.split(SPACED_QUOTES_RE.sub(" ", line))
    names = [program(word) for word in words]
    return any(SHELL_RE.match(n) or INTERPRETER_RE.match(n) or n in FED_BY_HEREDOC for n in names)


def split_heredocs(command):
    """(the command without heredoc bodies, the bodies that are program text)."""
    lines = command.split("\n")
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
            end = next((j for j in range(i, len(lines))
                        if (lines[j].lstrip("\t") if dash else lines[j]) == mark), None)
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
        self.dropped = []  # other redirect targets and here-strings: not read, but may hold `$(`
        self.open_parens = 0


def _unwrap(words):
    """The index of the command word: behind keywords, assignments and wrappers."""
    i = 0
    while i < len(words):
        word = words[i]
        name = program(word)
        if ASSIGN_RE.match(word) or word in KEYWORDS:
            i += 1
        elif word == "command" and words[i + 1:i + 2] in (["-v"], ["-V"]):
            break  # it looks the name up and runs nothing
        elif name in WRAPPER_VALUES or word in WRAPPERS:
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
    ran = [i for i, w in enumerate(step.words) if w in ("-exec", "-execdir", "-ok", "-okdir")]
    return bool(ran) and not any(w in (";", "+") for w in step.words[ran[-1]:])


def _steps(tokens):
    """(STEP, step), and (OPEN, None) / (CLOSE, None) around a subshell or substitution."""
    step, outer, target = Step(), [], None
    for token in tokens:
        is_operator = bool(token) and token != "{}" and all(ch in OPS for ch in token)
        if target is not None:
            wanted, target = target, None
            if not is_operator:
                wanted.append(token)
                continue
        if not is_operator:
            step.words.append(token)
        elif _is_find_word(step, token):
            step.words.append(token)
        elif _is_redirect(token):
            if step.words and step.words[-1].isdigit():
                step.words.pop()
            reads = token.endswith("<>") or (token.endswith("<") and not token.endswith("<<"))
            target = step.inputs if reads else step.dropped
        else:
            for ch in token:
                if ch == "(":
                    inside = "<" in token or ">" in token or bool(step.words and step.words[-1].endswith("$"))
                    if not inside:
                        yield STEP, step
                    # The step around a substitution goes on behind its `)`.
                    outer.append(step if inside else None)
                    step = Step()
                    yield OPEN, None
                elif ch == ")":
                    yield STEP, step
                    yield CLOSE, None
                    step = (outer.pop() if outer else None) or Step()
                elif ch not in "<>":
                    yield STEP, step
                    step = Step()
    yield STEP, step
    for waiting in outer:
        if waiting is not None:
            yield STEP, waiting


# ------------------------------------------------------------------ names

def _show(word):
    return " ".join(word.split())[:MAX_SHOWN]


def _names_secret(word):
    return any(is_listed(part, in_text=True) or older_label(part)
               for part in [word] + NAME_PARTS_RE.split(word))


def _check_name(word, where="names a secret file"):
    if _names_secret(word):
        raise Refused("%s (%s)" % (where, _show(word)))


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


def _check_program(text):
    """A listed name as a quoted string, a shell word, or part of a path."""
    quoted = ["".join(groups) for groups in QUOTED_RE.findall(text)]
    for word in quoted + PROGRAM_WORDS_RE.split(_open_shell_groups(text)):
        _check_name(word, "program text names a secret file")


def _is_substitution(word):
    return "$(" in word or "`" in word


def _check_file(word, folder, budget):
    if _is_substitution(word):
        _check_program(word)
        return
    _check_name(word)
    if has_wildcard(word):
        hit = wildcard_hit(word, folder, budget)
        if hit:
            raise Refused("a wildcard matches a secret file (%s)" % _show(hit))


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
            if flag_re.match(word) or word in CODE_LONG or CODE_BY_PROGRAM.get(runner) == word:
                code = next((j for j in range(i + 1, len(words)) if not words[j].startswith("-")), None)
                if code is not None:
                    roles[code] = PROGRAM
            elif not is_shell and word[:2] in ("-c", "-e") and re.search(r"[\s('\";]", word):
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
        if words[j].startswith(":!"):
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
    """A title or body of a pull request, issue or release, and a search, are writing."""
    group = words[head + 1] if head + 1 < len(words) else ""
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


def _roles(words, head):
    """({word index: role}, the search this step runs or None). A word without a role is a file word."""
    roles, search = {}, None
    for i, word in enumerate(words):
        if word.startswith(("--exclude=", "--exclude-dir=")):
            roles[i] = LEAVE
    if head >= len(words):
        return roles, search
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
        for start, end in spans:  # the command behind -exec has its own patterns and scripts
            command = words[start:end]
            inner, _search = _roles(command, _unwrap(command))
            roles.update((start + i, role) for i, role in inner.items())
    elif name in ("sed", "gsed", "awk", "gawk", "nawk", "mawk"):
        _sed_awk_roles(words, head, roles)
    elif name == "jq":
        _jq_roles(words, head, roles)
    elif name == "ssh":
        _ssh_roles(words, head, roles)
    return roles, search


# ------------------------------------------------------------------ one step, then the line

def _after_cd(command, folder):
    """The folder the next step runs in; None when the text does not give it."""
    if not command or command[0] != "cd":
        return folder
    args = [word for word in command[1:] if word not in ("-L", "-P", "-e", "--")]
    target = args[0] if args else "~"
    if target == "-" or has_wildcard(target):
        return None
    full = resolve(target, folder)
    return os.path.normpath(full) if full is not None and os.path.isdir(full) else None


def _check_step(step, folder, budget):
    for word in step.dropped:
        if _is_substitution(word):
            _check_program(word)
    for word in step.inputs:
        _check_file(word, folder, budget)
    words = step.words
    head = _unwrap(words)
    roles, search = _roles(words, head)
    for i, word in enumerate(words):
        role = roles.get(i, FILE)
        if _is_substitution(word) or role == PROGRAM:
            _check_program(word)
        elif role == PICK:
            _check_name(word)
        elif role == FILE:
            value = word.partition("=")[2] if i < head and ASSIGN_RE.match(word) else word
            _check_file(value, folder, budget)
    if "eval" in words[:head]:
        _check_program(" ".join(words[head:]))
    if search:
        hit = search_hit(search, folder, budget)
        if hit:
            raise Refused("this search would read a secret file (%s): leave it out with an exclude, or name a "
                          "smaller folder" % _show(hit))
    return _after_cd(words[head:], folder)


def _check_line(tokens, folder, budget):
    saved = []
    for event, step in _steps(tokens):
        if event == OPEN:
            saved.append(folder)
        elif event == CLOSE:
            folder = saved.pop() if saved else folder
        else:
            folder = _check_step(step, folder, budget)


def refusal(command, cwd):
    """None when the new checks pass the command, else a one-line reason."""
    budget = Budget()
    text, bodies = split_heredocs(command)
    try:
        for body in bodies:
            _check_program(body)
        tokens = _lex(text)
        if tokens is None:  # no words to be had: read all of it as program text, look nothing up
            _check_program(text)
        else:
            _check_line(tokens, cwd or os.getcwd(), budget)
    except Refused as refused:
        return str(refused)
    return None
