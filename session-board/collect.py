"""Every read the session board makes on this Mac: the session list from `claude`, a session's own file, a folder's
branch and the feature card it names, the worktrees of the main checkout, and the feature cards themselves.

`run` is the one place that starts a program. Each read answers with None, or with a value that says "not answered",
when its source is missing, slow or odd; none of them prints or logs, none keeps a cache, and none raises but
`session_files`, which lets out an error in listing a folder that is there.

Spec: docs/features/session-board.md, Contract 1 (what a session's file and a feature card say), Contract 2 (which
card a folder names, which copy answers) and Contract 4 (the limits). Standard library only, Python 3.9.
"""

import json
import os
import re
import signal
import stat
import subprocess
import sys
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Set

_HERE = os.path.dirname(os.path.abspath(__file__))
_LIB = os.path.join(os.path.dirname(_HERE), "hooks", "lib")
if _LIB not in sys.path:
    sys.path.append(_LIB)

from feature_tasks import STRICT_RE  # noqa: E402
import stage  # noqa: E402
from stage import Card  # noqa: E402
from links import BY_BRANCH, Copy, Entry, FileFacts, Folder, Named, best_copy, folder_names  # noqa: E402


class Tools(NamedTuple):
    claude: str
    gh: str
    git: str


TOOLS = Tools(os.path.expanduser("~/.local/bin/claude"), "/opt/homebrew/bin/gh", "/usr/bin/git")

SESSIONS_SECONDS = 5
GIT_SECONDS = 2
KILL_WAIT = 1.0  # how long to wait for a killed process; a grandchild outside the group may still hold its pipe
FILE_LIMIT = 1024 * 1024
WORD_FIELD = "status"  # the field of a session's file that holds the word below
SHELL_WORD = "shell"
FEATURES = "docs/features"
HEADS = "refs/heads/"
NOT_ANSWERED = Folder(False, None, None, Named())


# ------------------------------------------------------------------ starting a program

def _kill_group(proc: "subprocess.Popen[bytes]") -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.wait(timeout=KILL_WAIT)
    except subprocess.TimeoutExpired:
        pass


def _close(proc: "subprocess.Popen[bytes]") -> None:
    for pipe in (proc.stdin, proc.stdout):
        if pipe is None:
            continue
        try:
            pipe.close()
        except OSError:
            pass


def run(argv: Sequence[str], seconds: float, cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None,
        stdin: Optional[bytes] = None) -> Optional[bytes]:
    """The standard output of an exit 0, else None. The program leads a process group of its own, which is killed
    after a failed exit or a time limit. `env` is added to the board's own variables."""
    full = dict(os.environ)
    full.update(env or {})
    try:
        proc = subprocess.Popen(list(argv), stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd, env=full,
                                start_new_session=True)
    except (OSError, ValueError):
        return None
    out: Optional[bytes] = None
    try:
        out, _ = proc.communicate(stdin, timeout=seconds)
        if proc.returncode != 0:
            out = None
    except (subprocess.TimeoutExpired, OSError, ValueError):
        out = None
    if out is None:
        _kill_group(proc)
    _close(proc)
    return out


# ------------------------------------------------------------------ the session list and a session's own file

def sessions_dir() -> str:
    return os.path.expanduser("~/.claude/sessions")


SESSION_FILE_RE = re.compile(r"[0-9]+\.json\Z", re.ASCII)


def session_files(folder: str) -> List[str]:
    """The full paths of the `<digits>.json` in `folder`, sorted. Only names are looked at: nothing is opened. A folder
    that is not there, or is not a folder, has none; any other error in listing it comes out."""
    try:
        names = os.listdir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return []
    return sorted(os.path.join(folder, name) for name in names if SESSION_FILE_RE.match(name))


def _json(raw: bytes) -> Any:
    """The value in `raw`, or None when it is no JSON, not UTF-8 or nested too deep."""
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _is_count(value: Any) -> bool:
    return type(value) is int


def _entry(line: Any) -> Optional[Entry]:
    if not isinstance(line, dict):
        return None
    session, cwd, name = (line.get(key) for key in ("sessionId", "cwd", "name"))
    if not all(isinstance(item, str) and item for item in (session, cwd, name)):
        return None
    started = line.get("startedAt")
    if not _is_count(started):
        return None
    pid = line.get("pid")
    if pid is not None and (not _is_count(pid) or pid < 1):
        return None
    return Entry(pid, started, session, cwd, name, _text(line.get("status")), _text(line.get("waitingFor")),
                 _text(line.get("id")))


def sessions(tools: Tools) -> Optional[List[Entry]]:
    """One entry per line that fits. A list in which no line fits is a failed read; an empty list is an answer.
    A line whose process is gone stays: the list is the answer."""
    out = run([tools.claude, "agents", "--json"], SESSIONS_SECONDS)
    data = None if out is None else _json(out)
    if not isinstance(data, list):
        return None
    found = [item for item in (_entry(line) for line in data) if item is not None]
    if data and not found:
        return None
    return found


