"""Shared kit for the block_counts suites (hooks/dashboard/block_counts.test.py and
block_counts_attribution.test.py): the module loader, the real catalog, the pinned refusal texts (EVIDENCE),
log-tree builders and the dependency-free runner. Not a test file itself.

BLOCK_COUNTS_UNDER_TEST=<path to a block_counts.py> loads a different module (to falsify the suites against a
stub); a run against an override never writes a test marker.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import datetime
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
DEFAULT_MODULE = os.path.join(_HERE, "block_counts.py")
MODULE_PATH = os.getenv("BLOCK_COUNTS_UNDER_TEST") or DEFAULT_MODULE

HOOKS_DIR = os.path.join(ROOT, "hooks")
CATALOG_PATH = os.path.join(HOOKS_DIR, "catalog.json")

DAY = 86400
NOW = 1766000000          # a whole second, so window edges are exact
DAYS = 30
CUTOFF = NOW - DAYS * DAY
RESULT_KEYS = {"days", "total", "by_id", "undated", "unattributed"}
# Hooks that may carry a PATTERNS entry. Everything else prints `<ID>:` first and needs none.
PATTERN_ALLOWED = {"scan-secrets", "scan-invisible-unicode"}



class Suite:
    """One test file's registry and runner. Tests are fn(mod, tmp) -> bool or (bool, detail)."""

    def __init__(self, label, self_path):
        self.label = label
        self.self_path = self_path
        self.tests = []
        self.passed = 0
        self.failed = 0

    def check(self, name, cond, detail=""):
        if cond:
            self.passed += 1
            print("ok   -- {}".format(name))
        else:
            self.failed += 1
            print("FAIL -- {}\n    {}".format(name, detail))

    def guarded(self, name, fn, *args):
        """Run fn(*args) and check it returned True; an exception is a red check, never a crash."""
        try:
            result = fn(*args)
        except Exception as exc:  # a crashing case is red, never a silent skip
            self.check(name, False, "raised {!r}".format(exc))
            return
        if isinstance(result, tuple):
            self.check(name, result[0], result[1])
        else:
            self.check(name, bool(result), "returned {!r}".format(result))

    def test(self, name):
        def deco(fn):
            self.tests.append((name, fn))
            return fn
        return deco

    def main(self):
        try:
            mod = load_module()
        except BaseException as exc:  # a missing or broken module is every test red, not a crash
            self.check("module under test loads ({})".format(MODULE_PATH), False, repr(exc))
            for name, _fn in self.tests:
                self.check(name, False, "module under test does not load ({}): {!r}".format(MODULE_PATH, exc))
            print("\n{}: {} passed, {} failed".format(self.label, self.passed, self.failed))
            return 1
        self.check("module under test loads ({})".format(MODULE_PATH), True)
        tmp = tempfile.mkdtemp(prefix="block-counts-test-")
        try:
            for name, fn in self.tests:
                self.guarded(name, fn, mod, os.path.realpath(tmp))
        finally:
            for path, _dirs, files in os.walk(tmp):
                try:
                    os.chmod(path, 0o700)
                except OSError:
                    pass
                for fname in files:
                    try:
                        os.chmod(os.path.join(path, fname), 0o600)
                    except OSError:
                        pass
            shutil.rmtree(tmp, ignore_errors=True)
        print("\n{}: {} passed, {} failed".format(self.label, self.passed, self.failed))
        return 1 if self.failed else 0

    def run_and_exit(self):
        rc = self.main()
        if rc == 0 and MODULE_PATH == DEFAULT_MODULE:
            subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", self.self_path],
                           cwd=ROOT, check=True)
        sys.exit(rc)


# ------------------------------------------------------------------ module under test

