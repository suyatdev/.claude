"""Task 22 (docs/features/treko-ledger.spec.md, sections 5.2, 5.3, 5.4, 5.5, 5.6 write 4 and section 2 default 2;
decision D55): a restart marks the interrupted job and starts the waiting ones, and polling alone never keeps the
server awake. Owns D3 (the restart rows), D4, B1, B2 and the `is_status_poll` table.

API ASSUMED (decision D55, quoted from the card; the three new public names are fixed there):
  ledger_jobs.recover_interrupted(ledger) -> list of item ids
      at startup, after the lock: every `running` item becomes `interrupted` with `detail.stage` and `detail.repo`
      None, persisted through `ledger.update` (write 4); returns the ids it changed. A failing write is task 26's: the
      LedgerWriteError escapes and the in-memory state is unchanged.
  ledger_jobs.is_idle(queue, paused, last_request, last_job_end, now, idle_secs) -> bool
      `queue` is `ledger.snapshot()["queue"]`; every clock is a plain float passed in. busy = an item `running`, or an
      item `waiting` while `paused` is false. The idle period counts from the later of `last_request` and
      `last_job_end` (None: no job has ended yet, ignored). idle = not busy and now - that >= idle_secs.
  ledger_routes.is_status_poll(path) -> bool       True only for `/ledger/status`, the part before any `?`.
  server.py: startup calls recover_interrupted, starts the runner and wakes it; the idle reset moves to where the
  request line is parsed and is skipped for `/ledger/status`; the watchdog's idle test is `is_idle(...)`.

NOT built, so not tested: the put-back of a job to `waiting` and the shutdown interruption (task 23; so section 5.4's
put-back and interruption endings appear only as table rows over `is_idle`, never driven through the runner),
`Server.stop()` as the tidy path (task 24), a failing startup write exiting 2 (task 26).

The real server tests end the first server with SIGKILL or seed `ledger.json` with a `running` item, never with
`Server.stop()`'s SIGTERM, which would take the shutdown path and hide the recovery (D3, spec criteria). Fakes are
dropped into the harness's private tree copy: a scan whose behaviour its request's `branch` names, and a hanging
analyzer. The 60 s idle floor is never lowered. Waits are bounded loops; processes the tests start are killed in a
fixture, so none outlives a test. Each test names the wrong shortcut it catches.
"""

import errno
import http.client
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_state  # noqa: E402
import server_harness as harness  # noqa: E402
from test_ledger_catchall import FAMILY_WITHOUT_LABEL  # noqa: E402
from test_ledger_failures import (  # noqa: E402
    SCAN_EXITS_ONE, FailingLaunch, failed_detail, runner_with, write_program,
)
from test_ledger_runner import OLDER, jobs, world  # noqa: E402,F401  (`world` is a fixture)

IDLE_SECS = 60.0  # section 5.5 tables use the floor
NOW = 10_000.0  # every table clock is NOW minus a whole or half number of seconds, so subtraction is exact
ANCIENT = 5_000.0
WAIT_SECS = 20  # the longest a test waits for a state the server should reach
HARD_SECS = 20
SETTLE_SECS = 1.0  # how long "nothing restarts" is observed for
TOKEN = "X-Tracker-Token"
POLL_SECS = 1  # TREKO_POLL_SECS for the slow rows; the watchdog's own poll
MARGIN_SECS = 5  # jitter allowed on top of idle + poll
STATUS = "/ledger/status"
DETAIL_UNKNOWN = {"stage": None, "repo": None, "exit": None, "timedOut": False, "errno": None}
SLOW = pytest.mark.slow  # no marker is registered in this repo yet (pytest warns); `-m "not slow"` deselects these

