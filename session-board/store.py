"""The board's private files, under ~/.local/state/session-board (spec Contract 5, "Observability").

config.json is read and checked; state.json is read, checked, set aside when it is not usable, and saved atomically; the
judges folder is read and cleaned; board.log is appended to, one line per event, with numbers and fixed words only.
Every folder is 0700 and every file 0600 under any umask. Standard library only; Python 3.9.
"""

import contextlib
import json
import os
import re
import secrets
import stat
import threading
import time
from typing import AbstractSet, Any, Callable, Container, Dict, List, NamedTuple, Optional, Tuple

DIR_MODE = 0o700
FILE_MODE = 0o600
GROUP_OTHER_BITS = 0o077
STATE_FILE = "state.json"
BAD_SUFFIX = ".bad"
CONFIG_FILE = "config.json"
LOG_FILE = "board.log"
OLDER_SUFFIX = ".1"
JUDGES_DIR = "judges"
STATE_VERSION = 1
ID_LENGTH = 6
ID_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
LOG_LIMIT = 1000000  # bytes; board.log is renamed to board.log.1 when a line would take it past this
RANK_ENDS = ("ok", "failed", "unused")
JUDGE_RECORD = re.compile(r"(?:compliance|observability)-judge\.([A-Za-z0-9_-]{1,64})\.[A-Za-z0-9_-]{1,64}\Z")
LOG_WORD = re.compile(r"[A-Za-z0-9_.]{1,64}\Z")
BAD_WORD = "bad"
HEALTH_EVENT = "health"
_UNSET = object()


class Config(NamedTuple):
    host: str
    login: str
    repo: str
    folders: Tuple[str, ...]
    ranking: bool


class Stop(Exception):
    """config.json stops the board. Only fixed words are kept: never a value from the file."""

    def __init__(self, why: str, field: str) -> None:
        Exception.__init__(self, why, field)
        self.why = why
        self.field = field

    def __str__(self) -> str:
        return "{} {}".format(self.why, self.field)


# ------------------------------------------------------------------ private files

def state_dir() -> str:
    return os.path.join(os.path.expanduser("~"), ".local", "state", "session-board")


def _make_dir(path: str) -> None:
    """Make one folder 0700; a folder that another thread made at the same moment is no error."""
    try:
        os.mkdir(path, DIR_MODE)
    except FileExistsError:
        if not os.path.isdir(path):
            raise
        return
    os.chmod(path, DIR_MODE)


def _make_parents(path: str) -> None:
    if os.path.isdir(path):
        return
    _make_parents(os.path.dirname(path))
    _make_dir(path)


def _ensure_dir(folder: str) -> None:
    """Every folder that is missing is made 0700; one that is there only loses its group and other bits."""
    path = os.path.abspath(folder)
    if not os.path.isdir(path):
        _make_parents(path)
        return
    bits = stat.S_IMODE(os.stat(path).st_mode)
    if bits & GROUP_OTHER_BITS:
        os.chmod(path, bits & ~GROUP_OTHER_BITS)


def _write_all(fd: int, data: bytes) -> None:
    """os.write may take only a part of the bytes without an error; write on until all are out."""
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError("no bytes could be written")
        view = view[written:]


def _write_private(folder: str, name: str, data: bytes) -> None:
    """A random temporary name in the same folder, 0600, synced, then renamed over `name`; nothing is left behind on failure.
    os.fsync hands the bytes to the drive; the drive's own cache is out of reach."""
    _ensure_dir(folder)
    temporary = os.path.join(folder, ".{}.{}.tmp".format(name, secrets.token_hex(8)))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    try:
        os.fchmod(fd, FILE_MODE)
        _write_all(fd, data)
        os.fsync(fd)
        closing, fd = fd, -1  # a failing close must not be followed by a second close of the same number
        os.close(closing)
        os.replace(temporary, os.path.join(folder, name))
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


# ------------------------------------------------------------------ config

def _is_text(value: Any) -> bool:
    return type(value) is str and value != ""


def _read_config(folder: str) -> Any:
    try:
        with open(os.path.join(folder, CONFIG_FILE), "rb") as handle:
            return json.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise Stop("config_unreadable", CONFIG_FILE) from None


def _config_folders(value: Any) -> Tuple[str, ...]:
    if type(value) is not list or not value or not all(_is_text(item) for item in value):
        raise Stop("config_type", "folders")
    expanded = [os.path.expanduser(item) for item in value]
    if not all(os.path.isabs(item) for item in expanded):
        raise Stop("config_type", "folders")
    return tuple(os.path.normpath(item) for item in expanded)


