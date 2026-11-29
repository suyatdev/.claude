"""Task 24, B3 (docs/features/treko-ledger.spec.md; decision D58): SIGTERM and SIGHUP shut the server down exactly as Ctrl-C
does, and a second signal during the shutdown does nothing.

The named things are `server.install_stop_handlers()` (SIGTERM and SIGHUP get `signal.default_int_handler`, each only when its
inherited disposition is `SIG_DFL`; SIGINT is not touched) and `server.ignore_stop_signals()` (SIGINT, SIGTERM and SIGHUP set to
`SIG_IGN`, called by `main()`'s `finally` right after the registry closes). Rows 1 and 3 to 5 start a real `server.py` from the
harness's private tree copy, with task 23's fake scan and fake analyzer, and send the signal to the server's pid alone.
Falsifier rows rewrite that copy's `server.py` (text inserted just before `if __name__`, asserted to have changed it), so the
fixture is shown able to fail and every wrong shortcut has a row that catches it. Rows 4 and 5's child rows run the real tree's
functions in a child interpreter; `main()` itself is never called in pytest. Every launch sets SIGINT, SIGTERM and SIGHUP to
known dispositions and restores pytest's own after, so no row depends on how pytest was started.

Not pinned by any row: that `install_stop_handlers` is the `try`'s first statement, and that the registry closes before the
ignore step (a window of milliseconds; row 5 shows only that the ignore step is called and is in force during the shutdown).
"""

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_state  # noqa: E402
import server_harness as harness  # noqa: E402
from test_ledger_shutdown import group_is_gone  # noqa: E402
from test_ledger_shutdown_server import (  # noqa: E402
    EXIT_BOUND_SECS, FAKE_ANALYZER, FAKE_SCAN, ITEM, POLL_SECS, WAIT_SECS, assert_interrupted_at, seed, wait_for_lines,
)

SLACK_SECS = 5  # how long past EXIT_BOUND_SECS a test waits before it calls a server stuck; the bound itself is asserted
SURVIVE_SECS = 1.0  # a server that should ignore a signal is given this long to (wrongly) die
HELD_SECS = 1.0  # row 5: how long the wrapped ignore step holds the shutdown open
SECOND_SIGNAL_DELAY_SECS = 0.3  # row 5: the second signal lands this long after the marker
HELD_MIN_SECS = 0.9  # tolerant: the hold is 1.0 s, measured from after the first signal
SIGNALS = [signal.SIGINT, signal.SIGTERM, signal.SIGHUP]
NAMES = {signal.SIGINT: "SIGINT", signal.SIGTERM: "SIGTERM", signal.SIGHUP: "SIGHUP"}

NOOP_INSTALLER = "def install_stop_handlers():\n    return None\n"
UNCHECKED_INSTALLER = '''def install_stop_handlers():
    import signal as _signal
    for _sig in (_signal.SIGTERM, _signal.SIGHUP):
        _signal.signal(_sig, _signal.default_int_handler)
'''
HELD_IGNORE = '''_real_ignore_stop_signals = ignore_stop_signals


def ignore_stop_signals():
    _real_ignore_stop_signals()
    open(__MARKER__, "w").close()
    time.sleep(__HELD__)
'''
HELD_WITHOUT_IGNORE = '''def ignore_stop_signals():
    open(__MARKER__, "w").close()
    time.sleep(__HELD__)
'''
CHILD = '''import json, os, signal, sys, time
sys.path.insert(0, %r)
import server
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGTERM, signal.SIG_DFL)
signal.signal(signal.SIGHUP, signal.SIG_DFL)
%s
'''
SECOND_SIGNAL_BODY = '''server.install_stop_handlers()
assert signal.getsignal(signal.SIGTERM) is signal.default_int_handler
assert signal.getsignal(signal.SIGHUP) is signal.default_int_handler
%s
os.kill(os.getpid(), signal.SIGTERM)
time.sleep(0.3)
print(json.dumps([signal.getsignal(s) == signal.SIG_IGN for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)]))
'''
SIGINT_UNTOUCHED_BODY = '''def sentinel(*args):
    pass
signal.signal(signal.SIGINT, sentinel)
server.install_stop_handlers()
assert signal.getsignal(signal.SIGINT) is sentinel
assert signal.getsignal(signal.SIGTERM) is signal.default_int_handler
assert signal.getsignal(signal.SIGHUP) is signal.default_int_handler
'''


