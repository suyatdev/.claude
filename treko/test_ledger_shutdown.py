"""Task 23 (docs/features/treko-ledger.spec.md, sections 4, 5.3, 5.4 steps 1 to 3, 5.6 writes 1, 5 and 6; decision D57): stop
cleanly, in process. Owns D6's in-process rows. The end-to-end rows, with a real server and a real SIGINT, are in
test_ledger_shutdown_server.py.

API ASSUMED (D57, quoted from the card; none of these three exist yet):
  ledger_state.Ledger(state=None, store_dir=None, write_ledger=None)
      `write_ledger(store_dir, state)` is called on every saved change. Left out, the module's own `write_ledger` is looked
      up at each save, so a test that patches `ledger_state.write_ledger` after building the Ledger still sees the save.
  ledger_jobs.shut_down(registry, runner)
      closes the registry, kills and reaps every registered group (the job's, a submit-time scan's), then waits at most
      ledger_jobs.SHUTDOWN_WAIT_SECS (0.4) for the runner to save how its job ended. Safe when the runner never started.
  JobRunner.run_next() and ledger_routes.accept_analysis / handle_op change as the card's "Changed" paragraph says.
Choices the card leaves open, each one named in the test that makes it: a killed analyzer's `detail.stage` is the one
`ledger_failures.stage_reached(<stages it reported>)` names (so `worktrees` before any report).

Every test counts saves through a writer passed in code, or looks at ledger.json and the fakes' own marker files, never at
the end state alone. `ledger_jobs` is imported at the top (it exists); the new names are touched inside each test, so each
test fails on its own while they are missing. FAKES: a scan and an analyzer that log every start (and pid) into the control
folder, and wait for a control file before going on. Only children a test's own registry started are ever killed. Each
test names the wrong shortcut it catches.
"""

import copy
import errno
import os
import subprocess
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
from test_ledger_lifetime import Bounded  # noqa: E402
from test_ledger_runner import (CONTROL_HELPERS, FAKE_ANALYZER, NEWER, OLDER, QUIET_SECS, fill, running,  # noqa: E402,F401
                                wait_until, world)  # `world` is a fixture

REAL_WRITE = ledger_state.write_ledger
ITEM, OTHER = "1111000000000023", "2222000000000023"
SLACK_SECS = 0.6  # on top of SHUTDOWN_WAIT_SECS: scheduler jitter
SLOW_SAVE_SECS = 0.15  # a save slower than a thread switch and much faster than SHUTDOWN_WAIT_SECS
GONE_SECS = 1.0  # how long a group may take to leave the process table after its reap
ANY = object()  # "the stage is one of the analyzer's four": the case does not pin which
CLOSED_REGISTRY_ANSWER = (500, "internal_error", "internal_error")  # D49, unchanged by task 23

SCAN = CONTROL_HELPERS + '''
json.load(sys.stdin)
with open(os.path.join(CTRL, "scan-starts"), "a") as handle:
    handle.write(str(os.getpid()) + "\\n")
if os.path.exists(os.path.join(CTRL, "scan-hold")):
    wait_for("scan-release")
code = read_json("scan-exit.json", 0)
if code:
    sys.exit(code)
print(json.dumps({"outcome": "ok", "families": read_json("families.json", []), "questions": [],
                  "missed": {"unreadable": 0, "depthLimit": 0, "symlinks": 0}}))
'''
START_MARK = 'open(os.path.join(CTRL, "starts-" + label), "a").write(str(os.getpid()) + "\\n")\n'
ANALYZER = FAKE_ANALYZER.replace("label = os.path.basename(root)\n", "label = os.path.basename(root)\n" + START_MARK, 1)
assert ANALYZER != FAKE_ANALYZER, "test_ledger_runner.FAKE_ANALYZER changed shape: the start marker has nowhere to go"
SLEEPER = "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(60)\n"


