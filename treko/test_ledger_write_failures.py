"""Task 26 (docs/features/treko-ledger.spec.md section 5.6, section 3.6; decisions D10, D57, D60): what happens when
`ledger.json` cannot be saved. Owns D10's six runner-side writes; the request-side write is task 18's and is touched
here only for the one row D60 names (a retry whose own save fails leaves the runner paused).

The numbered saves, as `Ledger.update` makes them:
  write 1  `_claim`, waiting -> running            write 4  startup recovery, running -> interrupted (`open_ledger`)
  write 2  `_settle`, success: the item leaves     write 5  `_stop`, shutdown mid-job: running -> interrupted
  write 3  `_settle`, failure: running -> failed   write 6  `_stop` at start: running -> waiting (put back)

API ASSUMED (D60; none of it exists today, so each name is looked up INSIDE the test that needs it):
  ledger_lifetime.open_ledger(store_dir, write_ledger=None) -> (lock_file, ledger)
      takes the store lock, loads, runs `recover_interrupted`; when that save fails it releases the lock and raises
      `LedgerStartupError` naming the ledger file's path and the errno (the spec fixes no further wording).
  JobRunner.run_next() on a failed claim: returns the item's id, never raises; the item is `failed` in memory with
      `ledger_write_failed` and a `detail` whose stage is "start"; the runner pauses; `paused()` is True; any later
      saved change (`Ledger.on_saved`) un-pauses it and wakes it; while paused `run_next()` returns None.
  Literal strings only otherwise: "ledger_write_failed", "start", and the stderr lines of section 3.6.

HOW A SAVE IS MADE TO FAIL. `FailingSaves` is passed as `Ledger(write_ledger=...)` (D57). It counts calls from the
moment it is armed, and on a numbered call it runs the REAL `ledger_state.write_ledger` with `os.replace` raising, the
mechanism of test_ledger_lifetime.py:207-221, so the real stderr line, the real temp-file cleanup and the real
unchanged file all happen. Every other call passes straight through to the real writer.

Every failing-save row checks the three things section 5.6 promises of any failed save: exactly one
`server: ledger write failed: <errno>` line and no `runner error` line; the file's bytes are what they were just before
the failed save; no `.ledger-*.tmp` is left behind. Every `last_job_end` check runs on the made-up clock
(`end_clock`), never the real one. Each test names the wrong implementation it catches.
"""

import errno
import json
import os
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_state  # noqa: E402
import server_harness as harness  # noqa: E402
from test_ledger_catchall import FAMILY_WITHOUT_LABEL  # noqa: E402
from test_ledger_failures import SCAN_EXITS_ONE, runner_with, write_program  # noqa: E402
from test_ledger_lifetime import (  # noqa: E402
    DETAIL_UNKNOWN, END, IDLE_SECS, LONG_AGO, Bounded, doc_of, end_clock, make_item,  # noqa: F401  (`end_clock` is a fixture)
)
from test_ledger_runner import NEWER, OLDER, STAGES, jobs, wait_until, world  # noqa: E402,F401  (`world` is a fixture)
from test_ledger_store import assert_ledger_abort  # noqa: E402

WRITE_FAILED = "server: ledger write failed: %s"
SECS = 8  # how long a test waits for a thread to do what it should; a red run costs this much per wait
START_DETAIL = {"stage": "start", "repo": None, "exit": None, "timedOut": False, "errno": "ENOSPC"}
PUT_BACK_LINE = "server: job %s waiting at start"

# Appended to the tree copy's `ledger_state.py` by the end-to-end row: every `os.replace` onto `ledger.json` fails.
NO_SPACE_ON_LEDGER = '''

_real_replace = os.replace


def _no_space_on_ledger(source, target, *args, **kwargs):
    if os.path.basename(str(target)) == LEDGER_FILE:
        raise OSError(errno.ENOSPC, "No space left on device")
    return _real_replace(source, target, *args, **kwargs)


os.replace = _no_space_on_ledger
'''


# ------------------------------------------------------------------------------------------------ helpers

