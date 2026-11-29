"""Task 23, end to end (docs/features/treko-ledger.spec.md, sections 4, 5.3, 5.4; decision D57): a real `server.py` stops on a
real SIGINT, or when its parent dies, with a real fake scan or analyzer running as its child. The in-process rows, which count
saves through an injected writer, are in test_ledger_shutdown.py.

Only SIGINT and parent death are sent: SIGTERM and SIGHUP stay hard kills until task 24 (B3), so a test that sent them would
pass or fail for that task's reason. No new name is needed here: these rows fail today on behaviour (the server returns from
`main()` without touching its children, so a scan or analyzer outlives it and the item stays `running`).

FAKES, dropped into the harness's private tree copy: a scan whose behaviour the request's `branch` names (`scan-hold` sleeps,
`job` reports one family, anything else answers `no_repository`), and an analyzer that records its pid and sleeps. Both log
into a control folder; "gone" is `os.killpg(<pid the fake wrote>, 0)` raising ProcessLookupError. Jobs are seeded into
ledger.json so that no submit-time scan runs unless the test sends one. SIGINT is inherited as `ignore` when pytest itself
runs with it ignored, and a server then would never see it, so `signal.default_int_handler` is set around each launch.
Every server and every pid a fake wrote is killed at teardown. Each test names the wrong shortcut it catches.
"""

import http.client
import json
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_state  # noqa: E402
import server_harness as harness  # noqa: E402
from test_ledger_lifetime import doc_of, item_in, make_item, read_doc, wait_for_file  # noqa: E402
from test_ledger_shutdown import group_is_gone  # noqa: E402
from test_server_lifetime import SHUTDOWN_SLACK_SECS  # noqa: E402

POLL_SECS = 1  # TREKO_POLL_SECS
EXIT_BOUND_SECS = POLL_SECS + 1 + SHUTDOWN_SLACK_SECS  # the spec's poll + 1 s, plus the slack the lifetime tests allow
WAIT_SECS = 20  # the longest a test waits for a state the server should reach
ITEM, OTHER = "1111111111111111", "2222222222222222"
OLDER, NEWER = "2026-11-03T09:00:00Z", "2026-11-03T10:00:00Z"
TOKEN = "X-Tracker-Token"
INTERRUPTED_AT_WORKTREES = {"stage": "worktrees", "repo": "alpha", "exit": None, "timedOut": False, "errno": None}

FAKE_SCAN = '''import json, os, sys, time
CTRL = __CTRL__
request = json.load(sys.stdin)
mode = request["branch"]
with open(os.path.join(CTRL, "scan-calls"), "a") as handle:
    handle.write("%s %d\\n" % (mode, os.getpid()))
empty = {"outcome": "ok", "families": [], "questions": [], "missed": {}}
if mode == "scan-hold":
    time.sleep(120)
elif mode == "job":
    family = {"root": request["directory"], "label": "alpha", "cards": [], "questions": []}
    print(json.dumps(dict(empty, families=[family])))
else:
    print(json.dumps(dict(empty, outcome="no_repository")))
'''
FAKE_ANALYZER = '''import os, time
with open(os.path.join(__CTRL__, "analyzer-pids"), "a") as handle:
    handle.write("%d\\n" % os.getpid())
time.sleep(120)
'''
PARENT = '''
import json, os, subprocess, sys, time
cfg = json.loads(sys.argv[1])
handle = open(cfg["stderr"], "ab", buffering=0)
proc = subprocess.Popen(cfg["argv"], stdout=subprocess.DEVNULL, stderr=handle, env=cfg["env"], cwd=cfg["cwd"])
open(cfg["pidfile"], "w").write(str(proc.pid))
deadline = time.time() + 60
while time.time() < deadline and not os.path.exists(cfg["die"]):
    time.sleep(0.05)
os._exit(0)
'''


# ------------------------------------------------------------------------------------------------ helpers

@contextmanager
def sigint_default():
    """A child started inside this inherits SIGINT as default, whatever pytest's own disposition is."""
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


@pytest.fixture
def lab(tmp_path):
    """A harness tree with the fakes dropped in; every server it starts and every pid a fake wrote is killed at teardown."""
    tree = harness.build_tree(tmp_path)
    ctrl, proj = tmp_path / "ctrl", tmp_path / "proj"
    ctrl.mkdir()
    proj.mkdir()
    (tree / "ledger_scan.py").write_text(FAKE_SCAN.replace("__CTRL__", repr(str(ctrl))))
    (tree / "analyze.py").write_text(FAKE_ANALYZER.replace("__CTRL__", repr(str(ctrl))))
    box = SimpleNamespace(tmp=tmp_path, tree=tree, ctrl=ctrl, proj=str(proj.resolve()), servers=[], orphans=[])

    def start(**kwargs):
        with sigint_default():
            box.servers.append(harness.launch(tmp_path, tree=tree, overrides={"TREKO_POLL_SECS": str(POLL_SECS)}, **kwargs))
        return box.servers[-1]

    def lines(name):
        path = ctrl / name
        return [line.split() for line in path.read_text().splitlines()] if path.exists() else []

    box.start, box.lines = start, lines
    box.scan_pids = lambda: [int(row[1]) for row in lines("scan-calls")]
    box.analyzer_pids = lambda: [int(row[0]) for row in lines("analyzer-pids")]
    yield box
    for srv in box.servers:
        srv.stop()
    for pid in box.scan_pids() + box.analyzer_pids():
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    for pid in box.orphans:  # a server whose parent was ended by the test: no handle on it but the pid
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def seed(lab, *modes):
    """ledger.json holding one waiting item per mode (the request's `branch` names the fake scan's behaviour), oldest first."""
    items = []
    for number, mode in enumerate(modes):
        item = make_item((ITEM, OTHER)[number], "waiting", (OLDER, NEWER)[number],
                         request={"directory": lab.proj, "repo": "", "branch": mode, "worktree": ""})
        item["run"] = ledger_state.run_id(lab.proj, "", mode, "")
        items.append(item)
    (lab.tree / ledger_state.LEDGER_FILE).write_text(json.dumps(doc_of(items)))