# ------------------------------------------------------------------------------------------------ helpers

@contextmanager
def dispositions(**inherited):
    """SIGINT, SIGTERM and SIGHUP set for a launch (SIGINT: the interpreter's own handler, the other two: default), with
    `inherited` (names of signals mapped to a handler) laid over them; pytest's own dispositions are restored after."""
    wanted = {signal.SIGINT: signal.default_int_handler, signal.SIGTERM: signal.SIG_DFL, signal.SIGHUP: signal.SIG_DFL}
    wanted.update({getattr(signal, name): handler for name, handler in inherited.items()})
    previous = {sig: signal.signal(sig, handler) for sig, handler in wanted.items()}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


@pytest.fixture
def lab(tmp_path):
    """A harness tree with the fakes dropped in; every server it starts and every pid a fake wrote is killed at teardown."""
    tree = harness.build_tree(tmp_path)
    ctrl, proj = tmp_path / "ctrl", tmp_path / "proj"
    ctrl.mkdir()
    proj.mkdir()
    (tree / "ledger_scan.py").write_text(FAKE_SCAN.replace("__CTRL__", repr(str(ctrl))))
    (tree / "analyze.py").write_text(FAKE_ANALYZER.replace("__CTRL__", repr(str(ctrl))))
    box = SimpleNamespace(tmp=tmp_path, tree=tree, ctrl=ctrl, proj=str(proj.resolve()), servers=[])

    def start(**inherited):
        with dispositions(**inherited):
            box.servers.append(harness.launch(tmp_path, tree=tree, overrides={"TREKO_POLL_SECS": str(POLL_SECS)}))
        return box.servers[-1]

    def lines(name):
        path = ctrl / name
        return [line.split() for line in path.read_text().splitlines()] if path.exists() else []

    box.start, box.lines = start, lines
    box.analyzer_pids = lambda: [int(row[0]) for row in lines("analyzer-pids")]
    yield box
    for srv in box.servers:  # killed, not stopped: a server that ignores SIGTERM would sit out the harness's ten seconds
        if srv.proc.poll() is None:
            srv.proc.kill()
            srv.proc.wait(timeout=10)
    for pid in box.analyzer_pids():
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass


def rewrite_server(lab, addition):
    """Insert `addition` into the tree copy's server.py just before `if __name__`; the text must change."""
    path = lab.tree / "server.py"
    text = path.read_text()
    anchor = '\nif __name__ == "__main__":'
    assert text.count(anchor) == 1
    patched = text.replace(anchor, "\n" + addition + "\n" + anchor, 1)
    assert patched != text
    path.write_text(patched)


def start_running_job(lab, **inherited):
    """A server over one seeded one-family job, started once its analyzer is running; (server, the analyzer's pid)."""
    seed(lab, "job")
    srv = lab.start(**inherited)
    wait_for_lines(lab, srv, "analyzer-pids", "the analyzer to start")
    (analyzer,) = lab.analyzer_pids()
    return srv, analyzer


def send_and_wait(srv, sig, timeout=EXIT_BOUND_SECS + SLACK_SECS):
    """`sig` to the server alone; (exit status or None if still running after `timeout`, seconds to exit)."""
    started = time.monotonic()
    srv.proc.send_signal(sig)
    return srv.wait_for_exit(timeout=timeout), time.monotonic() - started


def assert_tidy_stop(srv, analyzer, code, took):
    """Exit 0 inside the bound, the analyzer's group gone, the item `interrupted` at worktrees, no traceback."""
    assert (code, took <= EXIT_BOUND_SECS) == (0, True), (code, took, srv.stderr)
    assert group_is_gone(analyzer), "the analyzer's process group outlived the server"
    assert_interrupted_at(srv, ITEM, "worktrees", "alpha")
    assert "Traceback" not in srv.stderr, srv.stderr


def item_state(srv):
    doc = json.loads((srv.tree / ledger_state.LEDGER_FILE).read_text())
    return next(i for i in doc["queue"] if i["item"] == ITEM)["state"]


