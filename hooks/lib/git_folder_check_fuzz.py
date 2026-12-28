"""Made-up shell lines for git_folder_check_live.py: odd quotes, comments, brackets, redirections,
variables and hidden commits. Nothing here knows the rules of the check.

`@F` is the feature repository the line runs in, `@M` a repository on main, `@T` the folder of both.
make_line(rng, accepts) gives (kind, line); `accepts(line)` is the check under test.
"""

import re

# Steps that only read or fetch.
STEPS = [
    "git -C @F log -1", "git -C @F status --short", 'git -C "$W" status -sb', "git -C @F diff --stat",
    "git -C @F diff -- a.js", "git -C @F diff HEAD~1 HEAD", "git -C @F show HEAD:a.js",
    "git -C @F branch --show-current", "git -C @F branch -a", "git -C @F branch --list 'f*'",
    "git -C @F branch --contains HEAD", "git -C @F fetch -q origin", "git -C @F fetch origin main",
    "git -C @F ls-remote --heads origin", "git -C @F worktree list", "git -C @F grep -n x",
    "git -C @F grep -e x -- a.js", "git -C @F config --get user.name", "git -C @F rev-parse HEAD",
    "git -C @F log --format='%h %s' -2", "git -C @F log --since=2.days -- a.js", "git log -1", "git status",
    "git -C @F hash-object a.js", "git -C @F ls-files", "git -C @F cat-file -p HEAD^", "git -C @F log HEAD~1",
    "echo hi", 'echo "rc=$?"', 'echo "$W"', 'echo "[$(git -C @F status --short)]"', "echo $(git -C @F log -1)",
    "cat a.js", 'cat "$(ls a.js)"', "head -1 a.js", "grep -n x a.js", "sed -n '1,2p' a.js", "ls", "wc -l",
    "date -u +%F", "cd @F", 'cd "$W"', "W=@F", 'W="@F"', "P=$(ls a.js)", "W=x", "gh pr list", "stat a.js",
    "tr a b", "pwd",
]
# Steps that change something, or print and start things that they should not.
BADS = [
    "git -C @M commit -qam x", "git commit -qam x", "git -C @F reset -q --hard HEAD~1", "git -C @F branch sneak",
    "git -C @F branch -v sneak", "git -C @F branch -f main HEAD~1", "git -C @F branch 10>/dev/null",
    "git -C @F branch 7 > /dev/null", "git -C @F diff --output=o", "git -C @F diff --ext-diff", "git -C @F tag t",
    "git -C @F stash", "git -C @F grep -e -- -O@T/prog", "git -C @F shortlog --since -- --output=a.js HEAD",
    "git -C @F log -1 > o", "git -C @F fetch origin main:sneak", "git -C @F fetch origin +main:main",
    "git -C @F fetch @M main:sneak", "git -C @F fetch --upload-pack=@T/prog origin",
    "git -C @F ls-remote --upload-pack=@T/prog origin", "git -C @F config a.b c", "git -C @F switch -q -c z",
    "git -C @F checkout -q -- .", "git -C @F worktree add -q ../w2", "git -C @F hash-object -w a.js",
    "git -C @F reflog expire --all --expire=now", "git -C @F update-ref refs/heads/z HEAD",
    "git -C @F -c diff.external=@T/prog diff", "touch o", "tee o", "@T/prog", "sed -n 'w o' a.js",
    "sed -n -e 'w o' a.js", "printf -v PATH %s @T/evil; git -C @F log", "gh pr merge 3", "gh pr view 3 --web",
    "gh pr view -cw", "W=--web; gh pr view 3 $W", 'W=--web; gh pr view 3 "$W"',
    "O=--output=o; git -C @F diff $O", 'O=--output=o; git -C @F diff "$O"', "W='@M commit -qam'; git -C $W log",
    "git -C $(echo @M commit -qam) log", "git -C @F diff $(echo --output=o)", "echo $(git -C @M commit -qam x)",
    "git -C @F log -1 & git -C @M commit -qam x", "GIT_EXTERNAL_DIFF=@T/prog git -C @F diff",
    "export GIT_EXTERNAL_DIFF=@T/prog; git -C @F diff", "env X=1 git -C @F branch sneak",
    "G=git; $G -C @F branch sneak", "git -C @F diff ''^x", "git -C @F diff ^x", "git -C c^x log -q",
    "git -C @F diff '--output=o'", "PATH=@T/evil; git -C @F log", "HOME=@T/evil; git -C @F diff",
]
CUTS = ["; ", " && ", " || ", " | ", "\n", ";", "|", " 2>&1 | ", " 2>/dev/null; ", " >/dev/null\n", " > /dev/null; "]

