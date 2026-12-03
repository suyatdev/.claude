"""Task 27 (docs/features/treko-ledger.spec.md section 5.2, 5.4 step 1, 5.6; decision D61): the queue's order, every allowed
change of an item's state, and two requests racing. Owns D1, D2 and D9. Lives in its own file, not in test_ledger_jobs.py
(589 of 800 lines), by D61 answer 1.

  * D1  the runner starts the oldest waiting item and one job runs at a time, with the REAL runner thread; first in,
        first out, and a retried item keeps its place, so it runs next.
  * D2  one item is walked through every change of the section 5.2 diagram that a request or a job can make, each state
        reached by a real job (a refused launch, a registry that closes mid-job, a failed claim save), never hand-seeded;
        memory and ledger.json are compared after every step.
  * D9  the ledger lock: two requests sent through `ledger_routes.handle_op`, held at an inner barrier that sits just in
        front of `enqueue`, `retry_item`, `remove_item` and the runner's `_claim`, so both reach the ledger lock together
        in every one of the 50 rounds. No test says which side wins. A falsifier per race swaps in a check-then-sleep-then-act
        stand-in and requires the SAME round check to fail, which proves the check can fail.

NOT re-tested here, because it is already pinned: D9's plain `retry` while a same-run item waits is test_ledger_edits.py:146,
:264-265 and :356; every refused edit (no_such_item, item_running, not_retryable, already_queued) is that file too; the
success exit (running -> run written) is test_ledger_runner.py; "oldest" by `queuedAt` over list order is
test_ledger_runner.py:364. There is deliberately NO test that a second job cannot start while one is `running`: D61
answer 2 adds no guard to `_claim`, one runner thread is the guarantee, and test 1 proves it with that thread.

FAKES. Races run with a stand-in registry that starts nothing: `InstantScan` answers a scan at once, `Refusing` and
`HeldThenRefused` fail every launch with OSError. D1 test 1 and the interrupted step of D2 use the runner tests' real fake
scan and analyzer in a real child process. Each test names the wrong implementation it catches."""

import errno
import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_jobs  # noqa: E402
import ledger_routes  # noqa: E402
import ledger_state  # noqa: E402
from test_ledger_accept import fake_scan, make_ledger, queued, req, rid  # noqa: E402
from test_ledger_accept_server import Runner  # noqa: E402  (counts wake() calls; thread safe, a list append)
from test_ledger_runner import ANALYZE_SECS, QUIET_SECS, SCAN_SECS, wait_until, world  # noqa: E402,F401  (`world` is a fixture)
from test_ledger_shutdown import ClosesAtLaunch  # noqa: E402
from test_ledger_write_failures import failing_world  # noqa: E402

ROUNDS = 50
PARTIES = 2
BARRIER_SECS = 10
JOIN_SECS = 20
SWITCH_INTERVAL = 1e-6  # a thread switch every microsecond, so a check made outside the lock gets interrupted
LAUNCH_HOLD_SECS = 10  # the longest a launch stand-in waits to be told the remove has answered
LOOK_GAP_SECS = 0.01  # what a check-then-act stand-in sleeps between its check and its act
ALREADY_QUEUED = (409, "already_queued", "already_queued")
ITEM_RUNNING = (409, "item_running", "item_running")
REMOVED = (200, {"ok": True, "op": "remove"})
RETRIED = (200, {"ok": True, "op": "retry"})
OK_SCAN_STDOUT = json.dumps({"outcome": "ok", "families": [], "questions": [], "missed": {}})
FIRST_AT, SECOND_AT, THIRD_AT = "2026-11-03T09:00:00Z", "2026-11-03T10:00:00Z", "2026-11-03T11:00:00Z"
ITEM_A, ITEM_B, ITEM_C = "2727000000000001", "2727000000000002", "2727000000000003"


# ------------------------------------------------------------------------------------------------ stand-ins

class FakeScanProc:
    """What `run_scan` needs of a finished child: an answer from `communicate`, an exit status, and no pipes to close."""
    returncode, stdin, stdout, stderr = 0, None, None, None

    def communicate(self, text, timeout=None):
        return OK_SCAN_STDOUT, ""


class InstantScan:
    """A registry whose every launch is a scan that finds nothing to complain about, with no process started."""
    closed = False

    def launch(self, argv, **kwargs):
        return FakeScanProc()

    def release(self, proc):
        pass


class Refusing:
    """A registry that starts nothing: every launch fails with OSError (spec 5.4: the item ends `launch_failed`). It also
    has the two methods the `world` fixture calls at teardown."""
    closed = False

    def __init__(self):
        self.launches = []

    def launch(self, argv, **kwargs):
        self.launches.append(argv)
        self.refuse()

    def refuse(self):
        raise OSError(errno.EACCES, "Permission denied")

    def close(self):
        pass

    def kill_all(self):
        pass