# ------------------------------------------------------------------------------------------------ helpers

class Saves:
    """The injected ledger writer: one entry per save ({item: state}), and `during(n, states)` runs inside save n."""

    def __init__(self, during=None):
        self.seen, self._during = [], during

    def __call__(self, store_dir, state):
        self.seen.append({item["item"]: item["state"] for item in state["queue"]})
        if self._during:
            self._during(len(self.seen), self.seen[-1])
        REAL_WRITE(store_dir, state)


class Spy:
    """Stands in for `ledger_merge.merge` and `store.emit_run`, so "no merge, no write" is a list that stays empty."""

    def __init__(self):
        self.merged, self.written = [], []

    def merge(self, request, parts, questions):
        self.merged.append(parts)
        return {}

    def emit_run(self, store_path, run):
        self.written.append(run)


class ClosesAtLaunch:
    """A registry whose `nth` launch closes the real one first, so that launch is refused (a shutdown landing then)."""

    def __init__(self, real, nth):
        self._real, self._nth, self.launches = real, nth, 0

    def __getattr__(self, name):
        return getattr(self._real, name)

    def launch(self, argv, **popen_kwargs):
        self.launches += 1
        if self.launches == self._nth:
            self._real.close()
        return self._real.launch(argv, **popen_kwargs)


class ClosesAfterFirstLook(ClosesAtLaunch):
    """`closed` reads False the first time and the real one closes behind it: a runner whose check cannot see the close."""

    def __init__(self, real):
        super().__init__(real, nth=0)
        self._looked = False

    @property
    def closed(self):
        if not self._looked:
            self._looked = True
            self._real.close()
            return False
        return True


class NeverClosed(ClosesAtLaunch):
    """A registry with no `closed` flag: it kills what it holds but refuses nothing, however late."""

    closed = False

    def close(self):
        pass


class Wakes:
    """The `config["runner"]` handle_op wants: it only counts the wakes."""

    def __init__(self):
        self.wakes = 0

    def wake(self):
        self.wakes += 1


def group_is_gone(pid, secs=GONE_SECS):
    """`os.killpg(pid, 0)` raises ProcessLookupError (macOS says EPERM for a group holding only a zombie: not gone yet)."""
    deadline = time.monotonic() + secs
    while True:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


@pytest.fixture
def lab(world):
    """The runner tests' `world`, with fakes that log every start, and the registry's real children killed at teardown."""
    fakes, ctrl_text = world.tmp_path / "fakes", repr(str(world.ctrl.folder))
    world.scan_program, world.analyzer_program = fakes / "pid_scan.py", fakes / "pid_analyzer.py"
    world.scan_program.write_text(fill(SCAN, CTRL=ctrl_text, WAIT="30"))
    world.analyzer_program.write_text(fill(ANALYZER, CTRL=ctrl_text, WAIT="30", STAGES=repr(["worktrees", "branches", "cards", "order"])))
    world.starts = lambda name: [int(n) for n in (world.ctrl.folder / name).read_text().split()] if world.ctrl.exists(name) else []
    return world


def counted(lab, during=None):
    """A ledger saving through a counting writer, in place of the world's; build it before queueing anything."""
    saves = Saves(during)
    lab.ledger = ledger_state.Ledger(store_dir=lab.store_dir, write_ledger=saves)
    return saves


def runner_of(lab):
    spy = Spy()
    return lab.runner(merge=spy.merge, emit_run=spy.emit_run), spy


def hold_alpha(lab, *more_labels):
    """Families alpha (and the others) with alpha's analyzer waiting before its first stage report."""
    lab.families("alpha", *more_labels)
    lab.ctrl.analyzer("alpha", gated=True)


def stop_by_registry(lab, runner):
    lab.registry.close()
    lab.registry.kill_all()


def stop_by_shut_down(lab, runner):
    ledger_jobs.shut_down(lab.registry, runner)