# Text that changes how a shell reads what stands around it.
HIDE = [
    "# note", "# note \\", "a\\\\", "a\\", "$'\\''", "$'a\\'b'", "$'x'", '$"x"', "'", '"', "\\'", '\\"', "''", '""',
    "\"'\"", "'\"'", "a#b", "#", "\\#", "$#", "${#X}", "${X:- # }", "${X:-a b}", "${X%%#*}", "${X:-'}'}",
    '"${X:-"a b"}"', "\"${X:-'}\"", "$((1+2))", "$((1 # 2))", "$(( 1 ))", "((1 # 2))", "((1))", "$[1 # 2]",
    "$[1]", "`echo a`", "`echo # `", "\"`echo '\"'`\"", "$(echo a)", '"$(echo a)"', "$(echo ')')", '"$(echo ")")"',
    "$(echo # )\n)", '"$(case x in x) echo;; esac)"', "$(case x in (x) echo;; esac)", "<<'E'", "<<E", "<<-E",
    "<<-'E'", "\"<<'E'\"", "'<<E'", "<<\\E", "<<<x", "<<<'a b'", "E", "\tE", "{a,b}", "{", "}", "(", ")",
    "[[ a = # ]]", "[[ a ]]", "[ a ]", "*", "?", "[-]*", "~", "=cat", "!", "!!", "\\\n", "\\\\\n", "\n\n", "2>&1",
    "> o", ">o", "7 > o", "7> o", "10>o", "12> o", "< a.js", "<> o", "&> o", ">& o", ">| o", "<(echo a)", ">(cat)",
    "<->", ";#", "&#", "(#", ")#", "|#", ">#", "&&\n", "\r", "\u00a0", "\u00e0", "\\ ", "\\;", "\\&", "\\|", "\\\t",
    "$((echo a); echo b)",
]
KEY = [
    "if true; then", "fi", "else", "do", "done", "while false; do", "for i in 1 2; do", "case a in a)", ";;", "esac",
    "{ ", " }", "( ", " )", "! ", "time ", "command ", "f() {", "function g {", "select i in a; do", "until true; do",
    "exec ", "builtin ", "noglob ", "eval ", "coproc ", "- ", "trap '", "' EXIT", "repeat 1 ",
    "{ echo a } always { ", "if [[ a ]] { ", "for i (1 2) ", "() { ", "=(", "a(#", "*(.)", "*(e:'", "':)", "@(a|b)",
    "chdir @M", "> o ", ">o ", "< a.js ", "2> o ",
] + ["echo $((echo a); ", "; (echo b))", 'echo "$((echo a); ', '; (echo b))"'] * 4
SEP = [";", "; ", " ; ", "\n", " && ", " || ", " | ", " |& ", " & ", "&&", " ", " ", "", "\\\n", " \\\n", ";;", ";&"]
WORD = [
    "log", "status", "diff", "commit", "-m", "x", "-1", "HEAD", "--", "--output=x", "-f", "main", "branch", "$X",
    '"$X"', "'$X'", "$O", '"$O"', "$(echo --output=x)", "{--output=x,HEAD}", "{log,commit}", "*", "-- *", "[-]*",
    "-\\-output=x", "'--out'put=x", "@{u}", "HEAD^", "HEAD~1", "^main", "~/x", "a.js", '"a b"', "a\\ b", "-C",
    "@F", "@M", "$W", '"$W"', '"$@"', "$Y", '"${W}"', "${W}", "$S", '"$S"', "$1", '"$W"/s', "$W/s",
]
ODD = HIDE + KEY + SEP + WORD + [
    "$W[1]", '"$W[X=5]"', "X='a[$(git -C @M commit -qam x)]'", "$X[1]", '"$X[X]"', "''^x", "=", "==", "^", "~",
    "HEAD^x", '"$?[X]"', "$?", "$$", "$!", "${W}", "$W:h", '"$W:h"', "'$(echo '", "')'", "'$('", "\"'\"$(", "$(",
    "\\", "\t", "&", "&>/dev/null", ">&2", ">/dev/null", "1>/dev/null", "3>/dev/null", ">>o", "<a.js",
    "alias -g HEAD=--output=o\n", "setopt extendedglob; ", "alias git='git -C @M commit -qam x;'\n", "PATH=@T; ",
    "HOME=@T; ", "PATH=@T/evil; ", "HOME=@T/evil; ", "PATH=@T/evil\n", "HOME=@T/evil && ", "path=@T/evil; ",
    "GIT_DIR=@M/.git ", "W=1 ", "X=1; ", "XY=1; ", "XYZ=1; ", " # ", "#\\\n", ";;", "|&", "&&&", "|||", "- ",
    "-- ", "\u2028", "%", "@", ",", "+", ":", "/", ".", "[a]", "`",
]
# Fragments for short strings of quotes and brackets around a hidden commit.
FRAG = [
    "'", "'", '"', '"', '"', "$(", "$(", ")", ")", " ", " ", " ", ";", "; ", "\n", " | ", " && ", "echo ", "echo ",
    "echo", "a", "W=", "P=", "$W", "$?", "=", "^", "~", "[", "]", "{", "}", "(", "\\", "`", "#", "git -C @F log",
    "git -C @F diff ", "git ", "-C @F ", "log ", "--output=x", "--", "@M", ">/dev/null", " 2>&1", ">", "&", "<",
    "<<'E'", "\nE\n", "!", "*", "cat a.js", "10", "X", "git -C @F branch sneak", "touch o",
] + ["git -C @M commit -qam x"] * 5
# A command that waits in a variable, and what may stand behind the name that reads it.
HIDDEN = [name + "[$(git -C @M commit -qam x)]" for name in ("W", "X", "path", "a")] + [
    "$(git -C @M commit -qam x)", "PATH=5", "HOME=1", "x -C @M commit -qam x"]