def wait_for_lines(lab, srv, name, what, count=1):
    deadline = time.monotonic() + WAIT_SECS
    while time.monotonic() < deadline:
        if len(lab.lines(name)) >= count:
            return
        assert srv.proc.poll() is None, "the server exited while %s:\n%s" % (what, srv.stderr)
        time.sleep(0.05)
    pytest.fail("never happened within %d s: %s\nserver stderr:\n%s" % (WAIT_SECS, what, srv.stderr))


def interrupt(srv):
    """SIGINT to the server alone; (exit status, seconds to exit). The bound itself is the caller's assertion."""
    started = time.monotonic()
    srv.proc.send_signal(signal.SIGINT)
    code = srv.wait_for_exit(timeout=EXIT_BOUND_SECS + WAIT_SECS)
    assert code is not None, "the server was still running %d s after SIGINT:\n%s" % (EXIT_BOUND_SECS + WAIT_SECS, srv.stderr)
    return code, time.monotonic() - started


def assert_interrupted_at(srv, item_id, stage, repo):
    """ledger.json holds the item `interrupted`, `error` null, a detail with only the stage and repo filled in, and stderr
    carries the one line D57 names."""
    item = item_in(read_doc(srv.tree), item_id)
    assert (item["state"], item["error"]) == ("interrupted", None), item
    assert item["detail"] == {"stage": stage, "repo": repo, "exit": None, "timedOut": False, "errno": None}
    assert "server: job %s interrupted at %s" % (item_id, stage) in srv.stderr.splitlines()


class Poster(threading.Thread):
    """One `analyze` request, its outcome kept: ("status", n) for any answer, ("error", exception) for none."""

    def __init__(self, srv, directory, branch):
        super().__init__(daemon=True)
        self.srv, self.body, self.answer = srv, json.dumps({"op": "analyze", "directory": directory, "branch": branch}), None

    def run(self):
        try:
            headers = {"Content-Type": "application/json", TOKEN: self.srv.token}
            self.answer = ("status", self.srv.request("POST", "/ledger", headers=headers, body=self.body, timeout=WAIT_SECS).status)
        except Exception as error:  # noqa: BLE001 - kept for the test thread to look at
            self.answer = ("error", error)


# ----------------------------------------------------------------------------------------------------- the rows

def test_j_a_job_time_scan_killed_by_sigint_is_gone_and_the_item_is_interrupted_at_the_scan_never_failed(lab):
    """D6. A seeded item whose scan sleeps, then SIGINT. Catches a shutdown that kills nothing (the scan, in its own process
    group, outlives the server), a scan read as `scan_failed` or `scan_timeout` (the item would be `failed`), a runner that
    never saves (the item stays `running`), and an exit past the bound."""
    seed(lab, "scan-hold")
    srv = lab.start()
    wait_for_lines(lab, srv, "scan-calls", "the job's scan to start")
    (scan,) = lab.scan_pids()
    code, took = interrupt(srv)
    assert (code, took <= EXIT_BOUND_SECS) == (0, True), (code, took, srv.stderr)
    assert group_is_gone(scan), "the scan's process group outlived the server"
    assert_interrupted_at(srv, ITEM, "scan", None)


def test_k_a_submit_time_scan_is_killed_the_client_gets_no_status_line_and_nothing_is_queued_or_audited(lab):
    """D6, round 2. An `analyze` request whose scan hangs when SIGINT lands. Catches a scan left running, an answer sent for
    the killed scan (a 500 `scan_failed`), an item queued, and an audit line written for a request nobody answered. The
    last three can pass today, as the process is gone before it answers: the dead group is what is red."""
    srv = lab.start()
    poster = Poster(srv, lab.proj, "scan-hold")
    poster.start()
    wait_for_lines(lab, srv, "scan-calls", "the request's scan to start")
    (scan,) = lab.scan_pids()
    code, took = interrupt(srv)
    poster.join(WAIT_SECS)
    assert (code, took <= EXIT_BOUND_SECS) == (0, True), (code, took, srv.stderr)
    assert group_is_gone(scan), "the submit-time scan's process group outlived the server"
    kind, outcome = poster.answer
    assert kind == "error" and isinstance(outcome, (ConnectionError, http.client.BadStatusLine)), poster.answer
    assert (read_doc(srv.tree) or {"queue": []})["queue"] == []
    assert srv.audit(id="analyze") == [] and "Traceback" not in srv.stderr