def assert_interrupted(lab, item_id, stage, repo, err=None):
    """The one exact ending: `interrupted` in memory and in ledger.json, `error` null, a five-key detail with nothing
    but the stage and repo filled in, and (given `err`) the log line D57 names."""
    memory, disk = lab.item(item_id)
    assert memory["state"] == disk["state"] == "interrupted", (memory, disk)
    assert memory["error"] is None and disk["error"] is None
    detail = dict(memory["detail"])
    if stage is ANY:
        assert detail["stage"] in ("worktrees", "branches", "cards", "order"), detail
        stage = detail["stage"]
    assert detail == {"stage": stage, "repo": repo, "exit": None, "timedOut": False, "errno": None}
    assert disk["detail"] == memory["detail"]
    assert [i["item"] for i in lab.ledger.snapshot()["queue"] if i["state"] == "running"] == []
    if err is not None:
        assert "server: job %s interrupted at %s" % (item_id, stage) in err.splitlines()


# ------------------------------------------------------------------ A. the check before step 1, and the put-back

def check_pass(lab, registry):
    """One runner pass over one waiting item with the registry closed: no write, nothing started, file bytes unchanged."""
    saves = counted(lab)
    lab.registry = registry
    lab.families("alpha")
    item = lab.queue(ITEM, OLDER)
    saves.seen.clear()
    lab.registry.close()
    before = (lab.store_dir / "ledger.json").read_bytes()
    assert lab.runner().run_next() is None
    assert saves.seen == [], "the runner wrote to ledger.json after the registry closed: %r" % (saves.seen,)
    assert (lab.store_dir / "ledger.json").read_bytes() == before
    assert lab.item(ITEM) == (item, item), "the waiting item changed"
    assert not lab.ctrl.exists("scan-starts"), "a scan was started with the registry closed"


def test_a_with_the_registry_closed_one_pass_makes_zero_writes_and_starts_nothing(lab):
    """D6, the check. Catches a runner without the check before step 1: its pass writes `running` and then the put-back
    (two writes), and the item and the file bytes still end exactly as they began, so only the count tells."""
    check_pass(lab, lab.registry)


def test_a_falsifier_a_registry_the_check_cannot_see_close_makes_the_pass_write(lab):
    """The same pass over a registry that closes just after the runner looks (a shutdown between the check and the write)
    must fail the assertions above: this is the proof they can fail, which no end-state comparison could give."""
    with pytest.raises(AssertionError):
        check_pass(lab, ClosesAfterFirstLook(lab.registry))


def test_a_the_put_back_is_exactly_two_writes_and_the_item_ends_waiting_with_last_job_end_set(lab, capsys):
    """D6, the put-back. The writer closes the registry while making write 1 (a shutdown between the check and the write).
    Catches a job that ends every refused launch `interrupted`, a put-back that changes more than `state` (its place in the
    queue, its error or detail), no `last_job_end`, a scan that started anyway, and a put-back that is not saved."""
    armed = []  # the writer closes the registry in the runner's first save, not in the seeding saves before it
    saves = counted(lab, during=lambda n, states: lab.registry.close() if armed and n == 1 else None)
    lab.families("alpha")
    item = lab.queue(ITEM, OLDER)
    behind = lab.queue(OTHER, NEWER, repo="other")
    saves.seen.clear()
    armed.append(True)
    runner = lab.runner()
    runner.run_next()
    assert saves.seen == [{ITEM: "running", OTHER: "waiting"}, {ITEM: "waiting", OTHER: "waiting"}], saves.seen
    assert lab.item(ITEM) == (item, item) and lab.item(OTHER) == (behind, behind)  # only `state` moved, and it moved back
    assert [i["item"] for i in lab.ledger.snapshot()["queue"]] == [ITEM, OTHER]
    assert runner.last_job_end is not None
    assert not lab.ctrl.exists("scan-starts") and runner.progress() is None
    assert "server: job %s waiting at start" % ITEM in capsys.readouterr().err.splitlines()


