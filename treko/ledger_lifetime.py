"""The server's lifetime (docs/features/treko-ledger.spec.md sections 5.2, 5.3, 5.5; D55).

`open_ledger` locks, loads and recovers the ledger at startup, `shut_down` ends the children and the runner,
`recover_interrupted` fixes the items a hard kill left `running`, and `is_idle` is the watchdog's test. The item state
names and `SHUTDOWN_WAIT_SECS` live here; `ledger_jobs` imports them back, so this module never imports `ledger_jobs`.
"""

from pathlib import Path

from ledger_failures import JobFailure, detail_of
from ledger_state import (LEDGER_FILE, Ledger, LedgerStartupError, LedgerWriteError, acquire_store_lock,
                          load_ledger)

SHUTDOWN_WAIT_SECS = 0.4  # how long shutdown waits for the runner to save how its job ended: about half of poll + 1 s

INTERRUPTED, RUNNING, WAITING = "interrupted", "running", "waiting"


def open_ledger(store_dir, write_ledger=None):
    """Startup, section 5.6 write 4: take the store lock, load the ledger and recover it; `(lock_file, ledger)`. The lock
    lives as long as `lock_file`, so the caller keeps it. A failed recovery save raises LedgerStartupError naming the
    file and the errno, so the server aborts as it does for a corrupt file; any failure releases the lock first."""
    lock_file = acquire_store_lock(store_dir)
    try:
        ledger = Ledger(state=load_ledger(store_dir), store_dir=store_dir, write_ledger=write_ledger)
        recover_interrupted(ledger)
    except LedgerWriteError as error:
        lock_file.close()
        raise LedgerStartupError("cannot write ledger file %s: %s" % (Path(store_dir) / LEDGER_FILE, error)) from None
    except LedgerStartupError:
        lock_file.close()
        raise
    return lock_file, ledger


def shut_down(registry, runner):
    """Section 5.3: close the registry, kill and reap every registered group (the job's and any submit-time scan's), then
    wait a bounded time for the runner to save how its job ended. Safe with a runner that never started and a closed registry."""
    registry.close()
    registry.kill_all()
    runner.wait_idle(SHUTDOWN_WAIT_SECS)


def recover_interrupted(ledger):
    """Startup, after the lock: every `running` item was cut off by a hard kill, so it becomes `interrupted` with no
    stage or repo known (section 5.2), saved in one write (section 5.6 write 4). Returns the ids it changed. It
    writes nothing when nothing was running, and a failed write raises LedgerWriteError with the state unchanged."""
    changed = []

    def change(state):
        for item in state["queue"]:
            if item["state"] == RUNNING:
                item.update(state=INTERRUPTED, detail=detail_of(JobFailure(INTERRUPTED, None)))
                changed.append(item["item"])
        return state

    if any(item["state"] == RUNNING for item in ledger.snapshot()["queue"]):
        ledger.update(change)  # the choice is made inside the change, so it cannot go stale
    return changed


def is_idle(queue, paused, last_request, last_job_end, now, idle_secs):
    """Section 5.5: the server may exit when no job is running, none is waiting for a runner that is going, and
    `idle_secs` have passed since the later of the last request and the last job end (None: no job has ended)."""
    for item in queue:
        if item["state"] == RUNNING or (item["state"] == WAITING and not paused):
            return False
    last_activity = last_request if last_job_end is None else max(last_request, last_job_end)
    return now - last_activity >= idle_secs