def test_l_a_running_analyzer_is_killed_and_the_item_is_interrupted_inside_the_exit_bound(lab):
    """D6, 5.3. Catches an analyzer left running, an item left `running` (nothing saved how the job ended), a job read as
    `analysis_failed`, a detail without the stage reached and the family's label, and an exit status other than 0."""
    seed(lab, "job")
    srv = lab.start()
    wait_for_lines(lab, srv, "analyzer-pids", "the analyzer to start")
    (analyzer,) = lab.analyzer_pids()
    code, took = interrupt(srv)
    assert (code, took <= EXIT_BOUND_SECS) == (0, True), (code, took, srv.stderr)
    assert group_is_gone(analyzer), "the analyzer's process group outlived the server"
    assert_interrupted_at(srv, ITEM, "worktrees", "alpha")


def test_m_the_same_when_the_servers_parent_dies(lab):
    """D6, 5.3, old criterion 14. The parent (a stand-in for the terminal's shell) is ended by the test, once the analyzer
    runs; the watchdog takes the same path as SIGINT. Catches a parent-death exit that skips the kill and the save, and an
    exit past poll + 1 s. The exit status cannot be read (the parent was its reader), so the server's pid vanishing is."""
    seed(lab, "job")
    port, pidfile, die = harness.free_port(), lab.tmp / "server.pid", lab.tmp / "parent.die"
    env = harness.server_env(lab.tmp, lab.tree, harness.install_fake_cmux(lab.tmp), lab.tmp / "cmux-calls.jsonl",
                             overrides={"TREKO_PORT": str(port), "TREKO_POLL_SECS": str(POLL_SECS)})
    config = {"argv": [sys.executable, str(lab.tree / "server.py"), "--repo", str(harness.REPO_ROOT)], "env": env,
              "cwd": str(lab.tmp), "stderr": str(lab.tmp / "orphan-stderr.log"), "pidfile": str(pidfile), "die": str(die)}
    parent = subprocess.Popen([sys.executable, "-c", PARENT, json.dumps(config)])
    try:
        deadline = time.monotonic() + WAIT_SECS
        while time.monotonic() < deadline and not lab.analyzer_pids():
            time.sleep(0.05)
        assert lab.analyzer_pids(), "the analyzer never started:\n" + (lab.tmp / "orphan-stderr.log").read_text()
        server_pid = int(pidfile.read_text())
        lab.orphans.append(server_pid)
        die.write_text("")
        parent.wait(10)
    finally:
        parent.kill()
        parent.wait(10)
    parent_gone = time.monotonic()
    (analyzer,) = lab.analyzer_pids()
    assert harness.port_free(port, EXIT_BOUND_SECS), "the port was still held %.1f s after the parent ended" % (
        time.monotonic() - parent_gone)
    assert group_is_gone(analyzer), "the analyzer's process group outlived the server"
    stderr = (lab.tmp / "orphan-stderr.log").read_text()
    assert "parent session ended; exiting" in stderr
    item = item_in(read_doc(lab.tree), ITEM)
    assert (item["state"], item["error"], item["detail"]) == ("interrupted", None, INTERRUPTED_AT_WORKTREES)
    assert "server: job %s interrupted at worktrees" % ITEM in stderr.splitlines()


def test_n_an_item_waiting_behind_the_stopped_job_stays_waiting_and_starts_by_itself_after_a_restart(lab):
    """D6, round 4. Two seeded items, the first holding the analyzer. Catches a runner that takes the second item up after
    the close (it would be `running`, put back or `interrupted`, or scanned), and a restart that does not start it by
    itself or that touches the interrupted one (its stage and repo are kept: recovery only changes `running`)."""
    seed(lab, "job", "quick")
    first = lab.start()
    wait_for_lines(lab, first, "analyzer-pids", "the analyzer to start")
    code, _ = interrupt(first)
    assert code == 0
    doc = read_doc(first.tree)
    assert [i["state"] for i in doc["queue"]] == ["interrupted", "waiting"]
    assert item_in(doc, OTHER)["error"] is None and item_in(doc, OTHER)["detail"] is None
    assert [row[0] for row in lab.lines("scan-calls")] == ["job"] and len(lab.analyzer_pids()) == 1
    second = lab.start(stderr_path=lab.tmp / "second-stderr.log")
    wait_for_file(second, lambda d: item_in(d, OTHER)["state"] == "failed", "the waiting item to start by itself and end")
    doc = read_doc(second.tree)
    assert (item_in(doc, OTHER)["error"], item_in(doc, ITEM)["state"]) == ("no_repository", "interrupted")
    assert item_in(doc, ITEM)["detail"] == INTERRUPTED_AT_WORKTREES
    assert [row[0] for row in lab.lines("scan-calls")] == ["job", "quick"] and len(lab.analyzer_pids()) == 1