@pytest.mark.parametrize("nth,repo", [(2, "alpha"), (3, "beta")], ids=["first-family", "second-family"])
def test_a_a_later_refusal_ends_interrupted_never_waiting(lab, capsys, nth, repo):
    """D6, a later refusal. The scan succeeds and the registry closes before an analyzer launch (the first family's, or the
    second's after the first ran to its end). Catches a job that puts the item back on every refused launch (it would end
    `waiting`), a refused launch read as a failure, and a family refused at launch given any stage but `worktrees`."""
    lab.families("alpha", "beta")
    lab.registry = ClosesAtLaunch(lab.registry, nth)
    lab.queue(ITEM, OLDER)
    runner, spy = runner_of(lab)
    assert runner.run_next() == ITEM
    assert_interrupted(lab, ITEM, "worktrees", repo, capsys.readouterr().err)
    assert len(lab.starts("scan-starts")) == 1 and lab.starts("starts-beta") == []
    assert (spy.merged, spy.written) == ([], []) and not lab.store_path.exists()


# --------------------------------------------------------------------- B. a stop while a job runs (the closed state)

@pytest.mark.parametrize("stop", [stop_by_registry, stop_by_shut_down], ids=["close-and-kill", "shut_down"])
def test_d_the_second_family_never_starts_the_first_is_gone_and_the_item_is_interrupted(lab, capsys, stop):
    """D6, the closed state. Catches a registry with no `closed` flag (the second analyzer starts after the sweep), a
    first family read as `analysis_failed`, a second launch refused with an exception nothing catches (`internal_error`),
    and a first group left running."""
    hold_alpha(lab, "beta")
    lab.queue(ITEM, OLDER)
    runner, spy = runner_of(lab)
    with running(lab, runner) as job:
        wait_until(lambda: lab.starts("starts-alpha"), "the first analyzer to start")
        (alpha,) = lab.starts("starts-alpha")
        stop(lab, runner)
        assert job.result() == ITEM
    assert lab.starts("starts-beta") == [], "the second family's analyzer started after shutdown"
    assert group_is_gone(alpha)
    assert_interrupted(lab, ITEM, "worktrees", "alpha", capsys.readouterr().err)
    assert (spy.merged, spy.written) == ([], [])


def test_d_falsifier_a_registry_with_no_closed_flag_starts_the_second_family(lab):
    """The closed-state assertions must fail against a registry that kills but never refuses (D6's own falsifier)."""
    with pytest.raises(AssertionError):
        lab.registry = NeverClosed(lab.registry, nth=0)
        hold_alpha(lab, "beta")
        lab.queue(ITEM, OLDER)
        runner, _ = runner_of(lab)
        with running(lab, runner) as job:
            wait_until(lambda: lab.starts("starts-alpha"), "the first analyzer to start")
            lab.registry.kill_all()
            job.result()
        assert lab.starts("starts-beta") == [], "the second family's analyzer started after shutdown"


def test_e_an_item_waiting_behind_the_interrupted_job_stays_waiting_and_starts_nothing(lab):
    """D6, round 4. Driven through the runner's own thread, as the server does. Catches a runner that picks the next item
    up after the close (a saved `running`, even if it is put back, or a scan of its own) and one that interrupts it."""
    saves = counted(lab)
    hold_alpha(lab)
    lab.queue(ITEM, OLDER)
    waiting = lab.queue(OTHER, NEWER, repo="other")
    saves.seen.clear()
    runner, _ = runner_of(lab)
    runner.start()
    try:
        runner.wake()
        wait_until(lambda: lab.starts("starts-alpha"), "the first analyzer to start")
        stop_by_registry(lab, runner)
        wait_until(lambda: lab.item(ITEM)[0]["state"] == "interrupted", "the job to end interrupted")
        time.sleep(QUIET_SECS)  # long enough for a wrong runner to claim the next item
    finally:
        lab.ctrl.release_all()
    assert lab.item(OTHER) == (waiting, waiting)
    assert all(states[OTHER] == "waiting" for states in saves.seen), saves.seen
    assert len(lab.starts("scan-starts")) == 1 and len(lab.starts("starts-alpha")) == 1