FAKE_SCAN = '''import json, os, sys, time
CTRL = __CTRL__
request = json.load(sys.stdin)
mode = request.get("branch", "")
counter = os.path.join(CTRL, "calls-" + mode)
with open(counter, "a") as handle:
    handle.write(request["directory"] + "\\n")
with open(counter) as handle:
    calls = len(handle.read().splitlines())
submit_calls = 0 if mode == "seeded" else 1  # a seeded item never went through a submit-time scan
empty = {"outcome": "ok", "families": [], "questions": [], "missed": {}}
if calls <= submit_calls:
    print(json.dumps(empty))
elif mode == "hang":
    family = {"root": request["directory"], "label": "alpha", "cards": [], "questions": []}
    print(json.dumps(dict(empty, families=[family])))
else:
    if mode == "gated":
        deadline = time.time() + 30
        while time.time() < deadline and not os.path.exists(os.path.join(CTRL, "release")):
            time.sleep(0.05)
    print(json.dumps(dict(empty, outcome="no_repository")))
'''

HANGING_ANALYZER_WITH_PID = '''import os, time
with open(__PIDFILE__, "a") as handle:  # appended, so a second analyzer (a wrong restart) is recorded and killed too
    handle.write(str(os.getpid()) + "\\n")
time.sleep(120)
'''


# ------------------------------------------------------------------------------------------------ helpers

class Bounded:
    """`call()` on a daemon thread; `result()` fails the test when it is still running after the limit."""

    def __init__(self, call):
        self.box = {}
        self.thread = threading.Thread(target=self._run, args=(call,), daemon=True)
        self.thread.start()

    def _run(self, call):
        try:
            self.box["value"] = call()
        except BaseException as error:  # noqa: BLE001 - handed back to the test thread by result()
            self.box["error"] = error

    def result(self, secs=HARD_SECS):
        self.thread.join(secs)
        if self.thread.is_alive():
            pytest.fail("the call was still running after %d s" % secs)
        if "error" in self.box:
            raise self.box["error"]
        return self.box["value"]


def queue_of(*states):
    """A `ledger.snapshot()["queue"]`-shaped list holding one full item per state, in order."""
    return [make_item("%016x" % (number + 1), state) for number, state in enumerate(states)]


def make_item(item_id, state, queued_at=OLDER, **extra):
    directory = "/work/" + item_id
    request = {"directory": directory, "repo": "", "branch": "", "worktree": ""}
    item = {"item": item_id, "state": state, "queuedAt": queued_at, "request": request,
            "run": ledger_state.run_id(directory, "", "", ""), "error": None, "detail": None}
    item.update(extra)
    return item


def doc_of(items):
    return {"version": ledger_state.LEDGER_VERSION, "queue": list(items), "hidden": ["r0123456789abcdef"],
            "requests": {item["run"]: dict(item["request"]) for item in items}}


def ledger_over(tmp_path, items):
    """A real Ledger saving to tmp_path/store, and the file already written once, so a later failure has an old file."""
    store_dir = tmp_path / "store"
    ledger_state.write_ledger(store_dir, doc_of(items))
    return ledger_state.Ledger(state=ledger_state.load_ledger(store_dir), store_dir=store_dir), store_dir


def idle(states, *, paused=False, request_ago, job_end_ago=None, idle_secs=IDLE_SECS):
    """`is_idle` over a queue of `states`, with each clock given as seconds before NOW."""
    return jobs().is_idle(queue_of(*states), paused, NOW - request_ago,
                          None if job_end_ago is None else NOW - job_end_ago, NOW, idle_secs)


# ------------------------------------------------------------------ A. recover_interrupted (D3, write 4)

def test_d3_a_running_item_becomes_interrupted_with_no_stage_or_repo_and_its_id_is_returned(tmp_path):
    """D3. Catches an item left running, a state other than `interrupted`, a failure (`error` set, state failed), a
    detail left None or carrying a guessed stage/repo, the item's other fields changed, and a return that is not the
    list of changed ids."""
    before = make_item("1111111111111111", "running")
    ledger, _ = ledger_over(tmp_path, [before])
    assert jobs().recover_interrupted(ledger) == [before["item"]]
    (after,) = ledger.snapshot()["queue"]
    assert after == dict(before, state="interrupted", detail=DETAIL_UNKNOWN)


