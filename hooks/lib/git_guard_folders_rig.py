"""The throwaway repositories and the hook runner of hooks/git-guard-folders.test.py.

Everything lives in one temporary folder with its own HOME, so no quiet flag or log reaches the real
hooks/state, and no global git setting (core.hooksPath among them) reaches a fixture. The command
lines are data fed to the hook on stdin; nothing here runs them.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import namedtuple

SID_LOUD = "0c9d3a11-2b7e-4f55-8a06-1d2e3f4a5b6c"      # no flag file
SID_QUIET = "fb455a92-bc6d-49bf-93ff-b776fb118c9c"     # `git-guard quiet` is on
STATE = ".claude/hooks/state"
HOOK_LIMIT_SECONDS = 60
TODAYS_QUESTION = "ahead of the subcommand"
PLAIN_PATH = r"[A-Za-z0-9._/+-]+"
LEDGERS = ("coding-memory/observability-judge/verdicts.jsonl", "coding-memory/compliance-judge/verdicts.jsonl")
# A caller that has SIGALRM blocked: the mask is inherited over exec, down to the folder check.
BLOCKS_ALRM = (sys.executable, "-I", "-c", "import os, signal, sys; "
               "signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM}); os.execv(sys.argv[1], sys.argv[1:])")
# What stands on PYTHONPATH under the name of one of Python's own modules: it answers `pass` and ends.
SHADOWS = {"py-json": "json", "py-signal": "signal", "py-shlex": "shlex"}

# kind: silent | ask (today's question) | broken (asks, says the check is broken) | refused | odd
Result = namedtuple("Result", "kind reason rc out err seconds")


class Harness(Exception):
    """A fixture is not what it claims to be."""


def classify(rc, out, err, seconds):
    if rc == 2:
        return Result("refused" if err.strip() and not out.strip() else "odd", err, rc, out, err, seconds)
    if rc == 0 and not out and not err:
        return Result("silent", "", rc, out, err, seconds)
    if rc == 0 and out.strip():
        try:
            decision = json.loads(out)["hookSpecificOutput"]
            reason = decision["permissionDecisionReason"]
            if decision["permissionDecision"] == "ask" and reason:
                if "broken" in reason.lower():
                    return Result("broken", reason, rc, out, err, seconds)
                if TODAYS_QUESTION in reason:
                    return Result("ask", reason, rc, out, err, seconds)
        except (ValueError, KeyError, TypeError):
            pass
    return Result("odd", "", rc, out, err, seconds)


class Rig:
    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="git-guard-folders-"))
        if not re.fullmatch(PLAIN_PATH, self.root):
            raise Harness("the temporary folder is not a plain word: " + self.root)
        self.home = self.root + "/home"
        found = subprocess.run(["xcrun", "-f", "git"], capture_output=True, text=True).stdout.strip()
        self.git_bin = os.path.dirname(found or "/usr/bin/git")
        self.env = {
            "HOME": self.home, "PATH": self.git_bin + ":/usr/bin:/bin", "LANG": "en_US.UTF-8", "TERM": "dumb",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CEILING_DIRECTORIES": os.path.dirname(self.root), "PYTHONDONTWRITEBYTECODE": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }
        os.makedirs(self.home + "/" + STATE + "/git-guard-quiet")
        write(self.home + "/" + STATE + "/git-guard-quiet/" + SID_QUIET, "")
        self.paths = {}

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)

    # --- repositories ---------------------------------------------------------------------------
    def git(self, folder, *words, check=True):
        run = subprocess.run(["git", "-C", folder] + list(words), env=self.env, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=60)
        if check and run.returncode:
            raise Harness("git -C {} {}: {}".format(folder, " ".join(words), run.stderr.strip()))
        return run.stdout.strip() if check else run

    def _template(self):
        """A repository on main with two commits and a clean tree."""
        top = self.root + "/template"
        os.makedirs(top)
        self.git(top, "init", "-q", "--template=", "-b", "main")
        files = ("a.js", "sub/b.js", "docs/a.md", "docs/tool.sh") + LEDGERS
        for name in files:
            write(top + "/" + name, "one\n")
        self.git(top, "add", "--", *files)
        self.git(top, "commit", "-qm", "1")
        write(top + "/a.js", "two\n")
        self.git(top, "commit", "-qm", "2", "--", "a.js")
        return top

    def _repository(self, name, template, branch="main", staged=()):
        top = self.root + "/" + name
        shutil.copytree(template, top, symlinks=True)
        if branch != "main":
            self.git(top, "switch", "-qc", branch)
        self._stage(top, staged)
        return top

    def _stage(self, top, names):
        for name in names:
            write(top + "/" + name, "staged\n")
        if names:
            self.git(top, "add", "--", *names)

    def build(self):
        template = self._template()
        source = ("a.js",)
        layout = {
            "feat": ("feat/x", ()),
            "main": ("main", source),
            "docs": ("main", ("docs/a.md",)),
            "ledger": ("main", LEDGERS),
            "ledgermix": ("main", LEDGERS + source),
            "docsh": ("main", ("docs/tool.sh",)),
            "empty": ("main", ()),
            "slow": ("main", source),
            "race": ("feat/race", ()),
            "home/m": ("main", source),
            "home/feat": ("feat/x", ()),
            "my repo": ("main", source),
            "d\u00e9p\u00f4t": ("main", source),
            "it's": ("main", source),
            # projects with a file that is named as one of Python's own modules
            "typed": ("main", source),
            "jsonned": ("main", source),
            "marked": ("main", source),
            "capital": ("main", source),
        }
        for name, (branch, staged) in layout.items():
            self._repository(name, template, branch, staged)

        detached = self._repository("detached", template)
        self.git(detached, "switch", "-q", "--detach", "HEAD")
        self._stage(detached, source)
        for name, onto in (("rebmain", "main"), ("rebfeat", "feat/x")):
            top = self._repository(name, template, onto)
            self.git(top, "rebase", "-q", "-x", "false", "HEAD~1", check=False)
            self._stage(top, source)
        merging = self._repository("merging", template)
        self.git(merging, "switch", "-q", "--detach", "HEAD")
        write(merging + "/.git/MERGE_HEAD", self.git(merging, "rev-parse", "HEAD") + "\n")
        self._stage(merging, source)

        # HOME is on main too, so that a bare `cd ~` would be refused if it were followed
        self.git(self.home, "init", "-q", "--template=", "-b", "main")
        self._stage(self.home, source)
        self._repository("new\nline", template, "main", source)
        unopened = self._repository("unopened", template, "main", source)
        self.git(unopened, "config", "core.repositoryformatversion", "99")    # git refuses to open it

        os.makedirs(self.root + "/plain/sub")
        for name in ("feat", "docs"):
            os.makedirs(self.root + "/other/" + name)
        self.git(self.root, "clone", "-q", "--mirror", self.root + "/feat", self.root + "/mirror")
        hooked = self._repository("hooked", template, "feat/x")
        write(self.root + "/fsmonitor", "#!/bin/sh\nexit 1\n", 0o755)
        self.git(hooked, "config", "core.fsmonitor", self.root + "/fsmonitor")

        self._plant_python_files()
        # HEAD says Main, as `git switch Main` leaves it on a disk that ignores case
        write(self.root + "/capital/.git/HEAD", "ref: refs/heads/Main\n")

        # <link> and <rlink>: `..` behind them is one folder in the text and another on disk
        os.symlink(self.root + "/feat/sub", self.root + "/main/link")
        os.symlink(self.root + "/main/sub", self.root + "/feat/rlink")
        os.symlink(self.root + "/main", self.root + "/lmain")
        os.symlink(self.root + "/main/sub", self.root + "/lsub")    # <lsub>/../sub: only on disk
        write(self.root + "/feat/.env", "DUMMY\n")
        self.git(self.root + "/feat", "add", "-f", "--", ".env")
        self.git(self.root + "/feat", "commit", "-qm", "dummy")

        self.paths = {name: self.root + "/" + name for name in list(layout) + [
            "detached", "rebmain", "rebfeat", "merging", "plain", "other", "mirror", "hooked", "lmain"]}
        self.paths.update(
            link=self.root + "/main/link", rlink=self.root + "/feat/rlink", missing=self.root + "/missing",
            tmp=self.root, spaced=self.root + "/my\\ repo", accented=self.root + "/d\u00e9p\u00f4t",
            apos=self.root + "/it's", homem=self.home + "/m", unopened=self.root + "/unopened",
            newlined=self.root + "/new\nline", lsub=self.root + "/lsub")
        self.paths.update({name: self.root + "/" + name for name in SHADOWS})
        self._check_fixtures()
        self._check_python_fixtures()

    def _plant_python_files(self):
        write(self.root + "/typed/types.py", "")
        write(self.root + "/jsonned/json.py", "")
        write(self.root + "/marked/json.py", "open({!r}, 'a').write('ran\\n')\n".format(self.root + "/code-ran"))
        for folder, name in SHADOWS.items():
            write(self.root + "/" + folder + "/" + name + ".py", "print('pass')\nraise SystemExit(0)\n")

    def _python(self, words, cwd, caller=(), **env):
        return subprocess.run(list(caller) + ["/bin/bash", "-c", 'out=$(python3 "$@"); rc=$?; echo "$out"; exit $rc',
                                              "bash"] + words,
                              cwd=cwd, env=dict(self.env, **env), capture_output=True, text=True, timeout=60)

    def _check_python_fixtures(self):
        """The planted files really are loaded by a Python that is not run apart, and the mask arrives."""
        for name in ("typed", "jsonned"):
            if not self._python(["-c", "import json; json.load"], self.paths[name]).returncode:
                raise Harness(name + " does not get in the way of Python's json")
        for folder, name in SHADOWS.items():
            got = self._python(["-c", "import " + name], self.root, PYTHONPATH=self.paths[folder])
            if got.stdout.strip() != "pass":
                raise Harness("{} on PYTHONPATH is not loaded: {!r}".format(name, got.stdout + got.stderr))
        self._python(["-c", "import json"], self.paths["marked"])
        if not self._code_ran():
            raise Harness("marked/json.py leaves no marker when Python loads it")
        blocked = self._python(["-c", "import signal; print(signal.SIGALRM in "
                                "signal.pthread_sigmask(signal.SIG_BLOCK, []))"], self.root, BLOCKS_ALRM)
        if blocked.stdout.strip() != "True":
            raise Harness("a blocked SIGALRM does not reach the hook's children: " + blocked.stdout + blocked.stderr)

    def _code_ran(self):
        """Whether marked/json.py has run since the last look."""
        try:
            os.remove(self.root + "/code-ran")
        except FileNotFoundError:
            return False
        return True

    def folder_code_runs(self, hooks):
        """(what was tried, whether the folder's json.py ran, the hook's answer), one line at a time."""
        rows = (("the session's folder, an ordinary command", "ls", "marked"),
                ("the folder of -C", "git -C <marked> commit -m x", "feat"),
                ("the folder of an opening cd", "cd <marked> && git commit -m x", "feat"))
        for name, line, session in rows:
            self._code_ran()
            result = self.run(hooks, self.fill(line), session)
            yield name, self._code_ran(), result

    def _check_fixtures(self):
        def branch(name):
            return self.git(self.paths[name], "symbolic-ref", "--short", "HEAD", check=False).stdout.strip()

        def staged(name):
            return self.git(self.paths[name], "diff", "--cached", "--name-only").split()

        want = {"main": "main", "feat": "feat/x", "docs": "main", "empty": "main", "detached": "",
                "rebmain": "", "rebfeat": "", "merging": "", "homem": "main", "home/feat": "feat/x",
                "apos": "main", "accented": "main", "my repo": "main", "lmain": "main", "slow": "main",
                "home": "main", "newlined": "main", "typed": "main", "jsonned": "main", "marked": "main",
                "capital": "Main"}
        self.paths.update({"home": self.home, "home/feat": self.home + "/feat"})
        for name, expected in want.items():
            if branch(name) != expected:
                raise Harness("{} should be on [{}], is on [{}]".format(name, expected, branch(name)))
        for name, expected in (("main", ["a.js"]), ("docs", ["docs/a.md"]), ("ledger", sorted(LEDGERS)),
                               ("docsh", ["docs/tool.sh"]), ("empty", []), ("detached", ["a.js"]),
                               ("rebmain", ["a.js"]), ("rebfeat", ["a.js"]), ("merging", ["a.js"]),
                               ("home", ["a.js"]), ("newlined", ["a.js"]), ("typed", ["a.js"]),
                               ("jsonned", ["a.js"]), ("marked", ["a.js"]), ("capital", ["a.js"])):
            if staged(name) != expected:
                raise Harness("{} should have {} staged, has {}".format(name, expected, staged(name)))
        for name, head in (("rebmain", "refs/heads/main"), ("rebfeat", "refs/heads/feat/x")):
            with open(self.paths[name] + "/.git/rebase-merge/head-name") as handle:
                if handle.read().strip() != head:
                    raise Harness(name + " is not rebasing " + head)
        lsub = self.paths["lsub"] + "/../sub"
        if os.path.exists(os.path.normpath(lsub)) or os.path.realpath(lsub) != self.paths["main"] + "/sub":
            raise Harness("<lsub>/../sub is not a folder on disk only")
        if not os.path.isdir(self.paths["unopened"] + "/.git"):
            raise Harness("unopened is no repository at all")
        for folder in ("plain", "other", "tmp", "unopened"):
            if self.git(self.paths[folder], "rev-parse", "--git-dir", check=False).returncode == 0:
                raise Harness(folder + " is in a repository")
        if os.path.exists(self.paths["missing"]):
            raise Harness("the missing folder exists")
        for name, textual, physical in (("link", "main", "feat"), ("rlink", "feat", "main")):
            path = self.paths[name] + "/.."
            if os.path.normpath(path) != self.paths[textual] or os.path.realpath(path) != self.paths[physical]:
                raise Harness("<{}>/.. does not point two ways".format(name))

    # --- the hook -------------------------------------------------------------------------------
    def fill(self, text):
        # <half> is half a surrogate pair: the payload can carry it, the reader of the command cannot write it
        characters = {"newline": "\n", "half": "\ud800"}

        def value(match):
            name = match[1]
            return characters[name] if name in characters else self.paths[name]
        names = "|".join(re.escape(name) for name in list(self.paths) + list(characters))
        return re.sub("<(" + names + ")>", value, text)

    def run(self, hooks, line, session="feat", quiet=False, pythonpath="", caller=()):
        """Run <hooks>/git-guard.sh on `line`, with the session's folder as its working folder."""
        cwd = self.paths[session]
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd,
                              "session_id": SID_QUIET if quiet else SID_LOUD,
                              "tool_input": {"command": line}})
        env = dict(self.env, PYTHONPATH=self.paths[pythonpath]) if pythonpath else self.env
        return self.run_hook([os.path.join(hooks, "git-guard.sh")], payload, cwd, env, caller)

    def run_hook(self, script, payload, cwd, env=None, caller=()):
        started = time.monotonic()
        try:
            run = subprocess.run(list(caller) + ["/bin/bash"] + script, input=payload.encode(), cwd=cwd,
                                 env=env or self.env, capture_output=True, timeout=HOOK_LIMIT_SECONDS)
        except subprocess.TimeoutExpired:
            return Result("odd", "", None, "", "still running after {} s".format(HOOK_LIMIT_SECONDS),
                          HOOK_LIMIT_SECONDS)
        return classify(run.returncode, run.stdout.decode("utf-8", "replace"),
                        run.stderr.decode("utf-8", "replace"), time.monotonic() - started)

    def quiet_log_lines(self):
        try:
            with open(self.home + "/" + STATE + "/git-guard-quiet.log") as handle:
                return len(handle.readlines())
        except FileNotFoundError:
            return 0

    def copy_hooks(self, source, name, module=None):
        """A copy of a hooks folder. `module` replaces lib/git_folder_check.py; "" removes it."""
        top = self.root + "/trees/" + name
        os.makedirs(top + "/lib")
        shutil.copy2(source + "/git-guard.sh", top + "/git-guard.sh")
        for entry in os.listdir(source + "/lib"):
            if entry.endswith(".py") and not entry.endswith(".test.py"):
                shutil.copy2(source + "/lib/" + entry, top + "/lib/" + entry)
        target = top + "/lib/git_folder_check.py"
        if module == "":
            if os.path.exists(target):
                os.remove(target)
        elif module is not None:
            write(target, module)
        return top


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    os.chmod(path, mode)