def load_config(folder: str) -> Config:
    obj = _read_config(folder)
    if type(obj) is not dict:
        raise Stop("config_type", CONFIG_FILE)
    if type(obj.get("v")) is not int or obj["v"] != STATE_VERSION:
        raise Stop("config_version", "v")
    for field in ("host", "login", "repo"):
        if not _is_text(obj.get(field)):
            raise Stop("config_type", field)
    folders = _config_folders(obj.get("folders"))
    if type(obj.get("ranking")) is not bool:
        raise Stop("config_type", "ranking")
    return Config(obj["host"], obj["login"], obj["repo"], folders, obj["ranking"])


# ------------------------------------------------------------------ state

def fresh(reset_at: Optional[int] = None) -> Dict[str, Any]:
    return {"v": STATE_VERSION, "reset_at": reset_at, "focus": "", "cards": {},
            "ranking": {"order": [], "given": {}, "open": [], "last": None, "at": None, "day": None, "calls": 0,
                        "tokens": 0}}


def _is_int(value: Any) -> bool:
    return type(value) is int


def _int_or_null(value: Any) -> bool:
    return value is None or _is_int(value)


def _is_str(value: Any) -> bool:
    return type(value) is str


def _str_or_null(value: Any) -> bool:
    return value is None or _is_str(value)


def _str_list(value: Any) -> bool:
    return type(value) is list and all(_is_str(item) for item in value)


def _str_map(value: Any) -> bool:
    return type(value) is dict and all(_is_str(key) and _is_str(item) for key, item in value.items())


def _link(value: Any) -> bool:
    if value is None:
        return True
    if type(value) is not dict or "card" not in value or "over" not in value:
        return False
    return (_is_str(value["card"]) or value["card"] is False) and _str_or_null(value["over"])


def _pin(value: Any) -> bool:
    return value is None or (_is_int(value) and value >= 1)


def _rank_end(value: Any) -> bool:
    return value is None or (_is_str(value) and value in RANK_ENDS)


CARD_RULES: Dict[str, Callable[[Any], bool]] = {
    "name": _is_str, "job": _str_or_null, "pid": _int_or_null, "started": _is_int, "sessions": _str_list,
    "folder_said": _str_or_null, "link": _link, "named": _str_or_null, "pin": _pin, "gone": _int_or_null}
RANKING_RULES: Dict[str, Callable[[Any], bool]] = {
    "last": _rank_end, "at": _int_or_null, "day": _str_or_null, "given": _str_map, "order": _str_list,
    "open": _str_list, "calls": _is_int, "tokens": _is_int}


def _follows(obj: Any, rules: Dict[str, Callable[[Any], bool]]) -> bool:
    return type(obj) is dict and all(key in obj and rule(obj[key]) for key, rule in rules.items())


def _state_ok(obj: Any) -> bool:
    if type(obj) is not dict or not _is_int(obj.get("v")) or obj["v"] != STATE_VERSION:
        return False
    if "reset_at" not in obj or not _int_or_null(obj["reset_at"]) or not _is_str(obj.get("focus")):
        return False
    cards = obj.get("cards")
    if type(cards) is not dict or not all(_follows(card, CARD_RULES) for card in cards.values()):
        return False
    return _follows(obj.get("ranking"), RANKING_RULES)


def save_state(folder: str, state: Dict[str, Any]) -> None:
    data = json.dumps(state).encode("utf-8")  # made before any file is opened
    _write_private(folder, STATE_FILE, data)


def _set_aside(folder: str, now: int) -> Dict[str, Any]:
    """state.json becomes state.json.bad (0600, an older one replaced), then a fresh state with the notice is saved.
    Never raises; a failed save puts the damaged file back, so the next start sets it aside again."""
    path = os.path.join(folder, STATE_FILE)
    state = fresh(now)
    try:
        os.replace(path, path + BAD_SUFFIX)
    except OSError:
        return state
    with contextlib.suppress(OSError):  # a link is left as it is, chmod would follow it; a failed chmod must not stop the save
        if not os.path.islink(path + BAD_SUFFIX):
            os.chmod(path + BAD_SUFFIX, FILE_MODE)
    try:
        save_state(folder, state)
    except OSError:
        with contextlib.suppress(OSError):
            os.replace(path + BAD_SUFFIX, path)
    return state


def _parse_state(raw: bytes) -> Optional[Dict[str, Any]]:
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return obj if _state_ok(obj) else None