def _read(path: str) -> Optional[bytes]:
    """At most FILE_LIMIT bytes of a regular file. A pipe, a folder, a file nobody may read or a longer one is None;
    O_NONBLOCK keeps the open of a named pipe from waiting for a writer."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        got = b""
        while len(got) <= FILE_LIMIT:
            chunk = os.read(fd, FILE_LIMIT + 1 - len(got))
            if not chunk:
                break
            got += chunk
        return None if len(got) > FILE_LIMIT else got
    except OSError:
        return None
    finally:
        os.close(fd)


def session_file(folder: str, entry: Entry, now: int) -> FileFacts:
    """Reads `<folder>/<pid>.json` and nothing else. `since` is the second of `statusUpdatedAt`, when that lies
    between the session's start and `now`; the start is compared in milliseconds."""
    nothing = FileFacts(None, False)
    if entry.pid is None:
        return nothing
    raw = _read(os.path.join(folder, "{}.json".format(entry.pid)))
    data = None if raw is None else _json(raw)
    if not isinstance(data, dict) or data.get("sessionId") != entry.session:
        return nothing
    stamp = data.get("statusUpdatedAt")
    since = None
    if _is_count(stamp) and stamp >= entry.started and stamp // 1000 <= now:
        since = stamp // 1000
    return FileFacts(since, data.get(WORD_FIELD) == SHELL_WORD)


# ------------------------------------------------------------------ feature cards

def read_card(path: str) -> Optional[Card]:
    raw = _read(path)
    if raw is None:
        return None
    return stage.parse_card(raw.decode("utf-8", "replace"), STRICT_RE)


def _is_card_file(name: str) -> bool:
    return len(name) > len(".md") and name.endswith(".md") and not name.endswith(".spec.md")


def _card_names(tree: str) -> List[str]:
    try:
        names = os.listdir(os.path.join(tree, FEATURES))
    except OSError:
        return []
    return sorted(name[:-len(".md")] for name in names if _is_card_file(name))


def _cards_of(tree: str) -> Dict[str, Card]:
    cards = {}
    for name in _card_names(tree):
        card = read_card(os.path.join(tree, FEATURES, name + ".md"))
        if card is not None:
            cards[name] = card
    return cards


# ------------------------------------------------------------------ git

def _git(tools: Tools, cwd: str, *args: str) -> Optional[bytes]:
    return run([tools.git] + list(args), GIT_SECONDS, cwd=cwd, env={"GIT_OPTIONAL_LOCKS": "0"})


def _changed(tools: Tools, top: str) -> Optional[List[str]]:
    """Names of the cards this folder changed against origin/main, committed or not, or None if git cannot say."""
    where = ":/" + FEATURES
    committed = _git(tools, top, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=d", "--merge-base",
                     "origin/main", "--", where)
    untracked = _git(tools, top, "ls-files", "--others", "--exclude-standard", "--full-name", "-z", "--", where)
    if committed is None or untracked is None:
        return None
    names = []
    for raw in (committed + b"\0" + untracked).split(b"\0"):
        head, _, rest = os.fsdecode(raw).partition(FEATURES + "/")
        if head == "" and "/" not in rest and _is_card_file(rest):
            names.append(rest[:-len(".md")])
    return names


def _same_folder(one: str, two: str) -> bool:
    return os.path.realpath(one).casefold() == os.path.realpath(two).casefold()


def folder(tools: Tools, cwd: str, main: str) -> Folder:
    """The top folder and branch of `cwd`, and the card it names. The first git call decides whether git answered;
    a failed call for changed cards leaves the card unnamed by a change, but the folder has still answered."""
    out = _git(tools, cwd, "rev-parse", "--show-toplevel", "--symbolic-full-name", "HEAD")
    lines = out.split(b"\n") if out is not None else []
    if len(lines) < 2 or not lines[0]:
        return NOT_ANSWERED
    top, ref = os.fsdecode(lines[0]), os.fsdecode(lines[1])
    branch = (ref[len(HEADS):] or None) if ref.startswith(HEADS) else None
    cards = _cards_of(top)
    is_main = _same_folder(top, main)
    named = folder_names(branch, cards, [], is_main)
    if named.by == BY_BRANCH or is_main:
        return Folder(True, top, branch, named)
    changed = _changed(tools, top)
    if changed is not None:
        named = folder_names(branch, cards, changed, is_main)
    return Folder(True, top, branch, named)


def trees(tools: Tools, main: str) -> Optional[List[str]]:
    """The worktrees of the repo of `main`, in git's order (the main checkout first), without the folders that are gone."""
    out = _git(tools, main, "worktree", "list", "--porcelain", "-z")
    if out is None:
        return None
    prefix = b"worktree "
    found = [os.fsdecode(field[len(prefix):]) for field in out.split(b"\0") if field.startswith(prefix)]
    return [path for path in found if os.path.isdir(path)]


def copies(trees_: Sequence[str], name: str) -> List[Copy]:
    """A copy for each worktree that has the card `name`; the card is None where it cannot be read."""
    if "/" in name or not _is_card_file(name + ".md"):
        return []
    found = []
    for tree in trees_:
        path = os.path.join(tree, FEATURES, name + ".md")
        if os.path.exists(path):
            found.append(Copy(tree, read_card(path)))
    return found


def _finished(name: str, trees_: Sequence[str]) -> bool:
    best = best_copy(copies(trees_, name))
    if best is None or best.card is None:
        return False
    return best.card.left == 0 and best.card.phase == stage.PHASE_REVIEW


def card_names(trees_: Sequence[str]) -> Set[str]:
    """Every card name in these worktrees, by file names alone: no file is opened."""
    return {name for tree in trees_ for name in _card_names(tree)}


def offered(trees_: Sequence[str]) -> List[str]:
    """The card names for the picker: those without a finished copy first, each part by name."""
    names = sorted(card_names(trees_))
    finished = {name for name in names if _finished(name, trees_)}
    return [name for name in names if name not in finished] + [name for name in names if name in finished]