class HeldThenRefused(Refusing):
    """A launch that waits for `release` (at most LAUNCH_HOLD_SECS), then fails: the runner's start, held in the open."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def refuse(self):
        self.release.wait(LAUNCH_HOLD_SECS)
        super().refuse()


def config_of(ledger, registry, runner):
    return {"ledger": ledger, "registry": registry, "scan_secs": SCAN_SECS, "runner": runner, "scan_program": None}


def send(op, config, **fields):
    return ledger_routes.handle_op(op, fields, config)


def at(world, item_id, state, on_disk=None):
    """The item as memory and ledger.json hold it, both in `state` (disk in `on_disk` when the file is meant to lag, as
    after a failed save). Without `on_disk` the two rows must be equal in every field. Returns the memory row."""
    memory, disk = world.item(item_id)
    assert memory is not None and disk is not None, "item %s: memory %r, disk %r" % (item_id, memory, disk)
    assert memory["state"] == state and disk["state"] == (on_disk or state), (memory["state"], disk["state"])
    if on_disk is None:
        assert memory == disk
    return memory


# ------------------------------------------------------------------------------------------------------ D1

def test_d1_analyze_starts_at_once_when_idle_and_queues_behind_a_running_job(world):
    """Spec 5.2 (start now or queue) and D61 answer 2, with the real runner thread. The first job's scan is held, so the
    second request must say `started: false`, sit `waiting` in memory and on disk, and get no scan of its own. Catches a
    `started` that is always true, a runner that scans a second item while one runs (two scans; the second's own copy of
    ledger.json would show two `running`), and a second item that is lost, or runs before the first one's end."""
    world.families("alpha")
    world.ctrl.write_json("scan.json", {"hold": True})
    runner = world.runner()
    config = config_of(world.ledger, world.registry, runner)
    config["scan_program"] = fake_scan(world.tmp_path, "ok")  # the submit-time scan; the runner's is the held one
    first_request = {"directory": world.directory, "repo": "", "branch": "one", "worktree": ""}
    second_request = dict(first_request, branch="two")
    runner.start()
    try:
        status, body = send("analyze", config, directory=world.directory, branch="one")
        first = body["item"]
        assert (status, body["started"]) == (200, True)
        wait_until(lambda: world.ctrl.exists("scan-started"), "the first job's scan started")
        status, body = send("analyze", config, directory=world.directory, branch="two")
        second = body["item"]
        assert (status, body["started"]) == (200, False)
        time.sleep(QUIET_SECS)  # long enough for a runner that would start it to have done so
        at(world, first, "running")
        at(world, second, "waiting")
        assert world.ctrl.scan_requests() == [first_request], "the second item was scanned while the first ran"
        world.ctrl.touch("scan-release")
        wait_until(lambda: not world.ledger.snapshot()["queue"], "both jobs ended")
        assert world.ctrl.scan_requests() == [first_request, second_request], "the jobs ran out of order"
        saw = json.loads((world.ctrl.folder / "scan-saw-ledger.json").read_text())  # the file as the second scan began
        assert [(item["item"], item["state"]) for item in saw["queue"]] == [(second, "running")]
        assert world.disk()["queue"] == []
    finally:
        world.ctrl.release_all()
        world.registry.close()
        runner.wake()  # a closed registry ends the loop


def test_d1_first_in_first_out_and_a_retried_item_runs_next(world):
    """Spec 5.2: oldest first, and a retried item keeps its place so it runs next. Three items A, B, C by `queuedAt`; every
    launch is refused, so each job ends `failed` with no process. After A fails it is retried, and the order of the jobs
    must be A, A, B, C. Falsifier: a retry that moves the item to the end or restamps `queuedAt` (B would run second), a
    runner that takes the last waiting item, and a retried item that loses its `queuedAt`."""
    world.registry = Refusing()
    for item_id, queued_at, repo in ((ITEM_A, FIRST_AT, "a"), (ITEM_B, SECOND_AT, "b"), (ITEM_C, THIRD_AT, "c")):
        world.queue(item_id, queued_at, repo=repo)
    runner = world.runner()
    config = config_of(world.ledger, world.registry, Runner(world.ledger))
    order = [runner.run_next()]
    assert at(world, ITEM_A, "failed")["error"] == "launch_failed"
    assert send("retry", config, item=ITEM_A) == RETRIED
    assert at(world, ITEM_A, "waiting")["queuedAt"] == FIRST_AT
    order += [runner.run_next() for _ in range(4)]
    assert order == [ITEM_A, ITEM_A, ITEM_B, ITEM_C, None], order
    assert [item["item"] for item in world.ledger.snapshot()["queue"]] == [ITEM_A, ITEM_B, ITEM_C]
    assert len(world.registry.launches) == 4, "one scan launch per job, and none for a job that never ran"


