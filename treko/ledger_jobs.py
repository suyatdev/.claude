"""Start every scan and analyzer one safe way (docs/features/treko-ledger.spec.md sections 2 default 3, 4, 5.4).

Five parts, all in the standard library:
  * `build_child_env(base)`: the environment every child gets. It reads only the base it is given, never the
    process environment, so the one place that reads the real environment is the server's `main()`.
  * `ChildRegistry`: the set of running children, under its own lock (never the ledger lock). Its one `launch`
    checks `closed`, starts the child in a process group of its own with `env=` the builder's output, and
    registers it, all before the lock is released. Once closed, a launch starts nothing.
  * `kill_process_group` and the bounded reap (`REAP_WAIT_SECS`): a reap that expires writes the reap-timeout
    line and leaves the process registered, so shutdown's sweep kills its group again.
  * `run_scan`: the scan launcher. The request goes in as JSON on stdin, the bound is passed in, and at the
    bound the whole process group is killed.
  * `JobRunner`: one job at a time, section 5.4 steps 1 to 6, on a thread of its own, and the in-memory stage
    record the status route reads (section 6.2).

The builder is the only protection a child gets, so every process this package starts goes through `launch`.
The first four parts live in `ledger_children.py` and are imported back below under the same names. The server's
lifetime (`shut_down`, `recover_interrupted`, `is_idle`) lives in `ledger_lifetime.py` and is imported back the same way.
"""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import ledger_state
import store
from ledger_state import LedgerWriteError
from ledger_children import (REAP_WAIT_SECS, SCAN_OK, SCAN_TIMEOUT, _close_streams, _stderr_line, kill_process_group,
                             run_scan)
from ledger_children import ChildRegistry, RegistryClosed, ScanResult, build_child_env  # noqa: F401 - re-exported: tests and routes reach these through ledger_jobs
from ledger_failures import (FIRST_ANALYZER_STAGE, LAUNCH_FAILED, MERGE_FAILED, MERGE_STAGE, SCAN_STAGE,
                             STORE_WRITE_FAILED, WRITE_STAGE, JobFailure, analysis_failure, detail_of,
                             failure_from_error, internal_failure, job_failure_line, stage_reached, start_not_recorded)
from ledger_lifetime import INTERRUPTED, WAITING
from ledger_lifetime import RUNNING, SHUTDOWN_WAIT_SECS, is_idle, recover_interrupted, shut_down  # noqa: F401 - re-exported: tests and the server reach these through ledger_jobs

ANALYZE_PROGRAM = Path(__file__).resolve().with_name("analyze.py")

# Sections 5.4 and 6.2: a job over N families has 4N + 3 stages (the scan, 4 per family, the merge, the write).
RUN_KEYS = frozenset({"id", "name", "dir", "analyzedAt", "features", "waves", "constraints", "branches", "graph",
                      "kanban", "questions"})  # ADR 0023's schema; test_analyze.py pins the same set
STAGE_LABELS = ("reading worktrees", "reading branches", "reading cards", "deriving merge order")  # section 6.1
MERGE_LABEL, WRITE_LABEL = "merging the runs", "writing the store"
PROGRESS_PREFIX = "treko-progress "
SCAN_FAILED = "scan_failed"


# ------------------------------------------------------------------------------------------ the job runner

class Stopped(Exception):
    """Shutdown ended the job at `stage` (in family `repo`, when an analyzer was the one), `at_start` when the registry
    refused its very first launch, the scan, so nothing of it ever ran."""

    def __init__(self, stage, repo=None, at_start=False):
        super().__init__("stopped")
        self.stage, self.repo, self.at_start = stage, repo, at_start


def _scan_error(result):
    """(error code or None, the scan's object or None) for a finished scan process."""
    if result.code != SCAN_OK:
        return result.code, None
    try:
        scan = json.loads(result.stdout)
        outcome = scan["outcome"]
        scan["families"], scan["questions"]
    except (ValueError, KeyError, TypeError):
        return SCAN_FAILED, None
    if result.returncode != 0:
        return SCAN_FAILED, None
    return (None if outcome == SCAN_OK else outcome), scan


def _read_run(stdout):
    """The analyzer's run, or None when stdout is not a JSON object holding every run key."""
    try:
        run = json.loads(stdout)
    except ValueError:
        return None
    return run if isinstance(run, dict) and RUN_KEYS <= set(run) else None