# ------------------------------------------------------------------------------ C. the exact endings of a killed job

def test_f_a_scan_killed_by_shutdown_is_interrupted_at_the_scan_never_a_failed_scan(lab, capsys):
    """D6 / 5.4 step 2. The kill gives the scan a non-zero exit (-9). Catches a job that reads every non-zero scan exit as
    `scan_failed` (the item would end `failed`), a `scan_timeout`, and a stage or repo that is not `scan` and null."""
    lab.families("alpha")
    lab.ctrl.touch("scan-hold")
    lab.queue(ITEM, OLDER)
    runner, spy = runner_of(lab)
    with running(lab, runner) as job:
        wait_until(lambda: lab.starts("scan-starts"), "the scan to start")
        (scan,) = lab.starts("scan-starts")
        stop_by_registry(lab, runner)
        assert job.result() == ITEM
    assert group_is_gone(scan)
    assert_interrupted(lab, ITEM, "scan", None, capsys.readouterr().err)
    assert (spy.merged, spy.written) == ([], []) and lab.starts("starts-alpha") == []


@pytest.mark.parametrize("reports,stage", [(0, "worktrees"), (2, "cards")])
def test_f_a_killed_analyzer_is_interrupted_at_the_stage_it_reached_with_its_familys_label(lab, capsys, reports, stage):
    """D6 / 5.4 step 3. My call: the stage is `ledger_failures.stage_reached(reports)`, the one that was running, as a failed
    family's is. Catches `analysis_failed`, a stage left at `scan`, a null repo, and a detail that carries the kill's exit
    status (`exit` -9) or `timedOut`."""
    hold_alpha(lab)
    for number in range(1, reports + 1):
        lab.ctrl.go("alpha", number)
    lab.queue(ITEM, OLDER)
    runner, spy = runner_of(lab)
    with running(lab, runner) as job:
        wait_until(lambda: lab.starts("starts-alpha"), "the analyzer to start")
        wait_until(lambda: (seen := runner.progress()) and seen["done"] == 1 + reports, "the analyzer's reports")
        stop_by_registry(lab, runner)
        assert job.result() == ITEM
    assert_interrupted(lab, ITEM, stage, "alpha", capsys.readouterr().err)
    assert (spy.merged, spy.written) == ([], [])


@pytest.mark.parametrize("who,exit_code", [("scan", 0), ("scan", 3), ("analyzer", 0), ("analyzer", 7)])
def test_g_a_scan_or_analyzer_that_ends_after_the_close_is_interrupted_whatever_its_exit(lab, who, exit_code):
    """D57 call 2. Nothing is killed: the registry closes, then the child finishes on its own with a good result (exit 0) or
    a bad one. Catches a runner that trusts a clean exit (it would merge and write a run, and remove the item), one that
    reads a bad exit as `scan_failed` or a failed family, and any merge or write tried after the close."""
    lab.families("alpha")
    if who == "scan":
        lab.ctrl.touch("scan-hold")
        lab.ctrl.write_json("scan-exit.json", exit_code)
    else:
        lab.ctrl.analyzer("alpha", gated=True, **({"fail_after": 1, "exit": exit_code} if exit_code else {}))
    lab.queue(ITEM, OLDER)
    runner, spy = runner_of(lab)
    with running(lab, runner) as job:
        wait_until(lambda: lab.starts("scan-starts" if who == "scan" else "starts-alpha"), who + " to start")
        lab.registry.close()
        lab.ctrl.release_all()
        assert job.result() == ITEM
    assert_interrupted(lab, ITEM, "scan" if who == "scan" else ANY, None if who == "scan" else "alpha")
    assert (spy.merged, spy.written) == ([], []) and not lab.store_path.exists()