class FailingSaves:
    """A `write_ledger` that fails the numbered calls it was armed for and passes every other call to the real one.

    `arm(2)` makes the second call from now fail; `hooks={1: f}` runs `f()` just before the first call from now (a
    shutdown that lands during the claim, say). Unarmed, it is the real writer, so seeding saves are unaffected.
    `bytes_before_failure` is ledger.json as it stood just before the failing call: what a failed save must leave."""

    def __init__(self, failure=None):
        self.failure = failure or OSError(errno.ENOSPC, "No space left on device")
        self.calls, self.fail_on, self.hooks, self.bytes_before_failure = 0, set(), {}, None

    def arm(self, *numbers, hooks=None):
        self.calls, self.fail_on, self.hooks = 0, set(numbers), dict(hooks or {})

    def __call__(self, store_dir, state):
        self.calls += 1
        if self.calls in self.hooks:
            self.hooks[self.calls]()
        if self.calls not in self.fail_on:
            ledger_state.write_ledger(store_dir, state)
            return
        self.bytes_before_failure = (Path(store_dir) / ledger_state.LEDGER_FILE).read_bytes()

        def refuse(*args, **kwargs):
            raise self.failure

        with mock.patch.object(os, "replace", refuse):
            ledger_state.write_ledger(store_dir, state)  # raises LedgerWriteError, after its stderr line and cleanup


def failing_world(world):
    """The world's ledger rebuilt over a `FailingSaves` (before any item is queued, so the runner is built over it)."""
    writer = FailingSaves()
    world.ledger = ledger_state.Ledger(store_dir=world.store_dir, write_ledger=writer)
    return writer


def two_waiting(world, writer, arm_for):
    """Families, an older item A and a newer item B (another run), then the writer armed. Returns (A, B)."""
    world.families("alpha")
    first = world.queue("2626000000000001", OLDER)
    second = world.queue("2626000000000002", NEWER, repo="alpha")
    writer.arm(*arm_for)
    return first, second


def file_bytes(world):
    return (world.store_dir / ledger_state.LEDGER_FILE).read_bytes()


def assert_one_failed_save(world, writer, err, name="ENOSPC"):
    """Section 5.6's promise of any failed save: one stderr line naming the errno, no runner error, the file as it was,
    no temp file."""
    lines = err.splitlines()
    assert [line for line in lines if line.startswith("server: ledger write failed")] == [WRITE_FAILED % name], lines
    assert not [line for line in lines if "runner error" in line], lines
    assert writer.bytes_before_failure is not None, "the numbered save never happened"
    assert file_bytes(world) == writer.bytes_before_failure, "the failed save changed ledger.json"
    assert list(world.store_dir.glob(".ledger-*.tmp")) == [], "a temp file was left behind"


def job_lines(err, item_id):
    return [line for line in err.splitlines() if line.startswith("server: job %s " % item_id)]


def assert_restart_marks_interrupted(world, item_id):
    """What ledger.json says is `running`, so a restart's write 4 makes it `interrupted` with no stage or repo."""
    import ledger_lifetime
    fresh = ledger_state.Ledger(state=ledger_state.load_ledger(world.store_dir), store_dir=world.store_dir)
    assert ledger_lifetime.recover_interrupted(fresh) == [item_id]
    (entry,) = [item for item in fresh.snapshot()["queue"] if item["item"] == item_id]
    assert entry["state"] == "interrupted" and entry["detail"] == DETAIL_UNKNOWN, entry


def states(world):
    return [item["state"] for item in world.ledger.snapshot()["queue"]]


# -------------------------------------------------------------- write 1: the claim, and the pause that follows