# ------------------------------------------------------------------------------------------------------ D2

def runner_over(world, registry):
    world.registry = registry
    return world.runner()


def test_d2_one_item_takes_every_transition_through_public_entry_points(world):
    """Spec 5.2, D2 (with round 5's put-back, driven as D6 drives it). One item goes waiting -> failed -> waiting ->
    interrupted -> waiting -> put back to waiting -> failed (`ledger_write_failed`) -> waiting -> removed, every state reached
    by a real job and every move by `handle_op` or `run_next`. Memory and ledger.json are compared after each step; the one
    step where the file must lag (a failed save) says so. Catches a retry that keeps the old `error` or `detail`, a
    put-back that ends `interrupted`, a failed claim that reaches the file, and a remove that leaves either copy behind."""
    saves = failing_world(world)  # unarmed it is the real writer; armed it fails one numbered save or runs a hook
    world.families("alpha")
    wakes = Runner(world.ledger)
    config = config_of(world.ledger, InstantScan(), wakes)
    status, body = send("analyze", config, directory=world.directory)
    item = body["item"]
    assert (status, body["started"]) == (200, True)
    at(world, item, "waiting")

    runner = runner_over(world, Refusing())  # waiting -> running -> failed: the launch is refused
    assert runner.run_next() == item
    row = at(world, item, "failed")
    assert (row["error"], row["detail"]["stage"], row["detail"]["errno"]) == ("launch_failed", "scan", "EACCES")
    assert send("retry", config, item=item) == RETRIED  # failed -> waiting
    row = at(world, item, "waiting")
    assert (row["error"], row["detail"]) == (None, None)

    runner = runner_over(world, ClosesAtLaunch(ledger_jobs.ChildRegistry(dict(os.environ)), 2))  # the analyzer's launch
    assert runner.run_next() == item  # waiting -> running -> interrupted: the registry closes as the analyzer starts
    row = at(world, item, "interrupted")
    assert (row["error"], row["detail"]["stage"], row["detail"]["repo"]) == (None, "worktrees", "alpha")
    assert send("retry", config, item=item) == RETRIED  # interrupted -> waiting
    assert at(world, item, "waiting")["detail"] is None

    shutting_down = ledger_jobs.ChildRegistry({})
    saves.arm(hooks={1: shutting_down.close})  # the registry closes during the claim's save, after the closed check
    runner = runner_over(world, shutting_down)
    assert runner.run_next() == item  # waiting -> running -> waiting: its scan refused by the closed registry
    at(world, item, "waiting")
    assert saves.calls == 2, "the put-back is the claim's save and one more"

    saves.arm(1)  # waiting -> failed: the claim's save fails, so nothing starts and the file keeps `waiting`
    runner = runner_over(world, Refusing())
    assert runner.run_next() == item and runner.paused()
    row = at(world, item, "failed", on_disk="waiting")
    assert (row["error"], row["detail"]["stage"], row["detail"]["errno"]) == ("ledger_write_failed", "start", "ENOSPC")
    assert send("retry", config, item=item) == RETRIED  # failed -> waiting, and the good save ends the runner's pause
    at(world, item, "waiting")
    assert not runner.paused()

    assert send("remove", config, item=item) == REMOVED  # waiting -> gone
    assert world.item(item) == (None, None)
    assert len(wakes.saw) == 4, "analyze and each of the three retries wake the runner; a remove does not"


def test_d2_a_failed_item_and_an_interrupted_item_can_each_be_removed(world):
    """Spec 5.2: `failed -> [*]` and `interrupted -> [*]` by remove. A is failed by a refused launch, B interrupted by a
    registry that closes as its analyzer starts. Catches a remove that only takes a `waiting` item, and one that takes the
    item out of memory but not out of ledger.json."""
    world.families("alpha")
    world.queue(ITEM_A, FIRST_AT, repo="a")
    world.queue(ITEM_B, SECOND_AT, repo="alpha")
    config = config_of(world.ledger, InstantScan(), Runner(world.ledger))
    assert runner_over(world, Refusing()).run_next() == ITEM_A
    assert runner_over(world, ClosesAtLaunch(ledger_jobs.ChildRegistry(dict(os.environ)), 2)).run_next() == ITEM_B
    at(world, ITEM_A, "failed")
    at(world, ITEM_B, "interrupted")
    assert send("remove", config, item=ITEM_A) == REMOVED and send("remove", config, item=ITEM_B) == REMOVED
    assert (world.item(ITEM_A), world.item(ITEM_B)) == ((None, None), (None, None))


