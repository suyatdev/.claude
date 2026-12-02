"""The Ledger's list rows (docs/features/treko-ledger.spec.md section 8.3): stored runs in, table rows out.

Pure functions over the runs and the hidden ids; `ledger_state` re-exports `run_rows`, which is the one name
callers use. Nothing here reads the ledger's file or takes its lock.
"""

import re

from cards import NO_VALUE, UNPARSEABLE_META

# What a row shows for a figure whose key the run lacks (D41). Spelled as the analyzer's "no
# worktree" dash on purpose, but it is this module's own rule, so it is not that constant.
ABSENT_FIGURE = "—"
FOLDER_MISSING = "folder missing"  # the note the analyzer gives a branch whose worktree is gone
TASKS_META = re.compile(r"(\d+)/(\d+)")


def _stored(run, key):
    value = run.get(key)
    return ABSENT_FIGURE if value is None else value


def _has_worktree(branch):
    shown = branch.get("wt", "") not in ("", NO_VALUE)
    return shown and branch.get("note") != FOLDER_MISSING


def _branch_figures(branches):
    """repos, branches, worktrees."""
    if branches is None:
        return (ABSENT_FIGURE,) * 3
    repos = {branch.get("repo") for branch in branches}
    return len(repos), len(branches), sum(1 for branch in branches if _has_worktree(branch))


def _feature_figures(features):
    """features, tasksDone, tasksTotal, unreadableCards."""
    if features is None:
        return (ABSENT_FIGURE,) * 4
    done = total = unreadable = 0
    for feature in features:
        meta = feature.get("meta")
        if meta == UNPARSEABLE_META:
            unreadable += 1
            continue
        counts = TASKS_META.fullmatch(meta) if isinstance(meta, str) else None
        if counts:
            done += int(counts.group(1))
            total += int(counts.group(2))
    return len(features), done, total, unreadable


def _row(run, can_delete):
    repos, branches, worktrees = _branch_figures(run.get("branches"))
    features, done, total, unreadable = _feature_figures(run.get("features"))
    return {
        "id": run["id"], "name": _stored(run, "name"), "dir": _stored(run, "dir"),
        "analyzedAt": _stored(run, "analyzedAt"),
        "repos": repos, "branches": branches, "worktrees": worktrees,
        "features": features, "tasksDone": done, "tasksTotal": total,
        "unreadableCards": unreadable, "canDelete": can_delete,
    }


def _analyzed_at(run):
    stamp = run.get("analyzedAt")
    return stamp if isinstance(stamp, str) else ""  # "" sorts below every timestamp


def run_rows(runs, hidden):
    """The Ledger's list, newest first; recomputed from the runs on every call (D28)."""
    hidden_ids = set(hidden)
    visible = [run for run in runs if run.get("id") not in hidden_ids]
    # `reverse=True` keeps equal keys in their original order, which is the tie rule (section 8.3).
    newest_first = sorted(visible, key=_analyzed_at, reverse=True)
    can_delete = len(visible) > 1
    return [_row(run, can_delete) for run in newest_first]