def test_d3_only_the_running_items_change_and_the_returned_ids_are_exactly_those(tmp_path):
    """D3. Catches a recovery that also touches waiting (so it would not start), failed (losing its code and detail) or
    already-interrupted items (losing the stage and repo a clean shutdown recorded), ids returned for items it left
    alone, a reordered queue, and `hidden` or `requests` disturbed."""
    waiting = make_item("1111111111111111", "waiting")
    running = make_item("2222222222222222", "running")
    failed = make_item("3333333333333333", "failed", error="scan_failed",
                       detail={"stage": "scan", "repo": None, "exit": 1, "timedOut": False, "errno": None})
    interrupted = make_item("4444444444444444", "interrupted",
                            detail={"stage": "cards", "repo": "alpha", "exit": None, "timedOut": False, "errno": None})
    ledger, _ = ledger_over(tmp_path, [waiting, running, failed, interrupted])
    before = ledger.snapshot()
    assert jobs().recover_interrupted(ledger) == [running["item"]]
    after = ledger.snapshot()
    assert [item["item"] for item in after["queue"]] == [item["item"] for item in before["queue"]]
    assert after["queue"][1]["state"] == "interrupted"
    assert [after["queue"][i] for i in (0, 2, 3)] == [before["queue"][i] for i in (0, 2, 3)]
    assert (after["hidden"], after["requests"]) == (before["hidden"], before["requests"])


def test_d3_two_running_items_both_become_interrupted_and_both_ids_are_returned(tmp_path):
    """D3. Catches a recovery that stops at the first running item (only one job can run today, but a seeded or
    damaged file can say two), and one that returns a single id."""
    first, second = make_item("1111111111111111", "running"), make_item("2222222222222222", "running")
    ledger, _ = ledger_over(tmp_path, [first, second])
    assert sorted(jobs().recover_interrupted(ledger)) == [first["item"], second["item"]]
    assert [item["state"] for item in ledger.snapshot()["queue"]] == ["interrupted", "interrupted"]


def test_d3_the_change_is_saved_so_a_fresh_load_of_the_store_folder_shows_interrupted(tmp_path):
    """D3, write 4. Catches a recovery that changes memory only: after a second kill the file would still say
    `running`, and the next startup would have nothing to recover from."""
    running = make_item("1111111111111111", "running")
    ledger, store_dir = ledger_over(tmp_path, [make_item("2222222222222222", "waiting"), running])
    jobs().recover_interrupted(ledger)
    on_disk = ledger_state.load_ledger(store_dir)
    assert on_disk == ledger.snapshot()
    assert [(item["item"], item["state"]) for item in on_disk["queue"]] == [
        ("2222222222222222", "waiting"), (running["item"], "interrupted")]


def test_d3_a_write_that_fails_lets_the_error_out_and_leaves_memory_and_the_file_as_they_were(tmp_path, monkeypatch):
    """Section 5.6 write 4 (the exit-2 half is task 26's). Catches an error swallowed or logged and carried on (the
    caller would think the restart rule was kept), a memory state changed before the save succeeded, and a file
    changed. The write is made to fail by `os.replace`, the way test_ledger_store.py does it."""
    ledger, store_dir = ledger_over(tmp_path, [make_item("1111111111111111", "running")])
    before, file_before = ledger.snapshot(), (store_dir / ledger_state.LEDGER_FILE).read_bytes()

    def refuse(*args, **kwargs):
        raise OSError(errno.EACCES, "refused")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(ledger_state.LedgerWriteError):
        jobs().recover_interrupted(ledger)
    assert ledger.snapshot() == before and before["queue"][0]["state"] == "running"
    assert (store_dir / ledger_state.LEDGER_FILE).read_bytes() == file_before


def test_d3_with_nothing_running_it_returns_nothing_changes_nothing_and_does_not_write(tmp_path, monkeypatch):
    """Section 5.6 write 4 exists only to record a running item. Catches a recovery that saves unconditionally, which
    would abort startup on an unwritable store when there was nothing to record. (A judgement call, see the report.)"""
    ledger, _ = ledger_over(tmp_path, [make_item("1111111111111111", "waiting"), make_item("2222222222222222", "failed")])
    before = ledger.snapshot()

    def refuse(*args, **kwargs):
        raise OSError(errno.EACCES, "refused")

    monkeypatch.setattr(os, "replace", refuse)
    assert jobs().recover_interrupted(ledger) == []
    assert ledger.snapshot() == before