def load_module():
    spec = importlib.util.spec_from_file_location("block_counts_under_test", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ the real catalog

def load_catalog():
    with open(CATALOG_PATH, encoding="utf-8") as fh:
        return json.load(fh)["hooks"]


CATALOG = load_catalog()
KNOWN = frozenset(h["id"] for h in CATALOG)
SCRIPT_OF = {h["id"]: h["script"] for h in CATALOG}


# ------------------------------------------------------------------ pinned refusal texts (EVIDENCE)
#
# Each entry: (hook ID, tool event, stderr text, where the text came from). The text is the START of what
# the script printed to stderr (the first one to three lines): Claude Code puts everything after
# "hook error: [<label>]: " in the tool_result, so the rest of the stderr only follows these lines.
#
# SOURCES (SRC_*):
#   RAN_T5   captured in this task: ran hooks/<script> under bash in a sandbox (HOME and TMPDIR under the
#            task's scratch dir, GIT_CONFIG_GLOBAL=/dev/null) with a PreToolUse JSON payload on stdin
#            that carried hook_event_name, then copied its stderr.
#   RAN_T4   reused from the task-4 evidence run (the same repo scripts run the same way in a sandbox:
#            scratch dir t4/w1..w4/evidence/<id>.N.txt, header "SOURCE: ran", same exit 2 and stderr).
#            Paths inside were shortened; the wording is verbatim.
# No text below came from a real session log (logs can hold secrets and user paths).
SRC_T5 = "RAN_T5 (sandboxed run of hooks/<script> with a PreToolUse payload, stderr copied)"
SRC_T4 = "RAN_T4 (task-4 sandbox evidence run, scratch t4/w*/evidence, SOURCE: ran, stderr copied)"

EM = "\u2014"

EVIDENCE = [
    # --- hooks whose text does NOT start with "<ID>:" ---------------------------------------------
    ("scan-secrets", "PreToolUse:Write",
     "/tmp/demo/config.txt:2: possible secret [AWS access key id]\n"
     "scan-secrets: credential material detected " + EM + " write blocked.\n"
     "If this is a false positive, fix the pattern or move the value to an env var.", SRC_T5),
    ("scan-secrets", "PreToolUse:Write",
     "<write payload>:1: possible secret [AWS access key id]\n"
     "scan-secrets: credential material detected " + EM + " write blocked.", SRC_T5),
    ("scan-secrets", "PreToolUse:Edit",
     "/tmp/my dir/f.txt (edit 2):1: possible secret [AWS access key id]\n"
     "scan-secrets: credential material detected " + EM + " write blocked.", SRC_T5),
    # --- hooks that print "<ID>:" first (rule 2 applies; their text must still match no pattern) ---
    ("scan-secrets", "PreToolUse:Write",
     "scan-secrets: the payload on stdin is not valid JSON\n"
     "The content being written could not be inspected, so it cannot be certified clean " + EM +
     " write blocked.", SRC_T5),
    ("secret-command-guard", "PreToolUse:Bash",
     "secret-command-guard: blocked -- mentions ~/.zshrc, which can surface credential material.\n"
     "This command was refused because it could surface credential material in the transcript.", SRC_T4),
    ("secret-command-guard", "PreToolUse:Bash",
     "secret-command-guard: blocked -- a raw os.environ/process.env expression dumps the full "
     "inherited environment.\nA full-environment dump cannot be approved: there is nothing for the "
     "user to inspect in advance,", SRC_T4),
    ("git-guard", "PreToolUse:Bash",
     "git-guard: bare \"git push --force\"/\"-f\" is blocked on every branch. Use --force-with-lease "
     "instead (still blocked while main/master is checked out).", SRC_T4),
    ("git-guard", "PreToolUse:Bash",
     "git-guard: refusing this commit -- the checkout is branch 'main', where commits are restricted to "
     "documentation (docs/*.md) and the two judge verdict ledgers.\n"
     "The ledgers are these two paths and nothing else under coding-memory/:", SRC_T4),
    ("pane-dispatch-guard", "PreToolUse:Agent",
     "pane-dispatch-guard: \"observability-judge\" is a judge " + EM + " it always runs in its own "
     "terminal pane (cmux), never in-process.\nRedirect it to a pane:", SRC_T4),
    ("pane-dispatch-guard", "PreToolUse:Agent",
     "pane-dispatch-guard: no pane-split policy set for this session " + EM + " ask the user once.\n"
     "  1. Call AskUserQuestion: \"inline\" (workers in-process) or \"panes\" with a max N (suggest 3).",
     SRC_T4),
    ("dependency-guard", "PreToolUse:Bash",
     "dependency-guard: npm lodash has no exact version " + EM + " pin it, e.g. lodash@<exact-version>, "
     "then retry.", SRC_T4),
    ("merge-guard", "PreToolUse:Bash",
     "merge-guard: `gh pr merge` is blocked -- merge pull requests through the GitHub UI with review, "
     "not from the CLI mid-session.\nTo bypass a genuinely intentional merge: "
     "MERGE_EXEMPT=<reason> gh pr merge ...", SRC_T4),
    ("worktree-guard", "PreToolUse:Write",
     "worktree-guard: write blocked " + EM + " src/app.py\n\nThis is the PRIMARY checkout of demo-repo, "
     "and primary checkouts are shared. Parallel", SRC_T4),
    ("phase-guard", "PreToolUse:Edit",
     "phase-guard: write blocked " + EM + " src/app.py\n\nImplementation is not authorized on this "
     "branch: a feature file is still at\nphase: planning, and no feature file records this branch "
     "as its own.", SRC_T4),
    ("doc-guard", "PreToolUse:Bash",
     "doc-guard: this commit makes a substantial source change (3 file(s), 6 line(s)) but records no "
     "documentation.\nNothing staged under docs/ (incl. docs/features/, docs/decisions/, docs/specs/).",
     SRC_T4),
    ("judge-guard", "PreToolUse:Bash",
     "judge-guard: no fresh observability-judge verdict for proj@7971bc0d892e (branch feat/thing).\n"
     "Run the observability judge on the current HEAD (see running-the-observability-judge), then "
     "retry.", SRC_T4),
    ("feature-sync-guard", "PreToolUse:Bash",
     "feature-sync-guard: this commit would record a feature pair whose task lists disagree.\n\n"
     "paired.md and paired.spec.md list different tasks:", SRC_T4),
    ("test-marker-guard", "PreToolUse:Bash",
     "test-marker-guard: MSG_NO_MARKER -- hooks/foo.sh|hooks/foo.test.sh has no test marker. "
     "Run: bash hooks/foo.test.sh", SRC_T4),
    ("hook-exec-pr-guard", "PreToolUse:Bash",
     "hook-exec-pr-guard: FAIL hooks/a.sh is registered on PreToolUse but stored as mode 100644 in "
     "commit HEAD, needs 100755\nhook-exec-pr-guard: fix hooks/a.sh: chmod +x hooks/a.sh, then "
     "git add -- hooks/a.sh", SRC_T4),
    # --- not-connected hooks (never registered, so they cannot refuse today; kept so a pattern added
    # --- for one of them is proven not to capture another hook's text) ---------------------------
    ("scan-invisible-unicode", "PreToolUse:Write",
     "/tmp/demo/helper.py: byte offset 1: invisible codepoint U+200B (ZERO WIDTH SPACE)\n"
     "scan-invisible-unicode: hidden codepoints detected " + EM + " write blocked.\n"
     "These are invisible in a diff. Strip them before proceeding.", SRC_T5),
    ("checkpoint-before-modify", "PreToolUse:Bash",
     "checkpoint-before-modify: uncommitted work would be unrecoverable if overwritten.\n"
     "Blocked command: rm -rf build", SRC_T4),
    ("require-project-standards", "PreToolUse:Write",
     "require-project-standards: blocked write to app.py\n\n"
     "This repo has no .claude/project-standards.md.", SRC_T4),
]

# Hooks whose catalog effect is blocks/asks but that never produce a "hook error" refusal text.
NO_REFUSAL_TEXT = {
    "handoff-keep-guard": "Stop hook; always exits 0 and answers in JSON, so Claude Code logs no refusal",
}


def frame(label, rest, event="PreToolUse:Bash"):
    """The text Claude Code writes into the tool_result: '<event> hook error: [<label>]: <stderr>'."""
    return "{} hook error: [{}]: {}".format(event, label, rest)


def path_label(hook_id):
    return "$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/{}".format(SCRIPT_OF[hook_id])


# ------------------------------------------------------------------ log-tree helpers

def workdir(tmp):
    return tempfile.mkdtemp(prefix="t-", dir=tmp)


def iso(epoch, tz="Z", digits=3):
    """ISO 8601 text for `epoch` seconds, written in the given offset ('Z', '+02:00', '-05:00', '+00:00')."""
    if tz == "Z":
        offs = 0
    else:
        offs = (1 if tz[0] == "+" else -1) * (int(tz[1:3]) * 3600 + int(tz[4:6]) * 60)
    whole = int(math.floor(epoch))
    frac = epoch - whole
    stamp = datetime.datetime.fromtimestamp(whole + offs, tz=datetime.timezone.utc).replace(tzinfo=None)
    out = stamp.strftime("%Y-%m-%dT%H:%M:%S")
    if digits:
        out += "." + "{:0{w}d}".format(int(round(frac * 10 ** digits)), w=digits)
    return out + tz


def block(text, tid="t1", is_error=True, btype="tool_result", as_list=False):
    content = [{"type": "text", "text": text}] if as_list else text
    b = {"type": btype, "content": content}
    if tid is not None:
        b["tool_use_id"] = tid
    if is_error is not None:
        b["is_error"] = is_error
    return b


def line(blocks, ts="__default__", extra=None):
    """One JSONL line. `blocks` is a list of content blocks (or a single block)."""
    if isinstance(blocks, dict):
        blocks = [blocks]
    obj = {"type": "user", "message": {"role": "user", "content": blocks}}
    if ts == "__default__":
        ts = iso(NOW - DAY)
    if ts is not None:
        obj["timestamp"] = ts
    if extra:
        obj.update(extra)
    return json.dumps(obj)


def refusal(text, tid, ts="__default__", **kw):
    return line(block(text, tid, **kw), ts=ts)


def write_log(base, rel, lines, newline=b"\n", trailing=True):
    path = os.path.join(base, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = newline.join(l if isinstance(l, bytes) else l.encode("utf-8") for l in lines)
    if trailing:
        data += newline
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def snapshot(base):
    snap = {}
    for dirpath, _dirs, files in os.walk(base):
        for f in files:
            p = os.path.join(dirpath, f)
            if os.path.islink(p):
                continue
            try:
                with open(p, "rb") as fh:
                    snap[p] = (fh.read(), os.stat(p).st_mtime_ns)
            except OSError:
                pass
    return snap


def exp(total=0, by_id=None, undated=0, unattributed=0, days=DAYS):
    return {"days": days, "total": total, "by_id": dict(by_id or {}), "undated": undated,
            "unattributed": unattributed}


def count(mod, base, now=NOW, known=KNOWN, **kw):
    return mod.count_refusals(base, now, known, **kw)


def same(got, want):
    return (got == want and isinstance(got, dict), "got {!r}\n    want {!r}".format(got, want))


GG = frame("command hook 8", "git-guard: blocked -- x")                       # attributable (rule 2)
PS = frame("command hook 12", "phase-guard: write blocked " + EM + " a.py", "PreToolUse:Write")
SS = frame("command hook 13",
           "/tmp/a.txt:3: possible secret [AWS access key id]\n"
           "scan-secrets: credential material detected " + EM + " write blocked.", "PreToolUse:Write")
UN = frame("command hook 9", "something nobody recognises happened")           # unattributed


@contextlib.contextmanager
def patched_patterns(mod, patterns):
    """Swap the contents of mod.PATTERNS in place (so any reference to it sees the change), then restore."""
    original = dict(mod.PATTERNS)
    try:
        mod.PATTERNS.clear()
        mod.PATTERNS.update(patterns)
        yield
    finally:
        mod.PATTERNS.clear()
        mod.PATTERNS.update(original)


def attr(mod, text, known=KNOWN):
    return mod.attribute(text, known)


def evidence_misses(mod):
    """Hooks whose pinned text the module does not attribute to them. The repo tests below add this so that
    they judge the module too: evidence that is true but not understood by the module is not a pass."""
    return ["{} -> {!r}".format(h, attr(mod, frame(path_label(h), t, e)))
            for h, e, t, _s in EVIDENCE
            if h not in ("scan-invisible-unicode", "checkpoint-before-modify", "require-project-standards")
            and attr(mod, frame(path_label(h), t, e)) != h]


@contextlib.contextmanager
def no_access(path):
    mode = os.stat(path).st_mode & 0o777
    os.chmod(path, 0)
    try:
        yield
    finally:
        os.chmod(path, mode)