# ------------------------------------------------------------------------------------------------ D. shut_down

def test_h_the_wait_is_four_tenths_of_a_second():
    """D57. Catches a different bound: 0.4 s is what leaves about half a second inside poll + 1 s after serve_forever's poll."""
    assert ledger_jobs.SHUTDOWN_WAIT_SECS == 0.4


@pytest.mark.parametrize("pre_closed", [False, True], ids=["open", "already-closed"])
@pytest.mark.parametrize("with_child", [False, True], ids=["no-child", "child"])
def test_h_shut_down_closes_the_registry_kills_the_group_and_is_safe_with_a_runner_never_started(lab, with_child, pre_closed):
    """Catches a shut_down that needs a started runner thread, one that leaves the registry open, one that kills nothing
    (the child's group would survive), and one that cannot be called after `registry.close()` (task 24 does exactly that)."""
    pidfile = lab.tmp_path / "sleeper.pid"
    if with_child:
        lab.registry.launch([sys.executable, "-c", SLEEPER, str(pidfile)], stdin=subprocess.DEVNULL)
        wait_until(lambda: pidfile.exists() and pidfile.read_text(), "the child to start")
    if pre_closed:
        lab.registry.close()
    runner = lab.runner()
    Bounded(lambda: ledger_jobs.shut_down(lab.registry, runner)).result(5)
    assert lab.registry.closed and lab.registry.children() == frozenset()
    if with_child:
        assert group_is_gone(int(pidfile.read_text()))


def test_h_shut_down_kills_the_jobs_group_and_a_submit_time_scan_together_and_the_request_gets_no_answer(lab):
    """D6 / 5.3: both at once, the job's analyzer and a scan some request thread started. Catches a sweep that kills only
    one kind, and an `accept_analysis` that answers (it must return None: the server is exiting)."""
    hold_alpha(lab)
    lab.queue(ITEM, OLDER)
    runner, _ = runner_of(lab)
    request = {"directory": lab.directory, "repo": "", "branch": "", "worktree": ""}
    with running(lab, runner) as job:
        wait_until(lambda: lab.starts("starts-alpha"), "the first analyzer to start")
        lab.ctrl.touch("scan-hold")  # from here on a scan holds: the request's
        submit = Bounded(lambda: ledger_routes.accept_analysis(lab.ledger, lab.registry, 60, request, program=str(lab.scan_program)))
        wait_until(lambda: len(lab.starts("scan-starts")) == 2, "the request's scan to start")
        (analyzer,), (_, request_scan) = lab.starts("starts-alpha"), lab.starts("scan-starts")
        Bounded(lambda: ledger_jobs.shut_down(lab.registry, runner)).result(5)
        assert job.result() == ITEM and submit.result(5) is None
    assert group_is_gone(analyzer) and group_is_gone(request_scan)
    assert [i["state"] for i in lab.ledger.snapshot()["queue"]] == ["interrupted"]


def test_h_shut_down_waits_for_the_runner_to_save_how_its_job_ended(lab):
    """D57. The save of `interrupted` takes longer than a thread switch, so a shut_down that returns after the kill (without
    waiting) comes back while ledger.json still says `running`. Catches that, and a wait longer than the bound."""
    counted(lab, during=lambda n, states: time.sleep(SLOW_SAVE_SECS) if "interrupted" in states.values() else None)
    hold_alpha(lab)
    lab.queue(ITEM, OLDER)
    runner, _ = runner_of(lab)
    with running(lab, runner) as job:
        wait_until(lambda: lab.starts("starts-alpha"), "the first analyzer to start")
        started = time.monotonic()
        Bounded(lambda: ledger_jobs.shut_down(lab.registry, runner)).result(5)
        took = time.monotonic() - started
        # read the file, not `lab.item`: its snapshot takes the ledger lock, which the slow save holds, and would wait for it
        assert [i["state"] for i in lab.disk()["queue"]] == ["interrupted"], "shut_down returned before the runner saved"
        job.result()
    assert took < ledger_jobs.SHUTDOWN_WAIT_SECS + SLACK_SECS