@pytest.mark.parametrize("failure,name,errno_name", [
    (OSError(errno.ENOSPC, "No space left on device"), "ENOSPC", "ENOSPC"),
    (RuntimeError("not an OS error"), "UNEXPECTED", None),
], ids=["enospc", "unexpected"])
def test_d10_write_1_a_failed_claim_starts_nothing_fails_the_item_in_memory_and_leaves_the_file_waiting(
        world, end_clock, capsys, failure, name, errno_name):
    """D10 write 1. Catches a runner that lets the LedgerWriteError escape `run_next`, one that starts the scan anyway
    and records it later, an item left `waiting` or `running` in memory, a wrong code or a `detail` stage other than
    "start", a detail errno guessed as ENOSPC for an error that had none (`UNEXPECTED` must give null), a changed file,
    no job line, and a job end that is not recorded (`last_job_end` None)."""
    writer = failing_world(world)
    writer.failure = failure
    item, later = two_waiting(world, writer, [1])
    runner = world.runner()
    assert Bounded(runner.run_next).result() == item["item"]
    memory, disk = world.item(item["item"])
    assert (memory["state"], memory["error"]) == ("failed", "ledger_write_failed"), memory
    assert memory["detail"] == dict(START_DETAIL, errno=errno_name)
    assert {k: v for k, v in memory.items() if k not in ("state", "error", "detail")} == \
           {k: v for k, v in item.items() if k not in ("state", "error", "detail")}, "the failed item lost a field"
    assert disk == item and disk["state"] == "waiting", "ledger.json must still say waiting"
    assert world.item(later["item"]) == (later, later)
    assert world.ctrl.scan_requests() == [] and not world.ctrl.exists("scan-started"), "a scan was started"
    assert runner.last_job_end == END and runner.progress() is None
    err = capsys.readouterr().err
    assert_one_failed_save(world, writer, err, name)
    lines = job_lines(err, item["item"])
    assert len(lines) == 1 and re.fullmatch(r"server: job %s ledger_write_failed( \S+)? at start" % item["item"], lines[0]), lines
    if errno_name:
        assert lines == ["server: job %s ledger_write_failed ENOSPC at start" % item["item"]]


def test_d10_write_1_pauses_the_runner_so_a_waiting_item_behind_it_does_not_start(world, end_clock):
    """D10 write 1, the pause. Catches a runner that goes on to the next waiting item after a failed claim (a disk that
    cannot be written would then fail every item in turn), one whose `paused()` stays False, a `run_next` that returns
    an id while paused, and a paused runner that still tries a save or starts a scan."""
    writer = failing_world(world)
    item, later = two_waiting(world, writer, [1])
    runner = world.runner()
    assert runner.paused() is False
    assert Bounded(runner.run_next).result() == item["item"]
    assert runner.paused() is True
    assert Bounded(runner.run_next).result() is None and Bounded(runner.run_next).result() is None
    assert writer.calls == 1, "a paused runner tried another save"
    assert world.item(later["item"]) == (later, later) and world.ctrl.scan_requests() == []


def test_d10_write_1_a_paused_runner_does_not_keep_the_server_awake(world, end_clock):
    """D10 / section 5.5: after write 1 fails "the server can still go idle". Catches a runner that is not paused (the
    waiting item behind it then reads as work for ever, so a full disk keeps the server alive) and a job end that is not
    recorded (the period would count from the last request alone and the server would exit under a job's end)."""
    writer = failing_world(world)
    item, later = two_waiting(world, writer, [1])
    runner = world.runner()
    assert Bounded(runner.run_next).result() == item["item"]
    queue = world.ledger.snapshot()["queue"]
    assert [i["state"] for i in queue] == ["failed", "waiting"]
    idle = lambda after: jobs().is_idle(queue, runner.paused(), LONG_AGO, runner.last_job_end, END + after, IDLE_SECS)
    assert idle(IDLE_SECS - 0.5) is False and idle(IDLE_SECS) is True


@pytest.mark.parametrize("op", ["retry", "remove"])
def test_d10_write_1_any_later_good_save_unpauses_the_runner_and_wakes_it(world, op):
    """D10 write 1, un-pausing (D60: any later good save). Driven on the runner's real thread, calling the ledger
    functions directly so no route's own wake is involved. A retry of the failed item runs it (and then the one behind
    it); a remove of it lets the one behind it run. Catches a pause nothing ends, one ended without a wake (the thread
    sits until a restart: this fails on a timeout), a retry that does not run the item, and a remove that runs nothing."""
    writer = failing_world(world)
    item, later = two_waiting(world, writer, [1])
    runner = world.runner()
    assert Bounded(runner.run_next).result() == item["item"] and runner.paused() is True
    runner.start()  # parked until a wake; nothing has woken it
    if op == "retry":
        assert ledger_state.retry_item(world.ledger, item["item"]) is None
        expected_runs = [item, later]
    else:
        assert ledger_state.remove_item(world.ledger, item["item"]) is None
        expected_runs = [later]
    wait_until(lambda: all(world.item(i["item"]) == (None, None) for i in expected_runs), "the runner to run what it should", SECS)
    assert world.item(item["item"]) == (None, None) and world.item(later["item"]) == (None, None)
    assert all(world.stored_run(i["run"]) is not None for i in expected_runs), "an item was removed without its run stored"
    assert runner.paused() is False


