"""The server's lifetime (docs/features/treko-ledger.spec.md sections 5.2, 5.3, 5.5; D55).

`shut_down` ends the children and the runner, `recover_interrupted` fixes the items a hard kill left `running`, and
`is_idle` is the watchdog's test. The item state names and `SHUTDOWN_WAIT_SECS` live here; `ledger_jobs` imports them
back, so this module never imports `ledger_jobs`.
"""

from ledger_failures import JobFailure, detail_of

SHUTDOWN_WAIT_SECS = 0.4  # how long shutdown waits for the runner to save how its job ended: about half of poll + 1 s

INTERRUPTED, RUNNING, WAITING = "interrupted", "running", "waiting"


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