class JobRunner:
    """Runs the oldest waiting item, one at a time (section 5.4). `report(stage)` receives each analyzer
    `treko-progress <stage>` line; the default moves the stage record on. `progress()` is that record: None when
    nothing runs, else {"done", "total" (None until the scan ends), "label"}. `last_job_end` is `time.monotonic()`
    at the last job end, the clock the idle watchdog uses. `scan_program` and `analyze_program` swap the scripts;
    `merge(request, parts, questions)` and `emit_run(store_path, run)` swap `ledger_merge.merge` and `store.emit_run`."""

    def __init__(self, ledger, registry, store_path, analyze_secs, scan_secs, report=None, scan_program=None,
                 analyze_program=None, merge=None, emit_run=None):
        self._ledger, self._registry, self._store_path = ledger, registry, store_path
        self._analyze_secs, self._scan_secs = analyze_secs, scan_secs
        self._scan_program = scan_program
        self._analyze_program = str(ANALYZE_PROGRAM if analyze_program is None else analyze_program)
        self._merge, self._emit_run = merge, emit_run
        self.report = report if report is not None else self._record
        self.last_job_end = None
        self._lock = threading.Lock()  # guards the stage record and last_job_end; never held across a call out
        self._stage = None
        self._labels = []  # the families' labels, known once the scan has ended
        self._last_stage = None  # the last stage the running job reached; the catch-all records it (job thread only)
        self._paused = False  # set by a failed claim (write 1) or by the loop when an exception escapes outside any item
        self._wake = threading.Event()
        self._idle = threading.Event()  # set while no job is between its claim and its ending; `shut_down` waits on it
        self._idle.set()
        ledger.on_saved = self._resume  # a plain attribute: any later good save ends a pause (section 5.6 write 1)

    def wait_idle(self, secs):
        """Wait at most `secs` for the job in hand to end; True when none is (the runner may never have started)."""
        return self._idle.wait(secs)

    # ------------------------------------------------------------------------------ stage record (section 6.2)

    def progress(self):
        with self._lock:
            return None if self._stage is None else dict(self._stage)

    def _label_for(self, done):
        """The stage now running: the one after `done - 1` finished ones, which the fixed order names."""
        finished, count = done - 1, len(self._labels)
        if finished >= 4 * count:
            return MERGE_LABEL if finished == 4 * count else WRITE_LABEL
        index, stage = divmod(finished, len(STAGE_LABELS))
        who = self._labels[index] if count == 1 else "%s (%d of %d)" % (self._labels[index], index + 1, count)
        return "%s: %s" % (who, STAGE_LABELS[stage])

    def _set_done(self, done):
        with self._lock:
            self._stage = {"done": done, "total": 4 * len(self._labels) + 3, "label": self._label_for(done)}

    def _record(self, stage):
        """The default report handler: one more stage is done, whatever its name."""
        with self._lock:
            if self._stage is None:
                return
            done = min(self._stage["done"] + 1, 4 * len(self._labels) + 1)  # a stray line cannot pass the families
            self._stage = {"done": done, "total": self._stage["total"], "label": self._label_for(done)}

    # ------------------------------------------------------------------------------------------- the thread

    def start(self):
        threading.Thread(target=self._loop, name="treko-job-runner", daemon=True).start()

    def wake(self):
        self._wake.set()

    def paused(self):
        return self._paused

    def _resume(self):
        """Called by the ledger, inside its lock, after every saved change: a paused runner starts again."""
        if self._paused:
            self._paused = False
            self.wake()

    def _loop(self):
        while self._wake.wait():
            self._wake.clear()  # before the work, so a wake that arrives during a job is not lost
            if self._registry.closed:
                return
            if self._paused:
                continue
            try:
                while self.run_next() is not None:
                    pass
            except Exception as error:  # noqa: BLE001 - outside any item: log and stop, so a loop that keeps raising cannot spin
                _stderr_line("server: runner error %s" % type(error).__name__)
                self._paused = True

    # ----------------------------------------------------------------------------------------------- one job

    def run_next(self):
        """Section 5.4, steps 1 to 6, for the oldest waiting item; its id, or None when none ran. Nothing is claimed
        once the registry is closed (the server is stopping, section 5.3), and none while the runner is paused."""
        if self._registry.closed or self._paused:
            return None
        self._idle.clear()
        try:
            return self._run_next()
        finally:
            self._idle.set()

    def _run_next(self):
        item, start_failure = self._claim()
        if item is None:
            return None
        item_id = item["item"]
        if start_failure is not None:  # write 1 failed: nothing started, memory already says failed and the runner is paused
            _stderr_line(job_failure_line(item_id, start_failure))
            self._ended()
            return item_id
        self._last_stage = None
        try:
            request = item["request"]
            with self._lock:
                self._labels = []
                self._stage = {"done": 0, "total": None,
                               "label": "scanning " + ledger_state.run_dir(request["directory"])}
            self._run_job(item_id, request)
        except Stopped as stop:
            self._stop(item_id, stop)
        except JobFailure as failure:
            self._settle(item_id, failure.code, detail_of(failure))
            _stderr_line(job_failure_line(item_id, failure))
        except Exception as error:  # noqa: BLE001 - section 5.4's catch-all; KeyboardInterrupt and SystemExit are not Exceptions
            failure = internal_failure(error, self._last_stage)
            self._settle(item_id, failure.code, detail_of(failure))
            _stderr_line(job_failure_line(item_id, failure))
        return item_id

    def _run_job(self, item_id, request):
        """Steps 2 to 6 of section 5.4. Raises JobFailure for each way the job can fail, so the item is settled once."""
        self._last_stage = SCAN_STAGE
        try:
            result = run_scan(self._registry, request, self._scan_secs, label="job " + item_id,
                              program=self._scan_program)
        except RegistryClosed as error:
            raise Stopped(SCAN_STAGE, at_start=True) from error
        except OSError as error:
            raise failure_from_error(LAUNCH_FAILED, SCAN_STAGE, error) from error
        if self._registry.closed:  # killed, or finished on its own after the close: either way nothing of it is used
            raise Stopped(SCAN_STAGE)
        error, scan = _scan_error(result)
        if error is not None:
            raise JobFailure(error, SCAN_STAGE, exit=result.returncode if error == SCAN_FAILED else None,
                             timed_out=error == SCAN_TIMEOUT)
        families = scan["families"]
        self._labels = [family["label"] for family in families]
        self._set_done(1)
        parts = []
        for number, family in enumerate(families):
            if self._registry.closed:
                raise Stopped(FIRST_ANALYZER_STAGE, family["label"])
            parts.append(self._analyze(number, family, "job " + item_id))
        if all("run" not in part for part in parts):
            raise analysis_failure(parts)
        self._last_stage = MERGE_STAGE
        merge = self._merge
        if merge is None:
            import ledger_merge  # late: it imports analyze, and the server must start without importing the analyzer
            merge = ledger_merge.merge
        try:
            run = merge(request, parts, scan["questions"])
        except Exception as error:  # noqa: BLE001 - step 4: any exception the merge raises is merge_failed
            raise JobFailure(MERGE_FAILED, MERGE_STAGE, cause=type(error).__name__) from error
        self._set_done(4 * len(parts) + 2)
        self._last_stage = WRITE_STAGE
        try:
            (self._emit_run or store.emit_run)(self._store_path, run)
        except Exception as error:  # noqa: BLE001 - step 5: whatever the write raises is store_write_failed
            raise failure_from_error(STORE_WRITE_FAILED, WRITE_STAGE, error) from error
        self._settle(item_id, None)

    def _claim(self):
        """Mark the oldest waiting item `running` (saved to ledger.json before this returns): (a copy, None), or
        (None, None) when nothing was claimed. When the save fails (write 1) memory marks the item `failed`, the runner
        pauses, and the result is (a copy, the failure) so the caller ends the job without starting it."""
        claimed, failures = [], []

        def change(state):
            waiting = [item for item in state["queue"] if item["state"] == "waiting"]
            if waiting:
                oldest = min(waiting, key=lambda item: item["queuedAt"])
                oldest["state"] = "running"
                claimed.append(dict(oldest))
            return state

        def start_failed(state, error):
            if not claimed:  # a remove took the item between the snapshot and the save: nothing to fail
                return state
            failures.append(start_not_recorded(error))
            for item in state["queue"]:
                if item["item"] == claimed[0]["item"]:
                    item.update(state="failed", error=failures[0].code, detail=detail_of(failures[0]))
            self._paused = True  # inside the ledger's lock, so a good save from a request cannot slip in before the pause
            return state

        if any(item["state"] == "waiting" for item in self._ledger.snapshot()["queue"]):
            try:
                self._ledger.update(change, on_failure=start_failed)  # the choice is made inside the change, so it cannot go stale
            except LedgerWriteError:  # `write_ledger` has already written its stderr line
                return (claimed[0], failures[0]) if failures else (None, None)
        return (claimed[0], None) if claimed else (None, None)

    def _ended(self, change=None):
        """Every job end goes through here: save `change` (when there is one), then record the end. A failed save is
        ignored on purpose: the job has already happened, so memory takes `change` anyway and the file catches up at
        the next good save; the LedgerWriteError carries nothing the stderr line did not."""
        if change is not None:
            try:
                self._ledger.update(change, on_failure=lambda state, error: state)
            except LedgerWriteError:
                pass
        with self._lock:
            self.last_job_end = time.monotonic()
            self._stage = None

    def _settle(self, item_id, error, detail=None):
        """The job's last ledger write: the item leaves the queue (`error` None) or fails with `error` and `detail`."""
        def change(state):
            if error is None:
                runs = [item["run"] for item in state["queue"] if item["item"] == item_id]
                state["hidden"] = [run for run in state["hidden"] if run not in runs]  # a good analysis shows its run again
                state["queue"] = [item for item in state["queue"] if item["item"] != item_id]
            for item in state["queue"]:
                if item["item"] == item_id:
                    item.update(state="failed", error=error, detail=detail)
            return state

        self._ended(change)

    def _stop(self, item_id, stop):
        """Shutdown ended the job: back to `waiting` when its scan never launched, else `interrupted` (section 5.4)."""
        def change(state):
            for item in state["queue"]:
                if item["item"] != item_id:
                    continue
                if stop.at_start:
                    item["state"] = WAITING
                else:
                    item.update(state=INTERRUPTED, detail=detail_of(JobFailure(INTERRUPTED, stop.stage, repo=stop.repo)))
            return state

        self._ended(change)
        _stderr_line("server: job %s %s" % (item_id, "waiting at start" if stop.at_start else "interrupted at " + stop.stage))

    def _analyze(self, number, family, label):
        """One family's part for `ledger_merge.merge`: its run, or the failure the run gets a question for."""
        argv = [sys.executable, self._analyze_program, family["root"], "--progress"]
        for card in family["cards"]:
            argv += ["--card", card]
        try:
            proc = self._registry.launch(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        except RegistryClosed as error:
            raise Stopped(FIRST_ANALYZER_STAGE, family["label"]) from error
        except OSError as error:  # not a family failure (OQ-2): it says nothing about the repository
            raise failure_from_error(LAUNCH_FAILED, FIRST_ANALYZER_STAGE, error, repo=family["label"]) from error
        out, last, expired = [], "", threading.Event()  # `last`: the final stderr line that is not progress
        reported = 0  # the stages this analyzer reported finished

        def expire():
            expired.set()
            kill_process_group(proc)

        drain = threading.Thread(target=lambda: out.append(proc.stdout.read()), daemon=True)
        timer = threading.Timer(self._analyze_secs, expire)
        timer.daemon = True
        try:
            drain.start()
            timer.start()
            for line in proc.stderr:
                line = line.rstrip("\n")
                if line.startswith(PROGRESS_PREFIX):
                    reported += 1
                    self._last_stage = line[len(PROGRESS_PREFIX):].strip()  # before the handler, so a raising one still counts
                    self.report(self._last_stage)
                elif line.strip():
                    last = line
            timer.cancel()
            drain.join()
            if expired.is_set():
                self._registry.kill_and_reap(proc, label)  # killed at its limit: the registry's bounded wait, one line
            else:
                try:
                    proc.wait(timeout=REAP_WAIT_SECS)
                    self._registry.release(proc)
                except subprocess.TimeoutExpired:
                    expired.set()  # it closed its output but did not exit: the same as running past the bound
                    self._registry.kill_and_reap(proc, label)
        except BaseException:
            timer.cancel()
            self._registry.kill_and_reap(proc, label)  # an interrupt must not leave it running
            raise
        finally:
            _close_streams(proc)
        if self._registry.closed:  # killed, or finished on its own after the close: its exit status says nothing
            raise Stopped(stage_reached(reported), family["label"])
        self._set_done(1 + 4 * (number + 1))  # the stages a failed family never reported count as done
        part = {"root": family["root"], "label": family["label"], "questions": family["questions"]}
        run = None if expired.is_set() or proc.returncode != 0 else _read_run(out[0] if out else "")
        if run is not None:
            return dict(part, run=run)
        return dict(part, failure={"exit": proc.returncode, "timedOut": expired.is_set(), "stderr": last,
                                   "stage": stage_reached(reported)})