def test_d10_write_1_a_retry_whose_own_save_fails_answers_500_changes_nothing_and_stays_paused(world, capsys):
    """D10 write 1 and D60: only a save that WORKED un-pauses. Catches an un-pause on the attempt rather than on the
    saved change, a state or file changed by the failed retry, a wrong answer, and a runner left paused after a retry
    that did work. Through `ledger_routes.handle_op`, which already answers 500 and is not re-tested otherwise."""
    import ledger_routes
    writer = failing_world(world)
    item, later = two_waiting(world, writer, [1])
    runner = world.runner()
    assert Bounded(runner.run_next).result() == item["item"] and runner.paused() is True
    capsys.readouterr()
    config = {"ledger": world.ledger, "runner": runner, "registry": world.registry, "scan_secs": 1, "store_dir": world.store_dir}
    memory_before, bytes_before = world.ledger.snapshot(), file_bytes(world)
    writer.arm(1)
    answer = ledger_routes.handle_op("retry", {"item": item["item"]}, config)
    assert answer[0] == 500 and answer[1] == "ledger_write_failed", answer
    assert world.ledger.snapshot() == memory_before and file_bytes(world) == bytes_before
    assert runner.paused() is True and Bounded(runner.run_next).result() is None
    assert world.item(later["item"]) == (later, later) and world.ctrl.scan_requests() == []
    assert_one_failed_save(world, writer, capsys.readouterr().err)
    writer.arm()
    assert ledger_routes.handle_op("retry", {"item": item["item"]}, config) == (200, {"ok": True, "op": "retry"})
    assert runner.paused() is False


# ---------------------------------------------------------------------------- write 2: the success end

def test_d10_write_2_memory_records_the_success_while_the_file_keeps_running(world, end_clock, capsys):
    """D10 write 2. Catches an item left in the in-memory queue after a job that stored its run (Retry would then run it
    twice), one marked failed or `internal_error` because the save raised, a runner that pauses, a lost job end, a
    LedgerWriteError escaping `run_next`, and a restart that does not find the `running` item to interrupt."""
    writer = failing_world(world)
    item, later = two_waiting(world, writer, [2])
    runner = world.runner()
    assert Bounded(runner.run_next).result() == item["item"]
    memory, disk = world.item(item["item"])
    assert memory is None, "memory must record the success"
    assert disk == dict(item, state="running"), "the file keeps `running` until a later save works"
    assert world.stored_run(item["run"]) is not None
    assert runner.paused() is False and runner.last_job_end == END and runner.progress() is None
    err = capsys.readouterr().err
    assert_one_failed_save(world, writer, err)
    assert "internal_error" not in err, err
    assert [i["item"] for i in world.ledger.snapshot()["queue"]] == [later["item"]]
    assert_restart_marks_interrupted(world, item["item"])


# ---------------------------------------------------------------------------- write 3: the failure end

@pytest.mark.parametrize("code,program", [("scan_failed", SCAN_EXITS_ONE), ("internal_error", FAMILY_WITHOUT_LABEL)],
                         ids=["scan_failed", "internal_error"])
def test_d10_write_3_memory_records_the_failure_the_job_line_is_written_and_the_next_item_runs(
        world, end_clock, capsys, code, program):
    """D10 write 3, for a failure code and for the catch-all. Catches an item left `running` in memory (busy would never
    clear), a failure whose code or detail is lost, a job line skipped because the settle raised, an escape from
    `run_next` (the runner loop would log `runner error` and stop), no job end, a runner that pauses, and a next waiting
    item that is never claimed. The file keeps `running`, so a restart interrupts it."""
    writer = failing_world(world)
    item, later = two_waiting(world, writer, [2])
    runner = runner_with(world, write_program(world, "scan.py", program))
    assert Bounded(runner.run_next).result() == item["item"]
    memory, disk = world.item(item["item"])
    assert (memory["state"], memory["error"]) == ("failed", code) and memory["detail"]["stage"] == "scan", memory
    assert disk == dict(item, state="running")
    assert "running" not in states(world), "an item is still running in memory"
    assert runner.paused() is False and runner.last_job_end == END
    err = capsys.readouterr().err
    assert_one_failed_save(world, writer, err)
    lines = job_lines(err, item["item"])
    assert len(lines) == 1 and re.fullmatch(r"server: job %s %s( \w+)? at scan" % (item["item"], code), lines[0]), lines
    assert_restart_marks_interrupted(world, item["item"])
    assert Bounded(runner.run_next).result() == later["item"], "the next waiting item was not claimed"
    after, on_disk = world.item(later["item"])
    assert (after["state"], after["error"]) == ("failed", code) == (on_disk["state"], on_disk["error"])


