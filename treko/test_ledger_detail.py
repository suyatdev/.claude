"""Task 25, the D11 half (docs/features/treko-ledger.spec.md, section 5.1 `detail` and criterion D11; decision D59): when a
job fails or is cut short, the reason is saved in `ledger.json` as the item's `detail`, survives a restart, and nothing
else of the job is saved with it: no stderr text of a program, no request value outside the two places meant to hold it.

These guard code that exists (D53, D57, D58), so they pass on arrival; each name says what a leak would break. B1, the
other half of task 25, is in test_ledger_lifetime.py.

Every program that prints stderr logs what it printed into the control folder, and each test asserts that first, so a
"not in ledger.json" check cannot pass because nothing was ever printed. The printed lines are not the fake's default last
line `failed`, which is also a state word in `ledger.json`. Request values (the branch and worktree below, and the
directory the world makes) cannot occur in ids, timestamps, error codes or stage words.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_jobs  # noqa: E402
import ledger_state  # noqa: E402
from test_ledger_failures import FailingLaunch, SECRET, failed_detail, runner_with, seed_waiting, write_program  # noqa: E402
from test_ledger_runner import FAKE_ANALYZER, FAKE_WAIT_SECS, OLDER, STAGES, fill, world  # noqa: E402,F401  (`world` is a fixture)

ITEM, OTHER, RUNNING = "1111000000000025", "2222000000000025", "3333000000000025"
STDERR_LINES = ["d11-stderr-line-one", "d11-stderr-line-two"]
NARROWING = {"branch": "zz-d11-branch", "worktree": "zz-d11-worktree"}
LOG = "printed-%s"  # the control-folder file a program writes its stderr lines to

SCAN_PRINTS_THEN_EXITS_ONE = '''
import os, sys
sys.stdin.read()
lines = __LINES__
sys.stderr.write("\\n".join(lines) + "\\n")
sys.stderr.flush()
open(os.path.join(__CTRL__, "printed-scan"), "w").write("\\n".join(lines))
sys.exit(1)
'''
LOGGING_ANALYZER = FAKE_ANALYZER.replace(
    '    sys.exit(config["exit"])\n',
    '    open(os.path.join(CTRL, "printed-" + label), "w").write("\\n".join(config.get("noise", []) + [config["last"]]))\n'
    '    sys.exit(config["exit"])\n', 1)
assert LOGGING_ANALYZER != FAKE_ANALYZER, "test_ledger_runner.FAKE_ANALYZER changed shape: the log line has nowhere to go"


# ------------------------------------------------------------------------------------------------ helpers

def detail(stage, repo, exit=None, timed_out=False, errno=None):
    return {"stage": stage, "repo": repo, "exit": exit, "timedOut": timed_out, "errno": errno}


def all_strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from all_strings(key)
            yield from all_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from all_strings(value)


def assert_reason_on_disk(store_dir, expected, printed, requests, found):
    """What ledger.json holds, read from the file: each item in `expected` has exactly that `detail`; none of `printed`
    (a program's stderr lines, an exception message) is in the raw text; no request value is in any string outside
    `queue[].request` and `requests`; and every `detail.repo` is None or a label in `found`, the one place a string may
    coincide with a request value (the narrowed case)."""
    text = (Path(store_dir) / "ledger.json").read_text()
    for line in printed:
        assert line not in text, "ledger.json holds program output: %r" % line
    state = json.loads(text)
    items = {item["item"]: item for item in state["queue"]}
    for item_id, want in expected.items():
        assert items[item_id]["detail"] == want, "detail of %s is %r, expected %r" % (item_id, items[item_id]["detail"], want)
    outside = {key: value for key, value in state.items() if key != "requests"}
    outside["queue"] = []
    for item in state["queue"]:
        item = {key: value for key, value in item.items() if key != "request"}
        if item["detail"] is not None:
            repo = item["detail"]["repo"]
            assert repo is None or repo in found, "detail.repo %r is not a repo the scan found" % repo
            item["detail"] = dict(item["detail"], repo=None)
        outside["queue"].append(item)
    values = {value for request in requests for value in request.values() if value}
    for string in all_strings(outside):
        for value in values:
            assert value not in string, "request value %r outside queue[].request and requests: %r" % (value, string)


def printed_by(lab, name):
    return (lab.ctrl.folder / (LOG % name)).read_text().splitlines()


def found_labels(lab):
    """The families the fake scan printed."""
    return {family["label"] for family in lab.ctrl.read_json("families.json")} if lab.ctrl.exists("families.json") else set()


@pytest.fixture
def lab(world):
    """The runner tests' `world`, with an analyzer that logs the stderr lines it printed."""
    text = fill(LOGGING_ANALYZER, CTRL=repr(str(world.ctrl.folder)), WAIT=str(FAKE_WAIT_SECS), STAGES=repr(list(STAGES)))
    world.analyzer_program.write_text(text)
    return world


def fails_every_family(lab, exit=5, fail_after=0):
    if not lab.ctrl.exists("families.json"):
        lab.families("alpha")
    (lab.ctrl.folder / (LOG % "alpha")).unlink(missing_ok=True)  # an earlier job's log must not vouch for this one
    lab.ctrl.analyzer("alpha", fail_after=fail_after, exit=exit, noise=STDERR_LINES[:1], last=STDERR_LINES[1])


def run_cut_short(lab, item_id):
    """One job whose analyzer prints its stderr lines and exits 7 after the report handler has closed the registry."""
    runner = lab.runner(report=lambda stage: lab.registry.close())
    assert runner.run_next() == item_id
    assert printed_by(lab, "alpha") == STDERR_LINES


def assert_cut_short(lab, item_id, expected):
    memory, disk = lab.item(item_id)
    assert memory["state"] == disk["state"] == "interrupted" and memory["error"] is None and disk["error"] is None
    assert memory["detail"] == disk["detail"] == expected


# ------------------------------------------------------------------------------------ 1. a failed item


def row_analysis_failed(lab):
    fails_every_family(lab)
    return lab.runner(), "analysis_failed", detail("worktrees", "alpha", exit=5), LOG % "alpha", []


def row_scan_failed(lab):
    program = write_program(lab, "scan_prints.py", SCAN_PRINTS_THEN_EXITS_ONE.replace(
        "__LINES__", repr(STDERR_LINES)).replace("__CTRL__", repr(str(lab.ctrl.folder))))
    return runner_with(lab, program), "scan_failed", detail("scan", None, exit=1), LOG % "scan", []


def row_launch_failed(lab):
    lab.families("alpha", "beta")
    lab.registry = FailingLaunch(lab.registry, fail_on=2)  # launch 1 is the scan, launch 2 alpha's analyzer
    return lab.runner(), "launch_failed", detail("worktrees", "alpha", errno="ENOENT"), None, [SECRET]


@pytest.mark.parametrize("row", [row_analysis_failed, row_scan_failed, row_launch_failed],
                         ids=["analysis_failed", "scan_failed", "launch_failed"])
def test_d11_a_failed_item_keeps_exactly_its_detail_and_no_stderr_or_request_text(lab, row):
    """D11, the failed half. Catches a detail that is missing or has another stage, repo, exit or errno, a program's
    stderr or an exception message in the file, and a request value outside `request` and `requests`."""
    seeded = seed_waiting(lab, ITEM, **NARROWING)
    runner, code, expected, log, extra = row(lab)
    assert runner.run_next() == ITEM
    if log:
        assert (lab.ctrl.folder / log).read_text().splitlines() == STDERR_LINES, "the program did not print them"
    assert failed_detail(lab, ITEM, code) == expected
    assert_reason_on_disk(lab.store_dir, {ITEM: expected}, STDERR_LINES + extra, [seeded["request"]], found_labels(lab))


# --------------------------------------------------------------------------- 2. an interrupted item


def test_d11_an_interrupted_item_keeps_exactly_its_detail_and_no_stderr_or_request_text(lab):
    """D11, the interrupted half: the analyzer ends with exit 7 and its stderr lines after the registry closed, so the exit
    is not in the detail (a kill's or a late exit's status says nothing). Catches a detail with that exit, a stage other
    than the one running when it stopped (`branches`: it had reported one stage), and any stderr or request text."""
    fails_every_family(lab, exit=7, fail_after=1)
    seeded = seed_waiting(lab, ITEM, **NARROWING)
    run_cut_short(lab, ITEM)
    expected = detail("branches", "alpha")
    assert_cut_short(lab, ITEM, expected)
    assert_reason_on_disk(lab.store_dir, {ITEM: expected}, STDERR_LINES, [seeded["request"]], found_labels(lab))


# ---------------------------------------------------------------------------------- 3. the narrowed case


def test_d11_narrowed_by_repo_detail_repo_equals_the_request_repo_only_as_the_found_label(lab):
    """D11 reads "`detail.repo` ... may equal `request.repo` when the job was narrowed by Repo": a request narrowed to
    `alpha`, whose scan found `alpha`, ends with `detail.repo` "alpha". It is the one place a request value may appear
    outside `request`, and the check lets it through only because the scan found that label. Catches a detail.repo left
    null in this case, and (with the other rows, whose request has no repo) a repo copied from the request."""
    fails_every_family(lab)
    seeded = seed_waiting(lab, ITEM, repo="alpha", **NARROWING)
    assert lab.runner().run_next() == ITEM
    assert printed_by(lab, "alpha") == STDERR_LINES
    found = found_labels(lab)
    assert found == {"alpha"} and seeded["request"]["repo"] in found
    expected = detail("worktrees", "alpha", exit=5)
    assert failed_detail(lab, ITEM, "analysis_failed")["repo"] == seeded["request"]["repo"]
    assert_reason_on_disk(lab.store_dir, {ITEM: expected}, STDERR_LINES, [seeded["request"]], found)


# --------------------------------------------------------------------------------------- 4. a restart


def test_d11_the_detail_survives_a_restart_and_the_next_save(lab):
    """D11, "the detail survives a restart" (section 5.2: only a `running` item is rewritten, so a failed or an interrupted
    one is left as saved). Runs the server's startup (`main()`): load, Ledger, `recover_interrupted`, which must return
    nothing, then forces a fresh save with an enqueue. Catches a recovery that wipes these details, and a load or a save that
    drops, rewrites or adds to them. Both are compared with the expected dictionaries, not with each other."""
    fails_every_family(lab)
    first = seed_waiting(lab, ITEM, **NARROWING)
    assert lab.runner().run_next() == ITEM
    fails_every_family(lab, exit=7, fail_after=1)
    second = seed_waiting(lab, OTHER, branch="zz-d11-branch-2", worktree=NARROWING["worktree"])
    run_cut_short(lab, OTHER)
    expected = {ITEM: detail("worktrees", "alpha", exit=5), OTHER: detail("branches", "alpha")}
    requests, found = [first["request"], second["request"]], found_labels(lab)

    def check(ledger):
        queue = {item["item"]: item for item in ledger.snapshot()["queue"]}
        assert {item_id: queue[item_id]["detail"] for item_id in expected} == expected
        assert (queue[ITEM]["state"], queue[OTHER]["state"]) == ("failed", "interrupted")
        assert_reason_on_disk(lab.store_dir, expected, STDERR_LINES, requests, found)

    check(lab.ledger)
    reloaded = ledger_state.Ledger(state=ledger_state.load_ledger(lab.store_dir), store_dir=lab.store_dir)
    assert ledger_jobs.recover_interrupted(reloaded) == [], "neither item was running"
    check(reloaded)
    third = {"directory": lab.directory, "repo": "", "branch": "zz-d11-branch-3", "worktree": ""}
    assert ledger_state.enqueue(reloaded, third)[2] is None, "the save that follows the restart"
    requests.append(third)
    check(reloaded)

    # Beside a `running` item (one a hard kill cut off) recovery must still leave these two alone; section 5.2 gives that
    # one no stage and no repo. Without it, a recovery that rewrites every item but guards on "something is running" passes.
    lab.ledger = reloaded
    cut_off = seed_waiting(lab, RUNNING, branch="zz-d11-branch-4", worktree=NARROWING["worktree"])
    reloaded.update(lambda state: dict(state, queue=[dict(i, state="running") if i["item"] == RUNNING else i for i in state["queue"]]))
    assert ledger_jobs.recover_interrupted(reloaded) == [RUNNING]
    requests.append(cut_off["request"])
    expected[RUNNING] = detail(None, None)
    check(reloaded)


# ------------------------------------------------------------------------- 5. the check can fail twice


GOOD = detail("worktrees", "alpha", exit=5)
REQUEST = {"directory": "/zz-d11-dir", "repo": "", "branch": "zz-d11-branch", "worktree": "zz-d11-worktree"}


def write_one(store_dir, error="analysis_failed", reason=GOOD):
    """A real ledger.json, written by the module's own writer, holding one failed item."""
    state = ledger_state.load_ledger(store_dir)
    run = ledger_state.run_id(**REQUEST)
    state["queue"].append({"item": ITEM, "state": "failed", "queuedAt": OLDER, "request": REQUEST, "run": run,
                           "error": error, "detail": reason})
    state["requests"][run] = REQUEST
    ledger_state.write_ledger(store_dir, state)


def check_one(store_dir, want=GOOD):
    assert_reason_on_disk(store_dir, {ITEM: want}, STDERR_LINES, [REQUEST], {"alpha"})


def test_d11_falsifier_the_check_rejects_a_ledger_that_keeps_everything(tmp_path):
    """A stub of the leak: the check must reject a ledger with a stderr line in `error`, a request value outside the two
    places, and a `detail.repo` that is a request value or a repo the scan did not find, each by its own clause. The same
    file with nothing leaked must pass, so the check is not simply always failing."""
    write_one(tmp_path / "good")
    check_one(tmp_path / "good")
    leaks = [("program output", dict(error=STDERR_LINES[1]), GOOD),
             ("request value", dict(error=REQUEST["branch"]), GOOD),
             ("detail.repo", dict(reason=dict(GOOD, repo=REQUEST["directory"])), dict(GOOD, repo=REQUEST["directory"])),
             ("detail.repo", dict(reason=dict(GOOD, repo="gamma")), dict(GOOD, repo="gamma"))]
    for number, (clause, flaw, want) in enumerate(leaks):  # `want` is the flawed detail itself, so only the leak clause can fire
        store_dir = tmp_path / ("leak%d" % number)
        write_one(store_dir, **flaw)
        with pytest.raises(AssertionError, match=clause):
            check_one(store_dir, want)


def test_d11_falsifier_the_check_rejects_a_ledger_that_keeps_nothing(tmp_path):
    """The other stub: a failed item whose detail is null must be rejected, before a reload and after the save that follows
    one; the same ledger with its detail kept passes both times, so the reload path itself does not fail the check."""
    for name, reason, kept in (("kept", GOOD, True), ("lost", None, False)):
        store_dir = tmp_path / name
        write_one(store_dir, reason=reason)
        outcomes = []
        for step in ("before", "after"):
            if step == "after":
                reloaded = ledger_state.Ledger(state=ledger_state.load_ledger(store_dir), store_dir=store_dir)
                ledger_state.enqueue(reloaded, dict(REQUEST, branch="zz-d11-branch-3"))
            try:
                check_one(store_dir)
            except AssertionError as caught:
                outcomes.append(str(caught))
        if kept:
            assert outcomes == []
        else:
            assert len(outcomes) == 2 and all("detail of" in text for text in outcomes), outcomes