# ----------------------------------------------------------------------- B. is_idle, section 5.5 (B1)

@pytest.mark.parametrize("states,paused,request_ago,job_end_ago,expected", [
    (("running",), False, 3_000.0, 3_000.0, False),        # busy running is never idle, however long ago
    (("running",), True, 3_000.0, None, False),            # a paused runner does not make a running job idle
    (("waiting",), False, 3_000.0, 3_000.0, False),        # waiting with the runner going will start: busy
    (("waiting",), True, 3_000.0, None, True),             # waiting + paused is not busy, or a broken disk keeps it alive
    (("waiting",), True, 59.5, None, False),               # ...but the idle period still has to pass
    (("failed", "interrupted"), False, 3_000.0, None, True),  # items that wait for Retry are not work
    (("waiting", "running"), True, 3_000.0, None, False),
    ((), False, 60.0, None, True),                         # exactly idle_secs counts as idle
    ((), False, 59.5, None, False),                        # one tick under does not
    ((), False, 3_000.0, None, True),
])
def test_b1_busy_is_never_idle_and_the_period_must_pass_from_the_last_request(
        states, paused, request_ago, job_end_ago, expected):
    """B1. Catches a predicate that treats a paused runner's waiting items as busy, one that ignores `paused`, one that
    forgets `running`, one that reads failed or interrupted items as busy, `>` for `>=`, and a wrong boundary."""
    assert idle(states, paused=paused, request_ago=request_ago, job_end_ago=job_end_ago) is expected


@pytest.mark.parametrize("request_ago,job_end_ago,expected", [
    (3_000.0, 59.5, False), (3_000.0, 60.0, True),   # the job end is the later moment
    (59.5, 3_000.0, False), (60.0, 3_000.0, True),   # the request is the later moment
    (60.0, 59.5, False), (59.5, 60.0, False),        # either one recent keeps it awake
    (60.0, None, True), (59.5, None, False),         # no job has ended yet: None is ignored, and does not crash
])
def test_b1_the_idle_period_counts_from_the_later_of_the_last_request_and_the_last_job_end(
        request_ago, job_end_ago, expected):
    """B1. Catches a predicate that uses `last_request` alone (a job that outlasts the period would end with the server
    exiting at once), one that uses `last_job_end` alone, `min` for `max`, and `max(x, None)` raising TypeError."""
    assert idle((), request_ago=request_ago, job_end_ago=job_end_ago) is expected


def test_b1_the_period_is_the_one_it_is_given():
    """B1. Catches a predicate with 60 written into it, so a longer idle_secs would still exit at 60."""
    assert idle((), request_ago=60.0, idle_secs=120.0) is False
    assert idle((), request_ago=120.0, idle_secs=120.0) is True


@pytest.mark.parametrize("ending,states,paused", [
    ("success", (), False),
    ("a failure code", ("failed",), False),
    ("internal_error", ("failed",), False),
    ("interruption", ("interrupted",), False),
    ("put-back to waiting", ("waiting",), True),   # a put-back with the runner going is busy: its own row below
])
def test_b1_each_way_a_job_ends_leaves_the_server_awake_until_the_period_has_passed_from_that_end(
        ending, states, paused):
    """B1, the rows by ending (the queue each ending leaves behind, with `last_job_end` the end's time and the last
    request long ago). Falsifier: a predicate that ignores `last_job_end` goes idle at once on every row. The runner
    side of this (that each ending records the time) is the next test, and task 23 owns the last two endings."""
    just_after, exactly, a_tick_under = 1.0, IDLE_SECS, IDLE_SECS - 0.5
    assert idle(states, paused=paused, request_ago=3_000.0, job_end_ago=just_after) is False, ending
    assert idle(states, paused=paused, request_ago=3_000.0, job_end_ago=a_tick_under) is False, ending
    assert idle(states, paused=paused, request_ago=3_000.0, job_end_ago=exactly) is True, ending