# ------------------------------------------------------------------- write 4: startup recovery, `open_ledger`

def seeded_store(tmp_path, items):
    store_dir = tmp_path / "store"
    ledger_state.write_ledger(store_dir, doc_of(items))
    return store_dir


def test_d10_write_4_a_failed_recovery_save_releases_the_lock_and_raises_naming_the_file_and_the_errno(tmp_path, capsys):
    """D10 write 4. Catches an `open_ledger` that lets the bare LedgerWriteError out (the server's handler turns only
    LedgerStartupError into exit 2, so a traceback and exit 1), a message without the file's path or without the errno
    name, a lock still held after the failure (a second server, or the next try, would then be refused as "another Treko
    server"), a recovery that starts anyway on an unrecorded state, and a changed file."""
    import ledger_lifetime
    store_dir = seeded_store(tmp_path, [make_item("1111111111111111", "running"), make_item("2222222222222222", "waiting")])
    before = (store_dir / ledger_state.LEDGER_FILE).read_bytes()
    writer = FailingSaves()
    writer.arm(1)
    with pytest.raises(ledger_state.LedgerStartupError) as caught:
        ledger_lifetime.open_ledger(store_dir, write_ledger=writer)
    message = str(caught.value)
    assert str(store_dir / ledger_state.LEDGER_FILE) in message and "ENOSPC" in message, message
    assert (store_dir / ledger_state.LEDGER_FILE).read_bytes() == before and list(store_dir.glob(".ledger-*.tmp")) == []
    taken = ledger_state.acquire_store_lock(store_dir)  # still inside `caught`'s traceback: only an explicit release frees it
    taken.close()
    assert [line for line in capsys.readouterr().err.splitlines() if "ledger write failed" in line] == [WRITE_FAILED % "ENOSPC"]


def test_d10_write_4_open_ledger_takes_the_lock_recovers_and_saves_through_the_writer_it_is_given(tmp_path):
    """The success path of `open_ledger` (a guard row: it must not change what startup does today). Catches a function
    that returns no lock (the server would run unlocked), one that does not run the recovery or does not save it, one that
    ignores the injected writer (write 4 could then never be made to fail), and a lock that is not held by the returned
    file. Also pins that nothing is written when nothing was running."""
    import ledger_lifetime
    store_dir = seeded_store(tmp_path, [make_item("1111111111111111", "running"), make_item("2222222222222222", "waiting")])
    writer = FailingSaves()
    lock_file, ledger = ledger_lifetime.open_ledger(store_dir, write_ledger=writer)
    assert [item["state"] for item in ledger.snapshot()["queue"]] == ["interrupted", "waiting"]
    assert ledger_state.load_ledger(store_dir) == ledger.snapshot() and writer.calls == 1
    with pytest.raises(ledger_state.LedgerStartupError, match="another Treko server"):
        ledger_state.acquire_store_lock(store_dir)
    lock_file.close()
    ledger_state.acquire_store_lock(store_dir).close()
    quiet = tmp_path / "quiet"
    quiet.mkdir()
    untouched = FailingSaves()
    lock_file, empty = ledger_lifetime.open_ledger(quiet, write_ledger=untouched)
    lock_file.close()
    assert empty.snapshot()["queue"] == [] and untouched.calls == 0 and not (quiet / ledger_state.LEDGER_FILE).exists()


