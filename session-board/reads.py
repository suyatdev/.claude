"""Every read the engine makes, in one place: what can be read, and what counts as the answer when a read raises.

`Reads` is a bundle of functions so that a suite can put its own in. `reads_for` builds the real one over `collect` and
`github`. `safe` wraps a bundle so that no read raises: a read that raises is reported to `on_error` and answers as a
read that failed (the "not answered" value of its kind), and the engine calls a read without a `try`.

Two reads keep their last good answer, because a failure must not make the board forget where things are: the worktrees
(`trees`), and the sessions folder with its files (`session_files`). Their wrappers hold it.
"""

from typing import Any, Callable, List, NamedTuple, Optional, Sequence, Set, Tuple

import collect
import github
from collect import Tools
from links import Entry, FileFacts, Folder
from model import NO_FILE
from stage import Card, Pulls
from store import Config

NOT_CHECKED = (False, "not checked")  # the answer for the judge hook when its read raises
NO_FOLDER: Tuple[str, List[str]] = ("", [])  # a sessions folder that was never found; the real one is never ""


class Reads(NamedTuple):
    sessions: Callable[[], Optional[List[Entry]]]
    session_files: Callable[[], Tuple[str, List[str]]]  # the sessions folder and the paths of its `<digits>.json`
    file: Callable[[Entry, int], FileFacts]
    folder: Callable[[str], Folder]
    trees: Callable[[], Optional[List[str]]]
    card: Callable[[str], Optional[Card]]
    pulls: Callable[[], Optional[Pulls]]
    judge_hook: Callable[[int], Tuple[bool, str]]
    offered: Callable[[Sequence[str]], List[str]]
    names: Callable[[Sequence[str]], Set[str]]  # every card name in these worktrees, by file names alone


def _session_files() -> Tuple[str, List[str]]:
    folder = collect.sessions_dir()
    return folder, collect.session_files(folder)


def reads_for(config: Config, tools: Tools) -> Reads:
    main = config.folders[0]
    return Reads(
        sessions=lambda: collect.sessions(tools),
        session_files=_session_files,
        file=lambda entry, now: collect.session_file(collect.sessions_dir(), entry, now),
        folder=lambda cwd: collect.folder(tools, cwd, main),
        trees=lambda: collect.trees(tools, main),
        card=collect.read_card,
        pulls=lambda: github.read(tools, config.repo),
        judge_hook=lambda now: collect.judge_hook(now, collect.live_tree()),
        offered=collect.offered,
        names=collect.card_names,
    )


def _guarded(read: Callable[..., Any], answer: Any, on_error: Callable[[Exception], None]) -> Callable[..., Any]:
    def call(*args: Any) -> Any:
        try:
            return read(*args)
        except Exception as exc:
            on_error(exc)
            return answer
    return call


class _Remembering:
    """A read that answers None when it fails: its last good answer stands in, or `nothing` if there never was one."""

    def __init__(self, read: Callable[[], Any], nothing: Any, on_error: Callable[[Exception], None]) -> None:
        self._read = read
        self._last = nothing
        self._on_error = on_error

    def __call__(self) -> Any:
        try:
            got = self._read()
        except Exception as exc:
            self._on_error(exc)
            return self._last
        if got is None:
            return self._last
        self._last = got
        return got


def safe(reads: Reads, on_error: Callable[[Exception], None]) -> Reads:
    return Reads(
        sessions=_guarded(reads.sessions, None, on_error),
        session_files=_Remembering(reads.session_files, NO_FOLDER, on_error),
        file=_guarded(reads.file, NO_FILE, on_error),
        folder=_guarded(reads.folder, collect.NOT_ANSWERED, on_error),
        trees=_Remembering(reads.trees, None, on_error),
        card=_guarded(reads.card, None, on_error),
        pulls=_guarded(reads.pulls, None, on_error),
        judge_hook=_guarded(reads.judge_hook, NOT_CHECKED, on_error),
        offered=_guarded(reads.offered, [], on_error),
        names=_guarded(reads.names, set(), on_error),
    )