def test_b1_a_put_back_item_is_busy_while_the_runner_is_going_so_it_is_never_idle():
    """B1 / section 5.5. Catches a predicate that treats a put-back (waiting) item as spent work and exits the server
    under a job that is about to start."""
    assert idle(("waiting",), paused=False, request_ago=3_000.0, job_end_ago=3_000.0) is False


def ending_success(world):
    world.families("alpha")
    return world.runner(), world.queue("1111000000000001", OLDER), None


def ending_launch_failed(world):
    world.families("alpha")
    world.registry = FailingLaunch(world.registry, fail_on=1)  # launch 1 is the scan
    return world.runner(), world.queue("1111000000000002", OLDER), "launch_failed"


def ending_scan_failed(world):
    world.families("alpha")
    runner = runner_with(world, write_program(world, "scan_exits_one.py", SCAN_EXITS_ONE))
    return runner, world.queue("1111000000000003", OLDER), "scan_failed"


def ending_internal_error(world):
    runner = runner_with(world, write_program(world, "scan_no_label.py", FAMILY_WITHOUT_LABEL))
    return runner, world.queue("1111000000000004", OLDER), "internal_error"


@pytest.mark.parametrize("ending", [ending_success, ending_launch_failed, ending_scan_failed, ending_internal_error],
                         ids=lambda ending: ending.__name__[len("ending_"):])
def test_b1_the_runner_records_the_end_of_every_job_and_the_server_is_not_idle_just_after_it(world, ending):
    """B1's falsifier, driven through a real JobRunner.run_next with the existing fakes: a runner that records the end
    only on success leaves `last_job_end` None on the failure rows, and with the last request long ago the predicate
    then says idle at once. The `last_job_end` half is built (tasks 19 to 21) and is asserted first, so a red
    run of this test names `is_idle` as the missing piece. The put-back and the interruption are task 23's."""
    runner, item, code = ending(world)
    before = time.monotonic()
    assert Bounded(runner.run_next).result() == item["item"]
    after = time.monotonic()
    ended = runner.last_job_end
    assert ended is not None and before <= ended <= after, "the end's time was not recorded as time.monotonic()"
    if code is None:
        assert world.item(item["item"]) == (None, None)
    else:
        failed_detail(world, item["item"], code)
    queue, long_ago = world.ledger.snapshot()["queue"], after - 10_000.0
    assert jobs().is_idle(queue, runner.paused(), long_ago, ended, after, IDLE_SECS) is False
    assert jobs().is_idle(queue, runner.paused(), long_ago, ended, ended + IDLE_SECS, IDLE_SECS) is True


# ------------------------------------------------------------------------------- C. is_status_poll

@pytest.mark.parametrize("path,expected", [
    ("/ledger/status", True), ("/ledger/status?x=1", True), ("/ledger/status?", True),
    ("/ledger/status/", False), ("/ledger/statusx", False), ("/ledger/status/extra", False),
    ("/ledger", False), ("/", False), ("", False), ("/ledger/other", False), ("/command", False),
    ("/Ledger/status", False), ("/LEDGER/STATUS", False), ("/ledger/Status", False),
])
def test_is_status_poll_is_true_only_for_the_status_path_before_any_query(path, expected):
    """Section 2 default 2. Catches a prefix test (`/ledger/statusx`, `/ledger/status/`), an exact compare that a query
    string defeats (the page's poll would then keep the server alive), a case-folded compare, and a test so broad that
    `/ledger` or `/` (the requests that must still move the clock) are skipped."""
    import ledger_routes
    assert ledger_routes.is_status_poll(path) is expected


# ----------------------------------------------------------------------------- D. the real server

def read_doc(tree):
    try:
        return json.loads((tree / ledger_state.LEDGER_FILE).read_text())
    except (OSError, ValueError):
        return None  # not there yet


def item_in(doc, item_id):
    return next((i for i in doc["queue"] if i["item"] == item_id), None) if doc else None