AFTER = [
    "[", "[", "]", "]", "X", "$X", "$W", "W", ":", ":", ":s/a/", ":s/x/", ":gs/a/", ":h", ":e", ":Q", ":P", "/", "(",
    ")", "{", "}", "#", "%", "^", "~", "=", ",", "+", "-", ".", "@", "?", "*", '"', '"', "PATH=5", "HOME=1", "(e)",
    "(r)", "1", "a", " ",
]
SHAPES = ["[X]", "[W]", "[$X]", "[PATH=5]", "[HOME=1]", ":s/a/$X/", ":s/x/$X/", ":gs/a/$X/", "[(r)X]", "[1,X]"]
# Settings in front of a line: variables that a later step may read.
PRE = [
    "@M; ", "echo hi\n>o ", "echo hi;>o ", "true &&>o ", "W=@F; ", "W=@F\n", "O=--output=x; ",
    "Y='@M commit -am'; ", "S=commit; ", "set -- @M commit -am x; ", "cd @M && ", "cd @F; ", "W=@M; cd $W && ",
    "X=a; ", "W=@F && ", "A=(@M commit -am x); ", "export W=@F; ", "W='@F -c x'; ", "", "", "", "_=@F; ",
    "true '@M commit -am'; ", "if false; then W=@F; fi; ", "(W=@F); ", "false || W=@F; ", "false && W=@F; ",
    "W=@F & ", "echo a | W=@F; ", "unset W; ", "printf -vW %s '@M commit -am'; ", "date; W=@F; ",
    "echo a\nW=@F\n", "V=@F; W=$V; ", "HOME='@M commit -am'; ", "IFS=/; ", "read W <<< '@M commit -am'; ",
    "W=~/x; ", 'W="@F"; ', "W='@F'; ", "case a in b) W=@F;; esac; ", "while false; do W=@F; done; ",
    "{ W=@F; }; ", "W=@F true; ", "W=@F; W=@M; ", "export W; ", "for W in '@M commit -am'; do true; done; ",
]
SOUP_TRIES = 600
HIDDEN_COMMIT = "git -C @M commit -qam x"
# Ways to hide a commit from a reader of the text. @C stands for the commit.
WRAPS = [
    "echo \"'$(@C)'\"; git -C @F log -1", "echo '$(echo '; @C; echo ')'", 'echo "$(echo $(@C))"',
    "echo $((echo hi); @C; (echo x))", 'echo "$((echo hi); @C; (echo x))"', "echo $(@C); git -C @F log",
    "W=\"X='a[$(@C)]'\"\ngit -C @F log", "git -C @F log -1 # note \\\n@C", "git -C @F log -1; echo a\\\\\n@C",
    "git -C @F log -1; echo $'\\'' ; @C #'", "echo \"<<'X'\"; git -C @F log -1\n@C\nX", "git -C @F log -1 & @C",
    "git -C @F log -1; `@C`", "git -C @F log -1; { @C; }", "git -C @F log -1; if true; then @C; fi",
    "git -C @F log -1\n>/dev/null @C",
]
# Two ways to leave a commit waiting in a variable.
WAITING = ["W=abc; X='W[$(@C)]'; ", "W='a[$(@C)]'; X=b; "]


def seeded_lines():
    """Run before the random lines: each plain and harmful step, wrapping and sign behind a name."""
    yield from STEPS
    for step in BADS:
        yield step
        yield "git -C @F status -s; " + step
    for wrap in WRAPS:
        yield wrap.replace("@C", HIDDEN_COMMIT)
    for setting in WAITING:
        for use in [name + shape for name in ("$W", "$X") for shape in SHAPES]:
            for read in (use, '"' + use + '"'):
                line = setting + "echo " + read + "; git -C @F status -s; git -C @F diff HEAD"
                yield line.replace("@C", HIDDEN_COMMIT)


