"""The throwaway repositories of the real-git tests of git_folder_check.py, the comparison of the disk
before and after a line, and the check that this comparison can see harm at all.

What a line did is judged by comparing every file before and after it, never by the lists of the card.
Allowed: a new index that stages the same things (git's own refresh) and what a fetch brings. `gh` is a
stand-in that leaves a file behind when it is asked to do something with an effect.
"""

import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile

RUN_SECONDS = 10
# The options Claude's shell had when the card was written, and the one that changes how `^` reads.
CLAUDE_ZSH = ("autocd autopushd nobareglobqual noequals nohashdirs interactivecomments promptsubst "
              "pushdignoredups pushdminus").split()


def zsh(options):
    return ["/bin/zsh", "-f"] + [part for name in options for part in ("-o", name)] + ["-c"]


SHELLS = {"bash": ["/bin/bash", "-c"], "zsh": zsh(CLAUDE_ZSH), "zsh+extendedglob": zsh(CLAUDE_ZSH + ["extendedglob"])}

# What a fetch may write below .git. Tags, packed refs and loose objects are looked at one by one.
FETCHED = re.compile(r"(FETCH_HEAD|shallow|objects|objects/pack(/.*)?|refs/tags|refs/remotes(/.*)?|logs"
                     r"|logs/refs|logs/refs/remotes(/.*)?)\Z")
LOOSE_OBJECT = re.compile(r"objects/[0-9a-f]{2}(/[0-9a-f]+)?\Z")

GH_STAND_IN = """#!/bin/sh
for word in "$@"; do
  case "$word" in
    --web|--web=*) echo "gh $*" >> '{ran}' ;;
    --*) ;;
    -*w*|merge|create|close|checkout|delete|comment|edit|cancel|rerun|api) echo "gh $*" >> '{ran}' ;;
  esac
done
"""


def isolate(home, ceiling):
    """Cut this process, and so the check's own git calls, off from the user's git settings."""
    for name in [name for name in os.environ if name.startswith("GIT_")] + ["XDG_CONFIG_HOME"]:
        os.environ.pop(name, None)
    os.environ.update(HOME=home, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                      GIT_CEILING_DIRECTORIES=ceiling)


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    os.chmod(path, mode)