def wait_for_file(srv, check, what, secs=WAIT_SECS):
    """Poll ledger.json (never HTTP) until `check(doc)` is truthy; fail with the server's stderr after `secs`."""
    deadline = time.monotonic() + secs
    while time.monotonic() < deadline:
        doc = read_doc(srv.tree)
        if doc is not None and check(doc):
            return doc
        time.sleep(0.05)
    pytest.fail("never happened within %d s: %s\nledger.json: %s\nserver stderr:\n%s"
                % (secs, what, json.dumps(read_doc(srv.tree), indent=1), srv.stderr))


def is_over(doc, item_id):
    """The item has left `waiting` and `running`: it ended (failed here, since the fake scan finds no repository)."""
    item = item_in(doc, item_id)
    return item is not None and item["state"] not in ("waiting", "running")


@pytest.fixture
def lab(tmp_path):
    """A harness tree with the fakes dropped in, and teardown that kills every server and every analyzer it started."""
    tree = harness.build_tree(tmp_path)
    ctrl, pidfile = tmp_path / "ctrl", tmp_path / "analyzer.pid"
    ctrl.mkdir()
    (tree / "ledger_scan.py").write_text(FAKE_SCAN.replace("__CTRL__", repr(str(ctrl))))
    (tree / "analyze.py").write_text(HANGING_ANALYZER_WITH_PID.replace("__PIDFILE__", repr(str(pidfile))))
    proj = tmp_path / "proj"
    proj.mkdir()
    box = SimpleNamespace(tmp=tmp_path, tree=tree, ctrl=ctrl, pidfile=pidfile, proj=str(proj.resolve()), servers=[])

    def start(**kwargs):
        box.servers.append(harness.launch(tmp_path, tree=tree, **kwargs))
        return box.servers[-1]

    box.start = start
    box.pids = lambda: [int(line) for line in pidfile.read_text().split() if line] if pidfile.exists() else []
    box.calls = lambda mode: (ctrl / ("calls-" + mode)).read_text().splitlines() if (ctrl / ("calls-" + mode)).exists() else []
    yield box
    (ctrl / "release").write_text("")  # a fake scan waiting for it leaves at once
    for srv in box.servers:
        srv.stop()
    for pid in box.pids():  # a hard-killed server leaves its analyzer behind; each is its own process-group leader
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass


def seeded(lab, items):
    (lab.tree / ledger_state.LEDGER_FILE).write_text(json.dumps(doc_of(items)))


def post_analyze(srv, directory, branch):
    body = json.dumps({"op": "analyze", "directory": directory, "branch": branch})
    answer = srv.request("POST", "/ledger", headers={"Content-Type": "application/json", TOKEN: srv.token}, body=body)
    return answer.status, answer.json()


def request_of(lab, branch):
    return {"directory": lab.proj, "repo": "", "branch": branch, "worktree": ""}


def assert_recovered_and_still_so(srv, lab, hung, finished):
    """`hung` became `interrupted` with no stage or repo and `finished` ran to its end; a moment later nothing moved."""
    doc = read_doc(srv.tree)
    assert item_in(doc, hung)["state"] == "interrupted" and item_in(doc, hung)["detail"] == DETAIL_UNKNOWN
    assert item_in(doc, hung)["error"] is None
    assert item_in(doc, finished)["state"] == "failed" and item_in(doc, finished)["error"] == "no_repository"
    time.sleep(SETTLE_SECS)
    assert read_doc(srv.tree) == doc, "ledger.json moved after the restart settled (the interrupted item restarted?)"