def test_h_shut_down_returns_inside_its_bound_when_the_runner_cannot_save(lab):
    """D57 call 7 and 8. A wedged save (the writer blocks on the save of `interrupted`). Catches a shut_down that waits for
    the runner without a bound, which would hold the server past poll + 1 s."""
    release = threading.Event()
    counted(lab, during=lambda n, states: release.wait(10) if "interrupted" in states.values() else None)
    hold_alpha(lab)
    lab.queue(ITEM, OLDER)
    runner, _ = runner_of(lab)
    try:
        with running(lab, runner):
            wait_until(lambda: lab.starts("starts-alpha"), "the first analyzer to start")
            (alpha,) = lab.starts("starts-alpha")
            started = time.monotonic()
            Bounded(lambda: ledger_jobs.shut_down(lab.registry, runner)).result(5)
            took = time.monotonic() - started
            release.set()
    finally:
        release.set()
    assert took < ledger_jobs.SHUTDOWN_WAIT_SECS + SLACK_SECS and group_is_gone(alpha)


# ------------------------------------------------- E. a request whose scan the close ended (ledger_routes, no socket)

@pytest.mark.parametrize("killed", [True, False], ids=["killed", "finished-after-close"])
@pytest.mark.parametrize("call", ["accept_analysis", "analyze", "reanalyze"])
def test_a_request_whose_scan_ended_after_the_close_gets_no_answer_queues_nothing_and_writes_nothing(lab, call, killed):
    """D6 / 5.3, D57 call 5. A good scan result that arrives after the close must not be queued either. Catches a route that
    answers the killed scan as `scan_failed` (a 500), one that queues the item because the finished scan looked fine, and a
    wake of a runner that is going."""
    saves = counted(lab)
    lab.families("alpha")
    request = {"directory": lab.directory, "repo": "", "branch": "", "worktree": ""}
    run = ledger_state.run_id(lab.directory, "", "", "")
    lab.ledger.update(lambda state: dict(state, requests={run: request}))
    saves.seen.clear()
    lab.ctrl.touch("scan-hold")
    wakes, program = Wakes(), str(lab.scan_program)
    config = {"ledger": lab.ledger, "registry": lab.registry, "scan_secs": 60, "runner": wakes, "scan_program": program}
    calls = {"accept_analysis": lambda: ledger_routes.accept_analysis(lab.ledger, lab.registry, 60, request, program=program),
             "analyze": lambda: ledger_routes.handle_op("analyze", {"directory": lab.directory}, config),
             "reanalyze": lambda: ledger_routes.handle_op("reanalyze", {"run": run}, config)}
    request_thread = Bounded(calls[call])
    wait_until(lambda: lab.starts("scan-starts"), "the request's scan to start")
    lab.registry.close()
    if killed:
        lab.registry.kill_all()
    else:
        lab.ctrl.touch("scan-release")
    assert request_thread.result(10) is None
    assert lab.ledger.snapshot()["queue"] == [] and saves.seen == [] and wakes.wakes == 0


def test_a_launch_refused_by_an_already_closed_registry_still_answers_500_internal_error(lab):
    """D57 call 5, unchanged by task 23 (D49). Catches a None answer widened to every refusal: only a scan that RAN and was
    ended by the close gets no answer. A guard: it passes before and after."""
    lab.registry.close()
    request = {"directory": lab.directory, "repo": "", "branch": "", "worktree": ""}
    answer = ledger_routes.accept_analysis(lab.ledger, lab.registry, 60, request, program=str(lab.scan_program))
    assert answer == CLOSED_REGISTRY_ANSWER and lab.ledger.snapshot()["queue"] == []