def load_state(folder: str, now: int) -> Dict[str, Any]:
    """Never raises. Only a missing file is a fresh state without a notice; anything else unusable is set aside."""
    try:
        with open(os.path.join(folder, STATE_FILE), "rb") as handle:
            raw = handle.read()
    except FileNotFoundError:
        return fresh(None)
    except OSError:
        return _set_aside(folder, now)
    state = _parse_state(raw)
    return state if state is not None else _set_aside(folder, now)


# ------------------------------------------------------------------ ids and judges

def _draw_id() -> str:
    return "".join(secrets.choice(ID_ALPHABET) for _ in range(ID_LENGTH))


def new_id(taken: Container[str]) -> str:
    while True:
        one = _draw_id()
        if one not in taken:
            return one


def _records(folder: str) -> List[Tuple[str, str]]:
    """(session ID, file name) of every judge record of the right form; a missing folder has none."""
    try:
        names = os.listdir(os.path.join(folder, JUDGES_DIR))
    except OSError:
        return []
    found = [(JUDGE_RECORD.match(name), name) for name in names]
    return [(match.group(1), name) for match, name in found if match]


def judge_times(folder: str) -> Dict[str, int]:
    """Session ID -> the start of its newest record, which is the file's own time in whole seconds."""
    times: Dict[str, int] = {}
    for session, name in _records(folder):
        try:
            started = int(os.stat(os.path.join(folder, JUDGES_DIR, name)).st_mtime)
        except OSError:
            continue  # gone since the listing
        times[session] = max(times.get(session, started), started)
    return times


def forget_judges(folder: str, living: AbstractSet[str]) -> None:
    for session, name in _records(folder):
        if session in living:
            continue
        try:
            os.unlink(os.path.join(folder, JUDGES_DIR, name))
        except OSError:
            pass


# ------------------------------------------------------------------ log

def _word(value: Any) -> str:
    """A number as it is, True and False as 1 and 0, a short plain text as it is; everything else is `bad`."""
    if type(value) is bool:
        return "1" if value else "0"
    if type(value) is int:
        return str(value)
    if type(value) is str and LOG_WORD.match(value):
        return value
    return BAD_WORD


def _mark(value: Any) -> Any:
    return int(value) if type(value) is bool else value


class Log:
    def __init__(self, folder: str, now: Callable[[], float] = time.time) -> None:
        self._folder = folder
        self._now = now
        self._lock = threading.Lock()
        self._marks: Dict[str, Any] = {}
        self._due = False  # set by a changed mark, cleared when a health line is written whole, so a failed write is tried again

    def _format(self, event: str, fields: Dict[str, Any]) -> bytes:
        parts = [str(int(self._now())), _word(event)]
        parts += ["{}={}".format(_word(key), _word(value)) for key, value in fields.items()]
        return (" ".join(parts) + "\n").encode("utf-8")

    def _rotate(self, path: str, size: int, incoming: int) -> bool:
        """True when the file was renamed to board.log.1 because the incoming bytes would take it past the limit."""
        if size + incoming <= LOG_LIMIT:
            return False
        os.replace(path, path + OLDER_SUFFIX)
        return True

    def _emit(self, data: bytes, is_health: bool) -> bool:
        """One write to the end of board.log. False when the line was dropped or only partly written; the file is never rewritten.
        A line that meets an empty or missing board.log, or one that was just renamed, gets the known marks in front."""
        try:
            _ensure_dir(self._folder)
            path = os.path.join(self._folder, LOG_FILE)
            try:
                size = os.stat(path).st_size
            except FileNotFoundError:
                size = 0
            front = (self._rotate(path, size, len(data)) or size == 0) and self._marks and not is_health
            if front:
                data = self._format(HEALTH_EVENT, self._marks) + data
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, FILE_MODE)
            try:
                os.fchmod(fd, FILE_MODE)
                if os.write(fd, data) != len(data):
                    return False
                self._due = self._due and not front  # a health line written in front of a line is a health line written
                return True
            finally:
                os.close(fd)
        except OSError:
            return False

    def line(self, event: str, **fields: Any) -> None:
        with self._lock:
            self._emit(self._format(event, fields), False)

    def health(self, **marks: Any) -> None:
        with self._lock:
            if any(_mark(self._marks.get(key, _UNSET)) != _mark(value) for key, value in marks.items()):
                self._due = True
            self._marks = dict(self._marks, **marks)
            if self._due and self._marks and self._emit(self._format(HEALTH_EVENT, self._marks), True):
                self._due = False