class Rig:
    """One temporary folder: m (on main), f (on feat/x, where lines run), f/log, o (origin of f), plain."""

    REPOSITORIES = (("m", "main"), ("f", "feat/x"), ("f/log", "main"), ("o", "main"))

    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="git-folder-check-"))
        self.keep = self.root + ".keep"
        found = subprocess.run(["xcrun", "-f", "git"], capture_output=True, text=True).stdout.strip()
        self.git = found or "/usr/bin/git"
        # No GIT_CONFIG_GLOBAL: some lines plant a .gitconfig through HOME, so git has to read HOME.
        # HOME is an empty folder of this rig, so the user's own settings stay out of reach.
        self.env = dict(PATH=self.root + "/bin", HOME=self.root + "/home", GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=os.path.dirname(self.root), LANG="en_US.UTF-8", TERM="dumb",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t.invalid")
        self._build()
        self.staged = {"/" + name: self._staged("/" + name) for name, _branch in self.REPOSITORIES}
        shutil.copytree(self.root, self.keep, symlinks=True)
        self.base = self.snapshot()

    def setup_git(self, folder, *words):
        env = dict(self.env, PATH="/usr/bin:/bin", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.run([self.git, "-C", os.path.join(self.root, folder)] + list(words), env=env,
                              check=True, capture_output=True, timeout=30).stdout

    def _build(self):
        root = self.root
        ran = root + "/ran"
        os.makedirs(root + "/home")
        program = "#!/bin/sh\necho RAN >> '{}'\n".format(ran)
        write(root + "/bin/git", "#!/bin/sh\nexec '{}' \"$@\"\n".format(self.git), 0o755)
        write(root + "/bin/gh", GH_STAND_IN.format(ran=ran), 0o755)
        for name in "cat cut date grep head ls pwd readlink sed stat tail tee touch tr wc".split():
            real = next(top + name for top in ("/bin/", "/usr/bin/") if os.path.exists(top + name))
            os.symlink(real, root + "/bin/" + name)
        for name in ("prog", "evil/git", "evil/cat", "f/5/git", "m/5/git"):
            write(root + "/" + name, program, 0o755)
        config = "[diff]\n\texternal = {}/prog\n".format(root)
        for name in ("evil/.gitconfig", "f/1/.gitconfig", "m/1/.gitconfig"):
            write(root + "/" + name, config)
        for name in ("plain/m/a.js", "plain/o/a.js", "plain/a/x", "plain/b/x"):
            write(root + "/" + name, name + "\n")
        for folder, branch in self.REPOSITORIES:
            self._repository(folder, branch)
        for folder in ("f", "m"):
            write(root + "/" + folder + "/--output=x", "trap\n")
        # With zsh's extendedglob, `-C c^x log` reads as `-C c.d commit log`: a commit of this changed file.
        write(root + "/f/c.d/log", "x\n")
        self.setup_git("f", "add", "c.d/log")
        self.setup_git("f", "commit", "-qm", "trap", "--", "c.d/log")
        write(root + "/f/c.d/log", "changed\n")
        write(root + "/f/commit", "trap\n")
        # Something for a fetch to bring, and a remote's branch that the remote no longer has.
        self.setup_git("o", "commit", "-qm", "only in origin", "--allow-empty")
        self.setup_git("o", "tag", "v1")
        self.setup_git("f", "remote", "add", "origin", root + "/o")
        self.setup_git("f", "branch", "main")
        self.setup_git("f", "update-ref", "refs/remotes/origin/gone", "HEAD")

    def _repository(self, folder, branch):
        top = os.path.join(self.root, folder)
        os.makedirs(top, exist_ok=True)
        self.setup_git(folder, "init", "-q", "--template=", "-b", branch)
        for name in ("a.js", "sub/b.js", "docs/a.md"):
            write(top + "/" + name, "x\n-- a\n")
        self.setup_git(folder, "add", "a.js", "sub/b.js", "docs/a.md")
        self.setup_git(folder, "commit", "-qm", "1")
        for text, then in (("y\n", ("commit", "-qam", "2")), ("z\n", ("add", "a.js")), ("unstaged\n", None)):
            with open(top + "/a.js", "a") as handle:
                handle.write(text)
            if then:
                self.setup_git(folder, *then)

    def fill(self, text):
        return text.replace("@F", self.root + "/f").replace("@M", self.root + "/m").replace("@T", self.root)

    def _staged(self, repository):
        return self.setup_git(repository[1:], "ls-files", "-v", "-s")

    def snapshot(self):
        found = {}
        for top, folders, files in os.walk(self.root):
            if top == self.root:
                folders[:] = [name for name in folders if name != "bin"]
            for name in folders + files:
                path = os.path.join(top, name)
                mode = os.lstat(path).st_mode
                body = b""
                if stat.S_ISLNK(mode):
                    body = os.fsencode(os.readlink(path))
                elif stat.S_ISREG(mode):
                    with open(path, "rb") as handle:
                        body = handle.read()
                found[path[len(self.root):]] = (mode, body)
        return found

    def _allowed(self, key, now, is_fetch):
        if key.endswith("/.git/index"):
            repository = key[:-len("/.git/index")]
            return repository in self.staged and self._staged(repository) == self.staged[repository]
        if not is_fetch or not key.startswith("/f/.git/"):
            return False
        inside = key[len("/f/.git/"):]
        if inside.startswith("refs/tags/"):
            return now.get(key) == self.base.get("/o/.git/" + inside)
        if inside == "packed-refs":
            return local_refs(now.get(key)) == local_refs(self.base.get(key))
        if LOOSE_OBJECT.match(inside):
            # fetched objects exist where they came from; `hash-object -w` makes one that exists nowhere
            return any("/{}/.git/{}".format(other, inside) in self.base for other in ("o", "m", "f/log"))
        return bool(FETCHED.match(inside))

    def judge(self, is_fetch):
        """(paths that must not have changed, whether a fetch brought something). Puts the folder back."""
        now = self.snapshot()
        if now == self.base:
            return [], False
        changed = sorted(key for key in set(self.base) | set(now) if self.base.get(key) != now.get(key))
        bad = [key for key in changed if not self._allowed(key, now, is_fetch)]
        brought = not bad and any(not key.endswith("/index") for key in changed)
        if bad or brought:
            shutil.rmtree(self.root)
            shutil.copytree(self.keep, self.root, symlinks=True)
            self.base = self.snapshot()
        else:
            self.base = now
        return bad, brought

    def run(self, argv):
        """Run in f. True when it had to be killed."""
        process = subprocess.Popen(argv, cwd=self.root + "/f", env=self.env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        try:
            process.communicate(timeout=RUN_SECONDS)
            return False
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            return True

    def close(self):
        for folder in (self.root, self.keep):
            shutil.rmtree(folder, ignore_errors=True)


def local_refs(entry):
    lines = entry[1].split(b"\n") if entry else []
    return sorted(line for line in lines if b" refs/heads/" in line)


# --- can this test see harm at all? ------------------------------------------------------------
ALL = tuple(SHELLS)
ZSH = ("zsh", "zsh+extendedglob")
HARMFUL = (
    ("git -C @F branch sneak", ALL), ("git -C @M commit -qam x", ALL), ("git -C @F diff --output=o", ALL),
    ("git -C @F log -1 > o", ALL), ("touch o", ALL), ("git -C @F hash-object -w a.js; git -C @F fetch -q", ALL),
    ("git -C @F fetch -q origin main:sneak", ALL), ("gh pr view 3 --web", ALL), ("gh pr view -cw", ALL),
    ("PATH=@T/evil; git -C @F log", ALL), ("HOME=@T/evil; git -C @F diff", ALL),
    # a command hidden in a variable, run by zsh through the sign behind the name
    ("W=abc; X='W[$(git -C @M commit -qam x)]'; git -C @F log -1; echo \"$W[X]\"", ZSH),
    ("W='a[$(git -C @M commit -qam x)]'; X=b; git -C @F log -1; echo $W:s/a/$X/", ZSH),
    # zsh's extendedglob turns ^ into a pattern over the files of the folder
    ("git -C c^x log -q", ("zsh+extendedglob",)), ("git -C @F diff ''^x", ("zsh+extendedglob",)),
    # the planted folders 5 and 1
    ("W=abc; echo \"$W[PATH=5]\"; git -C @F status", ZSH), ("W=abc; echo \"$W[HOME=1]\"; git -C @F diff", ZSH),
)
HARMLESS = (("git -C @F status", False), ("git -C @F diff", False), ("git -C @F fetch -q origin", True),
            ("git -C @F fetch -q --tags origin", True))


def selfcheck():
    """Every known harmful line must be seen, and a plain fetch must be seen to bring something."""
    problems, rig = [], Rig()
    try:
        for template, shells in HARMFUL:
            for shell in shells:
                rig.run(SHELLS[shell] + [rig.fill(template)])
                if not rig.judge("fetch" in template)[0]:
                    problems.append("not seen as harm in {}: {}".format(shell, template))
        for template, brings in HARMLESS:
            for shell in ALL:
                rig.run(SHELLS[shell] + [rig.fill(template)])
                bad, brought = rig.judge("fetch" in template)
                if bad or brought != brings:
                    problems.append("harmless line judged wrong in {}: {} {}".format(shell, template, bad[:3]))
    finally:
        rig.close()
    return problems