def test_the_handler_sends_no_status_line_and_writes_no_audit_line_when_handle_op_answers_none(monkeypatch):
    """D57 call 5, server.py's half. Catches a handler that indexes the answer (TypeError, a crashed request thread whose
    traceback only sometimes shows), one that answers anyway, and one that audits a request nobody answered."""
    import server
    sent = []
    monkeypatch.setattr(server.ledger_routes, "check_ledger_post", lambda headers, rfile, config: ("analyze", {}, None))
    monkeypatch.setattr(server.ledger_routes, "handle_op", lambda op, fields, config: None)
    monkeypatch.setattr(server, "audit", lambda *args, **kwargs: sent.append("audit"))
    stub = SimpleNamespace(headers={}, rfile=None, config={}, _fail=lambda *a, **k: sent.append("fail"),
                           _respond=lambda *a, **k: sent.append("respond"))
    assert server.ControlHandler._handle_ledger(stub) is None and sent == []


# ------------------------------------------------------------------------------- F. the injectable ledger writer

def a_request(directory="/work/a"):
    return {"directory": directory, "repo": "", "branch": "", "worktree": ""}


def test_i_a_writer_passed_in_code_is_called_with_the_store_folder_and_the_new_state_once_per_change(tmp_path):
    """D57. Catches a writer never called, one called twice per change, one handed the wrong arguments, and the module's
    own writer still being called as well (the file would then exist)."""
    calls = []
    ledger = ledger_state.Ledger(store_dir=tmp_path, write_ledger=lambda folder, state: calls.append((folder, copy.deepcopy(state))))
    ledger_state.enqueue(ledger, a_request())
    assert len(calls) == 1 and calls[0][0] == tmp_path and calls[0][1] == ledger.snapshot()
    ledger_state.enqueue(ledger, a_request("/work/b"))
    assert len(calls) == 2 and len(calls[1][1]["queue"]) == 2
    assert not (tmp_path / ledger_state.LEDGER_FILE).exists()


def test_i_left_out_the_modules_own_writer_is_looked_up_at_each_save(tmp_path, monkeypatch):
    """D57. Existing tests patch `ledger_state.write_ledger` (test_ledger_edits.py, test_ledger_accept.py). Catches a default
    bound in the signature, which would make those patches see nothing. The patch lands AFTER the Ledger is built."""
    ledger, seen = ledger_state.Ledger(store_dir=tmp_path), []
    monkeypatch.setattr(ledger_state, "write_ledger", lambda folder, state: seen.append(folder))
    ledger_state.enqueue(ledger, a_request())
    assert seen == [tmp_path]


def test_i_a_writer_passed_in_code_wins_over_a_patched_module_function(tmp_path, monkeypatch):
    """D57. Catches a Ledger that consults the module's function first."""
    patched, passed = [], []
    monkeypatch.setattr(ledger_state, "write_ledger", lambda folder, state: patched.append(folder))
    ledger = ledger_state.Ledger(store_dir=tmp_path, write_ledger=lambda folder, state: passed.append(folder))
    ledger_state.enqueue(ledger, a_request())
    assert (patched, passed) == ([], [tmp_path])


def test_i_a_writer_that_fails_changes_nothing_and_its_error_gets_out(tmp_path):
    """D57 (task 26 passes one that fails). Catches a state replaced before the save, and an error swallowed."""
    def refuse(folder, state):
        raise ledger_state.LedgerWriteError(errno.errorcode[errno.EACCES])

    ledger = ledger_state.Ledger(store_dir=tmp_path, write_ledger=refuse)
    before = ledger.snapshot()
    with pytest.raises(ledger_state.LedgerWriteError):
        ledger_state.enqueue(ledger, a_request())
    assert ledger.snapshot() == before