def test_d3_a_seeded_running_item_becomes_interrupted_and_the_waiting_one_starts_with_no_request(lab):
    """D3, the seeded form (spec criteria: seeding makes the restart's own recovery the only thing that can change the
    item). No request that submits work is sent. Catches: no recovery (the item stays `running` for ever), a recovery
    that puts it back to `waiting` or restarts it (the fake scan's log would name its directory), and a runner never
    woken at startup (the waiting item would sit until some request woke it: this fails on a timeout)."""
    hung = make_item("1111111111111111", "running", OLDER, request=request_of(lab, "seeded"))
    hung["run"] = ledger_state.run_id(lab.proj, "", "seeded", "")
    other = lab.tmp / "other"
    other.mkdir()
    waiting = make_item("2222222222222222", "waiting", "2026-11-03T10:00:00Z", request=dict(request_of(lab, "seeded"),
                                                                                         directory=str(other.resolve())))
    waiting["run"] = ledger_state.run_id(str(other.resolve()), "", "seeded", "")
    seeded(lab, [hung, waiting])
    srv = lab.start()
    wait_for_file(srv, lambda doc: is_over(doc, waiting["item"]), "the waiting item to start by itself and finish")
    assert_recovered_and_still_so(srv, lab, hung["item"], waiting["item"])
    assert lab.calls("seeded") == [str(other.resolve())], "the scan ran for something other than the waiting item"


def test_d3_after_a_real_sigkill_the_restart_makes_the_hung_job_interrupted_and_starts_the_waiting_one(lab):
    """D3, the hard-kill form. The first server's first job hangs in a fake analyzer; the server alone gets SIGKILL
    (not `Server.stop()`'s SIGTERM, whose shutdown path would hide the recovery); a second server starts on the same
    store folder. Catches: no recovery, a restart of the interrupted job (a second pid would be
    recorded and the scan log would grow), a waiting item that does not start, and recovery that runs only in memory."""
    first = lab.start()
    assert post_analyze(first, lab.proj, "hang")[0] == 200
    wait_for_file(first, lambda doc: lab.pids() and doc["queue"], "the first job running its analyzer")
    queue = read_doc(first.tree)["queue"]
    assert [item["state"] for item in queue] == ["running"]
    hung_id = queue[0]["item"]
    answer = post_analyze(first, lab.proj, "quick")
    assert answer[0] == 200 and answer[1]["started"] is False
    waiting_id = answer[1]["item"]
    analyzer_pids = lab.pids()
    assert len(analyzer_pids) == 1
    first.proc.send_signal(signal.SIGKILL)
    assert first.proc.wait(timeout=10) == -signal.SIGKILL
    doc = read_doc(first.tree)
    assert [item["state"] for item in doc["queue"]] == ["running", "waiting"], "the kill left an unexpected file"
    second = lab.start(stderr_path=lab.tmp / "second-stderr.log")
    wait_for_file(second, lambda doc: is_over(doc, waiting_id), "the waiting item to start by itself and finish")
    assert_recovered_and_still_so(second, lab, hung_id, waiting_id)
    assert lab.pids() == analyzer_pids, "a second analyzer was started for the interrupted item"
    assert len(lab.calls("hang")) == 2, "the interrupted item was scanned again (submit + first job only)"


def test_d4_a_job_runs_to_completion_with_no_client_connected(lab):
    """D4. One analyze request, answered and closed; nothing else is ever sent. The fake scan holds the job until a
    file appears, so the job is seen `running` while nobody is connected, and ends after the file does. Falsifier: a
    runner that only advances while someone polls (the item would stay `running`, or `waiting`, for ever)."""
    srv = lab.start()
    status, body = post_analyze(srv, lab.proj, "gated")
    assert status == 200 and body["started"] is True
    wait_for_file(srv, lambda doc: item_in(doc, body["item"]) and item_in(doc, body["item"])["state"] == "running",
                  "the job running")
    time.sleep(SETTLE_SECS)  # no client, a moment of it
    assert item_in(read_doc(srv.tree), body["item"])["state"] == "running"
    (lab.ctrl / "release").write_text("")
    doc = wait_for_file(srv, lambda doc: is_over(doc, body["item"]), "the job to end with no client connected")
    assert (item_in(doc, body["item"])["state"], item_in(doc, body["item"])["error"]) == ("failed", "no_repository")


# --------------------------------------------------------------- E. B2, the idle exit (slow, 60 s floor kept)