# ------------------------------------------------------------------------------------------------------ D9

def meeting(gate, call):
    """`call` behind the round's inner barrier: whoever gets here waits for the other side before it goes on."""
    def inner(*args, **kwargs):
        gate.barrier.wait()
        return call(*args, **kwargs)
    return inner


def new_round(folder, items=(), registry=None):
    ledger = make_ledger(folder, items)
    wakes = Runner(ledger)
    registry = registry or InstantScan()
    return SimpleNamespace(folder=folder, ledger=ledger, wakes=wakes, registry=registry, answers=None,
                           config=config_of(ledger, registry, wakes))


def run_rounds(tmp_path, monkeypatch, scenario, rounds=ROUNDS):
    """`rounds` times: a fresh folder and ledger from `scenario(folder)`, two threads released together by an outer barrier,
    both held again at an inner barrier in front of the ledger call, then `round.check(round)` in this thread. Whatever a
    thread raises is raised here (a broken barrier is an error, not a failed check)."""
    gate = SimpleNamespace(barrier=None)
    for owner, name in ((ledger_routes, "enqueue"), (ledger_routes, "retry_item"), (ledger_routes, "remove_item"),
                        (ledger_jobs.JobRunner, "_claim")):
        monkeypatch.setattr(owner, name, meeting(gate, getattr(owner, name)))
    previous = sys.getswitchinterval()
    sys.setswitchinterval(SWITCH_INTERVAL)
    try:
        for number in range(rounds):
            folder = tmp_path / str(number)
            folder.mkdir()
            current = scenario(folder)
            gate.barrier, start = threading.Barrier(PARTIES, timeout=BARRIER_SECS), threading.Barrier(PARTIES, timeout=BARRIER_SECS)
            current.answers, errors = [None] * PARTIES, []

            def side(slot, call):
                try:
                    start.wait()
                    current.answers[slot] = call()
                except BaseException as error:  # noqa: BLE001 - handed to the test thread below
                    errors.append(error)

            threads = [threading.Thread(target=side, args=(slot, call), daemon=True) for slot, call in enumerate(current.sides)]
            [thread.start() for thread in threads]
            [thread.join(JOIN_SECS) for thread in threads]
            if any(thread.is_alive() for thread in threads):
                pytest.fail("round %d: a thread was still running after %d s" % (number, JOIN_SECS))
            if errors:
                raise errors[0]
            current.check(current)
    finally:
        sys.setswitchinterval(previous)


def memory_is_disk(current):
    on_disk = json.loads((current.folder / ledger_state.LEDGER_FILE).read_text())
    assert current.ledger.snapshot() == on_disk, "memory and ledger.json differ: %r" % (current.answers,)


def check_one_live_item(current):
    """The round check for D9's two `analyze` rounds: one live item for the run, memory equal to disk, one request answered
    200 and the other `409 already_queued`, and exactly one wake. Never says which side won."""
    live = [item for item in current.ledger.snapshot()["queue"]
            if item["run"] == current.run and item["state"] in ledger_state.LIVE_STATES]
    assert len(live) == 1, "%d live items for one run: %r" % (len(live), current.answers)
    assert sorted(answer[0] for answer in current.answers) == [200, 409] and ALREADY_QUEUED in current.answers, current.answers
    assert len(current.wakes.saw) == 1, "%d wakes" % len(current.wakes.saw)
    memory_is_disk(current)


def identical_analyzes(folder):
    current = new_round(folder)
    request = req("/work/a")
    current.run, current.check = rid(request), check_one_live_item
    current.sides = [lambda: send("analyze", current.config, directory="/work/a")] * PARTIES
    return current


def retry_against_analyze(folder):
    failed = queued(req("/work/a"), "failed", 1)
    current = new_round(folder, [failed])
    current.run, current.check = failed["run"], check_one_live_item
    current.sides = [lambda: send("retry", current.config, item=failed["item"]),
                     lambda: send("analyze", current.config, directory="/work/a")]
    return current