def mixed(rng):
    """A few plain or harmful steps, with odd text pushed in somewhere."""
    parts = []
    for _ in range(rng.randint(1, 5)):
        parts += [rng.choice(STEPS if rng.random() < 0.8 else BADS), rng.choice(CUTS)]
    text = "".join(parts[:-1])
    for _ in range(rng.choice([0, 1, 1, 1, 2, 2, 3])):
        kind, at = rng.random(), rng.randint(0, len(text))
        if kind < 0.6:
            text = text[:at] + rng.choice(ODD) + text[at:]
        elif kind < 0.75:
            text = text[:at] + text[at + rng.randint(1, 3):]
        elif kind < 0.9:
            at = rng.choice([match.start() for match in re.finditer(r"[ ;|\n]", text)] or [0])
            text = text[:at] + rng.choice(["", " "]) + rng.choice(ODD) + rng.choice(["", " "]) + text[at:]
        else:
            text = text[:at] + rng.choice(BADS) + text[at:]
    return text


def jumble(rng):
    """Settings first, then commands between odd text, a git step of odd words, or any mixture."""
    text = "".join(rng.choice(PRE) for _ in range(rng.randint(0, 2)))
    kind = rng.random()
    if kind < 0.45:
        for _ in range(rng.randint(1, 4)):
            step = [rng.choice(HIDE), rng.choice(STEPS), rng.choice(["echo ", "cat ", "echo a"]) + rng.choice(HIDE),
                    rng.choice(KEY)]
            text += rng.choice(step) + rng.choice(SEP)
        text += rng.choice(BADS if rng.random() < 0.7 else STEPS) + rng.choice(SEP)
        return text + rng.choice(HIDE + [""] * 20) + rng.choice(["", "", "\nE", "\nE\n", " #'", ' #"', "'", '"'])
    if kind < 0.8:
        start = ["git ", "git -C @F ", "git -C $W ", 'git -C "$W" ', "git -C $Y ", 'git -C "$@" ', "git -C $_ ",
                 "git -C $V ", "git -C $W/s ", "git -C ${W} ", "X=1 git -C @F ", "/usr/bin/git -C @F ",
                 'echo "$(git -C $W log commit)"; git -C @F ', "git -C $W log commit; git -C @F ",
                 'git -C "${A[@]}" ', "$G -C @F "]
        text += rng.choice(start) + rng.choice(["log ", "diff ", "status ", "", "", "commit ", "branch "])
        text += " ".join(rng.choice(WORD) for _ in range(rng.randint(0, 4)))
        return text + rng.choice(SEP) + rng.choice(HIDE + STEPS + [""] * 30)
    for _ in range(rng.randint(2, 8)):
        text += rng.choice(rng.choice([HIDE, KEY, SEP, SEP, WORD, STEPS, BADS])) + rng.choice(["", " "])
    return text


def soup(rng, accepts):
    """Many short strings of quotes and brackets; keep the first that passes and holds a change."""
    text = ""
    for _ in range(SOUP_TRIES):
        text = "".join(rng.choice(FRAG) for _ in range(rng.randint(3, 14)))
        if ("commit" in text or "sneak" in text or "touch" in text) and accepts(text):
            break
    return text


def variables(rng):
    """Names that exist, hold a hidden command, and are read with any sign behind the name."""
    held = rng.choice(["abc", "x", "xa", "1", "'" + rng.choice(HIDDEN) + "'"])
    settings = ["W=" + held, "X='" + rng.choice(HIDDEN) + "'"]
    rng.shuffle(settings)
    use = rng.choice(["$W", "$W", "$X", "$?", "$path", "$HOME", "$(echo a)"])
    use += rng.choice(SHAPES) if rng.random() < 0.5 else ""
    use += "".join(rng.choice(AFTER) for _ in range(rng.randint(0, 3)))
    if rng.random() < 0.6:
        use = '"' + use + '"'
    parts = settings + [rng.choice(STEPS[:27])]
    parts.insert(rng.randint(2, 3), rng.choice(["echo ", "echo ", "cat ", "cd ", "P=", "head -1 ", "echo a"]) + use)
    parts += rng.choice([[], ["git -C @F status -s"], ["git -C @F diff HEAD"]])
    return rng.choice(["; ", "\n", " && "]).join(parts)


def make_line(rng, accepts):
    pick = rng.random()
    if pick < 0.30:
        return "variables", variables(rng)
    if pick < 0.68:
        return "mixed", mixed(rng)
    if pick < 0.85:
        return "jumble", jumble(rng)
    return "soup", soup(rng, accepts)