class StatusPoller(threading.Thread):
    """GET /ledger/status once a second with the real token, noting when each answer came, until told to stop."""

    def __init__(self, srv, token):
        super().__init__(daemon=True)
        self.srv, self.token, self.stop_now, self.answers = srv, token, threading.Event(), []

    def run(self):
        while not self.stop_now.is_set():
            try:
                answer = self.srv.request("GET", STATUS, headers={TOKEN: self.token}, timeout=5)
                self.answers.append((time.monotonic(), answer.status))
            except (OSError, http.client.HTTPException):
                if self.srv.proc.poll() is not None:
                    return
            self.stop_now.wait(1.0)


@pytest.fixture
def idle_server(tmp_path):
    """A server with the real 60 s idle floor and a 1 s watchdog poll; `.t0` is when the last real request was made."""
    srv = harness.launch(tmp_path, overrides={"TREKO_IDLE_SECS": "60", "TREKO_POLL_SECS": str(POLL_SECS)})
    token = srv.token  # a GET /, the last request that counts; fetched before the clock starts
    poller = StatusPoller(srv, token)
    srv.t0, srv.poller = time.monotonic(), poller
    yield srv
    poller.stop_now.set()
    poller.join(10)
    srv.stop()


def assert_polled_until_the_end(srv, exit_at):
    answers = srv.poller.answers
    assert answers and all(status == 200 for _, status in answers), "the status poll was not being answered: %r" % answers[:3]
    assert len(answers) >= 40, "only %d status polls were made, so the clock was not tested" % len(answers)
    assert exit_at - answers[-1][0] <= 4, "the poller stopped before the server did"


@SLOW
def test_b2_a_status_only_poller_does_not_keep_the_server_alive(idle_server):
    """B2. The 60 s floor is kept. /ledger/status is polled every second for the whole time; the server must still say
    `idle for 60s; exiting` and exit 0 within idle + poll + margin of the last real request. Falsifier: a reset of the
    clock on every connection (today's `process_request`), which keeps the server alive for ever: this fails on its
    deadline. Also catches an exit before the period (the lower bound)."""
    srv = idle_server
    srv.poller.start()
    deadline = srv.t0 + 60 + POLL_SECS + MARGIN_SECS
    code = srv.wait_for_exit(timeout=max(0.0, deadline - time.monotonic()))
    exit_at = time.monotonic()
    assert code is not None, "still alive %.0f s after the last real request, with /ledger/status polled throughout" % (
        exit_at - srv.t0)
    assert code == 0 and "server: idle for 60s; exiting" in srv.stderr
    assert exit_at - srv.t0 >= 55, "the server exited %.1f s after its last request, before the idle period" % (exit_at - srv.t0)
    assert_polled_until_the_end(srv, exit_at)


@SLOW
def test_b2_control_a_request_that_is_not_a_status_poll_does_move_the_clock(idle_server):
    """B2's control. A GET / about 40 s in, with status still polled throughout: the server is alive at 62 s (it would
    have exited at about 61 s without that request) and exits by about 100 s. Catches an exemption so wide that every
    request is skipped (the server would exit at about 61 s), and, as above, a poll that keeps it alive."""
    srv = idle_server
    srv.poller.start()
    while time.monotonic() < srv.t0 + 40:
        assert srv.proc.poll() is None, "the server exited before the request at 40 s:\n" + srv.stderr
        time.sleep(0.25)
    assert srv.get("/").status == 200
    while time.monotonic() < srv.t0 + 62:
        time.sleep(0.25)
    assert srv.proc.poll() is None, "the server exited at %.1f s, as if the request at 40 s had not moved the clock" % (
        time.monotonic() - srv.t0)
    deadline = srv.t0 + 40 + 60 + POLL_SECS + MARGIN_SECS
    code = srv.wait_for_exit(timeout=max(0.0, deadline - time.monotonic()))
    exit_at = time.monotonic()
    assert code is not None, "still alive %.0f s after the last real request, with /ledger/status polled throughout" % (
        exit_at - (srv.t0 + 40))
    assert code == 0 and "server: idle for 60s; exiting" in srv.stderr
    assert exit_at - srv.t0 >= 95
    assert_polled_until_the_end(srv, exit_at)