def check_remove_against_start(current):
    """Either the runner claimed the item (`run_next` answered its id, the one launch was tried, the remove was refused with
    `item_running`, the item is still queued) or the remove won (`run_next` answered None, nothing launched, the item is
    gone). Any mix of the two is the bug."""
    started, removed = current.answers
    queue = [item["item"] for item in current.ledger.snapshot()["queue"]]
    if started is not None:
        assert (started, removed, queue) == (current.item, ITEM_RUNNING, [current.item]), current.answers
        assert len(current.registry.launches) == 1
    else:
        assert (removed, queue, current.registry.launches) == (REMOVED, [], []), current.answers
    memory_is_disk(current)


def remove_against_start(folder):
    waiting = queued(req("/work/a"), "waiting", 1)
    current = new_round(folder, [waiting], HeldThenRefused())
    runner = ledger_jobs.JobRunner(current.ledger, current.registry, folder / "tracker-data.js", ANALYZE_SECS, SCAN_SECS)
    current.item, current.check = waiting["item"], check_remove_against_start

    def remove():
        answer = send("remove", current.config, item=waiting["item"])
        current.registry.release.set()  # only now may a started job's launch go on and fail
        return answer

    current.sides = [runner.run_next, remove]
    return current


def test_d9_two_identical_analyze_requests_leave_one_item_and_one_409(tmp_path, monkeypatch):
    """Spec 5.6, D9. Catches a duplicate check made outside the ledger lock (check, lock, append): two items, two 200s,
    two wakes. 50 rounds at a microsecond switch interval; no round says which request wins."""
    run_rounds(tmp_path, monkeypatch, identical_analyzes)


def test_d9_remove_racing_the_runners_start_is_refused_or_never_started(tmp_path, monkeypatch):
    """Spec 5.6, D9. Catches a claim that is not decided inside the lock, or a remove that is: the item removed AND started
    (a launch for an item no longer queued), or running AND removed (`run_next` answered, the remove said 200)."""
    run_rounds(tmp_path, monkeypatch, remove_against_start)


def test_d9_retry_racing_an_analyze_leaves_one_live_item(tmp_path, monkeypatch):
    """Spec 5.6, D9 (round 2): `retry` of a failed item against an `analyze` of the same request. Catches a retry or an
    enqueue that checks for the other's item outside the lock, which leaves two live items for one run."""
    run_rounds(tmp_path, monkeypatch, retry_against_analyze)


def enqueue_after_looking(ledger, request):
    """The bug the lock is for: the duplicate check is made, then time passes, then the item is appended."""
    run = rid(request)
    if any(item["run"] == run and item["state"] in ledger_state.LIVE_STATES for item in ledger.snapshot()["queue"]):
        return None, None, "already_queued"
    time.sleep(LOOK_GAP_SECS)
    item = queued(request, "waiting", int.from_bytes(os.urandom(6), "big"))
    ledger.update(lambda state: {**state, "queue": [*state["queue"], item]})
    return item["item"], True, None


def retry_after_looking(ledger, item_id):
    state = ledger.snapshot()
    target = next(item for item in state["queue"] if item["item"] == item_id)
    if any(item["run"] == target["run"] and item["state"] in ledger_state.LIVE_STATES for item in state["queue"]):
        return "already_queued"
    time.sleep(LOOK_GAP_SECS)
    ledger.update(lambda current: {**current, "queue": [dict(item, state="waiting") if item["item"] == item_id else item
                                                        for item in current["queue"]]})
    return None


def remove_after_looking(ledger, item_id):
    target = next((item for item in ledger.snapshot()["queue"] if item["item"] == item_id), None)
    if target is None or target["state"] == "running":
        return "no_such_item" if target is None else "item_running"
    time.sleep(LOOK_GAP_SECS)
    ledger.update(lambda state: {**state, "queue": [item for item in state["queue"] if item["item"] != item_id]})
    return None


@pytest.mark.parametrize("scenario,stand_ins", [
    (identical_analyzes, {"enqueue": enqueue_after_looking}),
    (retry_against_analyze, {"enqueue": enqueue_after_looking, "retry_item": retry_after_looking}),
    (remove_against_start, {"remove_item": remove_after_looking})],
    ids=["identical-analyzes", "retry-against-analyze", "remove-against-start"])
def test_d9_falsifier_a_check_outside_the_lock_fails_the_round_checks(tmp_path, monkeypatch, scenario, stand_ins):
    """The proof that the three race tests can fail. The ledger calls are swapped for stand-ins that look, sleep 10 ms, then
    act, with no lock held across the two; the same scenario and round check as the real test must then raise
    AssertionError. (A barrier that breaks, or a thread that hangs, raises something else and fails this test.)"""
    for name, stand_in in stand_ins.items():
        monkeypatch.setattr(ledger_routes, name, stand_in)
    with pytest.raises(AssertionError):
        run_rounds(tmp_path, monkeypatch, scenario)