def group_is_alive(pid):
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def assert_still_serving(srv, analyzer, what):
    """After `what`: the process runs, `GET /` answers 200, the item is still `running`, the analyzer's group is alive."""
    assert srv.proc.poll() is None, "the server exited with %s after %s:\n%s" % (srv.proc.returncode, what, srv.stderr)
    assert srv.get("/").status == 200
    assert item_state(srv) == "running"
    assert group_is_alive(analyzer)


def run_child(body):
    """`body` run in a child interpreter that has imported the REAL tree's server (bytecode is not written there)."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    source = CHILD % (str(harness.REAL_TREE), body)
    return subprocess.run([sys.executable, "-c", source], capture_output=True, text=True, timeout=30, env=env)


# --------------------------------------------------------------------------------------- row 1: three signals

@pytest.mark.parametrize("sig", SIGNALS, ids=NAMES.get)
def test_a_sigint_sigterm_and_sighup_each_shut_the_server_down_tidily_the_same_way(lab, sig):
    """B3 row 1, SIGINT as the reference. Catches a signal that kills the server outright (exit -15 or -1, the item left
    `running`, the analyzer's group left alive), an exit status other than 0, an exit past the bound, and a traceback."""
    srv, analyzer = start_running_job(lab)
    code, took = send_and_wait(srv, sig)
    assert_tidy_stop(srv, analyzer, code, took)


# --------------------------------------------------------------------------- row 2: falsifier, no installation

@pytest.mark.parametrize("sig,status", [(signal.SIGTERM, -15), (signal.SIGHUP, -1), (signal.SIGINT, 0)], ids=NAMES.get)
def test_b_falsifier_a_tree_whose_installer_does_nothing_dies_to_sigterm_and_sighup_but_still_stops_on_sigint(lab, sig, status):
    """B3 row 2. `install_stop_handlers` redefined as a no-op: SIGTERM and SIGHUP end the process by the signal (the item
    stays `running`, the group stays alive), and SIGINT still gives row 1's tidy stop, so the fixture can pass. It passes
    today as well, before the function exists, because the server then has no installer at all: it is the control for row 1."""
    rewrite_server(lab, NOOP_INSTALLER)
    srv, analyzer = start_running_job(lab)
    code, took = send_and_wait(srv, sig)
    if sig == signal.SIGINT:
        assert_tidy_stop(srv, analyzer, code, took)
        return
    assert code == status, (code, srv.stderr)
    assert item_state(srv) == "running"
    assert group_is_alive(analyzer)


# ------------------------------------------------------------------------------------ row 3: inherited ignore

@pytest.mark.parametrize("ignored,then", [("SIGHUP", signal.SIGTERM), ("SIGTERM", signal.SIGHUP)], ids=["sighup", "sigterm"])
def test_c_an_inherited_ignore_of_a_stop_signal_is_kept_and_the_other_signal_still_shuts_down_tidily(lab, ignored, then):
    """B3 row 3 and its child row. The signal the launcher ignored is delivered and does nothing (the server runs, answers,
    the item is `running`, the group is alive); then the other signal meets row 1's pins. Catches an installer that does not
    look at the inherited disposition (the server would shut down at the first signal)."""
    srv, analyzer = start_running_job(lab, **{ignored: signal.SIG_IGN})
    srv.proc.send_signal(getattr(signal, ignored))
    time.sleep(SURVIVE_SECS)
    assert_still_serving(srv, analyzer, "an inherited %s ignore received that signal" % ignored)
    code, took = send_and_wait(srv, then)
    assert_tidy_stop(srv, analyzer, code, took)


def test_d_falsifier_an_installer_without_the_default_check_overrides_an_inherited_ignore(lab):
    """B3 row 3's falsifier. The installer installs `default_int_handler` whatever it finds: the same SIGHUP that row 3
    survives now shuts the server down (tidily, exit 0), which is the very thing row 3's assertions forbid."""
    rewrite_server(lab, UNCHECKED_INSTALLER)
    srv, analyzer = start_running_job(lab, SIGHUP=signal.SIG_IGN)
    code, took = send_and_wait(srv, signal.SIGHUP, timeout=EXIT_BOUND_SECS + 1)
    assert_tidy_stop(srv, analyzer, code, took)


# ------------------------------------------------------------------------- row 4: second signal, child interpreter

def test_e_after_the_ignore_step_a_signal_does_nothing_and_all_three_read_ignored():
    """B3 row 4. Installed handlers are checked first (inside the child, so the row cannot pass vacuously), then the ignore
    step, then the process signals itself SIGTERM. Catches an ignore step that ignores fewer than all three."""
    done = run_child(SECOND_SIGNAL_BODY % "server.ignore_stop_signals()")
    assert (done.returncode, done.stdout.strip()) == (0, "[true, true, true]"), (done.returncode, done.stdout, done.stderr)
    assert "KeyboardInterrupt" not in done.stderr


def test_f_falsifier_without_the_ignore_step_the_same_signal_raises_keyboard_interrupt():
    """B3 row 4's falsifier. The same child minus the ignore call ends non-zero with `KeyboardInterrupt` in stderr (the
    exact status is not pinned)."""
    done = run_child(SECOND_SIGNAL_BODY % "")
    assert done.returncode != 0 and "KeyboardInterrupt" in done.stderr, (done.returncode, done.stdout, done.stderr)


def test_g_the_installer_leaves_sigint_exactly_as_it_found_it():
    """B3, child row. A sentinel SIGINT handler survives the installer (catches an installer that also sets SIGINT)."""
    done = run_child(SIGINT_UNTOUCHED_BODY)
    assert done.returncode == 0, (done.returncode, done.stdout, done.stderr)


# --------------------------------------------------------------------------------- row 5: the held-open shutdown

def held_shutdown(lab, addition, first, second):
    """A shutdown whose ignore step is wrapped to write a marker and hold for HELD_SECS. `first` is sent once the analyzer
    runs, `second` SECOND_SIGNAL_DELAY_SECS after the marker appears. Returns (server, exit status, seconds since `first`)."""
    marker = lab.ctrl / "ignore-step"
    rewrite_server(lab, addition.replace("__MARKER__", repr(str(marker))).replace("__HELD__", repr(HELD_SECS)))
    srv, _ = start_running_job(lab)
    started = time.monotonic()
    srv.proc.send_signal(first)
    deadline = time.monotonic() + WAIT_SECS
    while not marker.exists():
        assert srv.proc.poll() is None, "the server exited with %s before the ignore step ran:\n%s" % (
            srv.proc.returncode, srv.stderr)
        assert time.monotonic() < deadline, "the ignore step never ran:\n" + srv.stderr
        time.sleep(0.02)
    time.sleep(SECOND_SIGNAL_DELAY_SECS)
    srv.proc.send_signal(second)
    code = srv.wait_for_exit(timeout=EXIT_BOUND_SECS + HELD_SECS + SLACK_SECS)
    return srv, code, time.monotonic() - started


@pytest.mark.parametrize("second", SIGNALS, ids=NAMES.get)
def test_h_a_second_signal_during_the_held_shutdown_changes_nothing(lab, second):
    """B3 row 5, the one the spec did not list. The ignore step is held open for a second; a second signal lands inside the
    hold. Catches a `main()` that defines the ignore step but never calls it (every other row passes then), a call that
    covers fewer signals, and one placed after the shutdown it protects."""
    srv, code, took = held_shutdown(lab, HELD_IGNORE, signal.SIGTERM, second)
    assert code == 0, (code, srv.stderr)
    assert HELD_MIN_SECS <= took <= EXIT_BOUND_SECS + HELD_SECS, took
    assert item_state(srv) == "interrupted"
    assert (lab.ctrl / "ignore-step").exists()


@pytest.mark.parametrize("second", SIGNALS, ids=NAMES.get)
def test_i_falsifier_a_held_shutdown_without_the_real_ignore_dies_to_the_second_signal(lab, second):
    """B3 row 5's falsifier. The wrapper writes the marker and sleeps but does not ignore anything: the second signal ends
    the server with a non-zero status, and the item stays `running`."""
    srv, code, _ = held_shutdown(lab, HELD_WITHOUT_IGNORE, signal.SIGTERM, second)
    assert code is not None and code != 0, (code, srv.stderr)
    assert item_state(srv) == "running"