def test_d10_write_4_a_server_whose_recovery_cannot_be_saved_exits_2_naming_the_file_and_the_errno(tmp_path, launcher):
    """D10 write 4, end to end: the real `server.py` from a tree copy whose `ledger_state` fails every save onto
    `ledger.json` with ENOSPC (appended to the copy; the real tree is never touched), over a store holding a `running`
    item. Catches `recover_interrupted` left outside `main()`'s handler (a traceback and exit 1), a server that serves
    anyway, a message that names neither the path nor ENOSPC, and a changed file."""
    tree = harness.build_tree(tmp_path).resolve()
    with open(str(tree / "ledger_state.py"), "a", encoding="utf-8") as copy:
        copy.write(NO_SPACE_ON_LEDGER)
    path = tree / ledger_state.LEDGER_FILE
    path.write_text(json.dumps(doc_of([make_item("1111111111111111", "running")])))
    before = path.read_bytes()
    srv = launcher(tree=tree, wait=False)
    assert_ledger_abort(srv, str(path), "ENOSPC")
    assert "Traceback" not in srv.stderr, srv.stderr
    assert path.read_bytes() == before and list(tree.glob(".ledger-*.tmp")) == []


# ----------------------------------------------------------------------------- writes 5 and 6: `_stop`

def test_d10_write_5_a_failed_interrupt_save_does_not_raise_and_memory_records_the_interruption(world, end_clock, capsys):
    """D10 write 5 (a shutdown mid-job). Catches a LedgerWriteError out of `run_next` (shutdown would then see a dead
    runner thread and wait out its whole bound), an item left `running` in memory, an interruption without its detail
    (stage and the repo the analyzer was on), no `interrupted at <stage>` line, no job end, a runner that pauses, and a
    runner that never reports itself idle (`wait_idle` is what shutdown waits on). The file keeps `running`."""
    writer = failing_world(world)
    world.families("alpha")
    item = world.queue("2626000000000005", OLDER)
    writer.arm(2)
    runner = world.runner(report=lambda stage: world.registry.close())  # a shutdown landing on the analyzer's first report
    assert Bounded(runner.run_next).result() == item["item"]
    memory, disk = world.item(item["item"])
    assert (memory["state"], memory["error"]) == ("interrupted", None), memory
    assert memory["detail"]["stage"] in STAGES and memory["detail"]["repo"] == "alpha", memory["detail"]
    assert (memory["detail"]["exit"], memory["detail"]["timedOut"], memory["detail"]["errno"]) == (None, False, None)
    assert disk == dict(item, state="running")
    assert runner.paused() is False and runner.last_job_end == END and runner.wait_idle(0) is True
    err = capsys.readouterr().err
    assert_one_failed_save(world, writer, err)
    assert [re.fullmatch(r"server: job %s interrupted at (\w+)" % item["item"], line) is not None
            for line in job_lines(err, item["item"])] == [True]
    assert_restart_marks_interrupted(world, item["item"])


def test_d10_write_6_a_failed_put_back_save_puts_the_item_back_in_memory_and_the_file_keeps_running(world, end_clock, capsys):
    """D10 write 6 (the registry closed before the scan could launch). Catches a LedgerWriteError out of `run_next`, an
    item left `running` in memory (it could neither run again nor be retried), an item turned `interrupted` or `failed`
    instead of `waiting`, a scan started anyway, no `waiting at start` line, no job end, and a runner that pauses (only
    write 1 does). The file keeps `running`, so a restart makes the item `interrupted`."""
    writer = failing_world(world)
    world.families("alpha")
    item = world.queue("2626000000000006", OLDER)
    writer.arm(2, hooks={1: world.registry.close})  # the close lands during the claim's save, which works
    runner = world.runner()
    assert Bounded(runner.run_next).result() == item["item"]
    memory, disk = world.item(item["item"])
    assert memory == item, "memory must have the item back as it was queued: waiting, no error, no detail"
    assert disk == dict(item, state="running")
    assert world.ctrl.scan_requests() == [] and not world.ctrl.exists("scan-started"), "a scan was started"
    assert runner.paused() is False and runner.last_job_end == END
    err = capsys.readouterr().err
    assert_one_failed_save(world, writer, err)
    assert job_lines(err, item["item"]) == [PUT_BACK_LINE % item["item"]]
    assert_restart_marks_interrupted(world, item["item"])
