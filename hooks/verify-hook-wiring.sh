#!/usr/bin/env bash
# verify-hook-wiring.sh — SessionStart hook-wiring health check (Tier 3).
#
# Answers one question at session start: can the guards that settings.json
# registers actually run, and does the live wiring still match the version that
# was reviewed. Prints nothing when both answers are yes.
#
# Why this exists. A hook that DENIES is loud — exit 2 blocks the call and its
# stderr reaches the model verbatim. A hook whose script is missing produces
# nothing at all: no stdout, no stderr, nothing under --debug, and the session
# continues exactly as if the guard had run and approved. Measured on
# claude 2.1.238, 2026-08-21 (docs/features/hook-wiring-health-check.md). Every
# script in this directory is one rename away from that state, and no
# instruction to the model can close it — the model never sees the failure.
#
# Contract, in full:
#   - Always exits 0. Unreadable file, malformed JSON, no python3, ~/.claude not
#     a git checkout, detached HEAD, mid-rebase: every one is a silent no-op.
#     This runs at the start of every session in every repo, so a false block
#     costs a whole session somewhere else.
#   - Nothing on stdout when healthy; nothing on stderr, ever. Findings go to
#     stdout, one line each, prefixed "verify-hook-wiring:" — SessionStart
#     stdout is surfaced to the session as context, which is the delivery
#     mechanism memsearch-nudge.sh already uses.
#   - Resolves everything from $HOME, never from cwd.
#
# Hooks routed through the switch launcher (hooks/run-hook.sh, docs/features/
# hook-dashboard.md). A command `run-hook.sh <hook>` is checked at BOTH paths —
# the launcher and the hook behind it — and drift names the hook, never the
# launcher. When at least one command is routed, two more things run. Both, and
# the drift comparison, are guarded on their own so a failure in one (a bad HEAD
# copy of settings.json, say) never silences the others:
#   - A probe. The launcher is run once on hooks/lib/launcher-check.sh, a hook
#     that is deliberately not switchable and exits 47, so the answer cannot be
#     faked by a switch note. It runs with no stdin, in its own process group and
#     with a 2-second limit (a hang is killed group-wide). Exit 47 is healthy.
#     Exit 2 is the dangerous one: Claude Code reads it as "block", so every
#     routed hook would refuse every command. Anything else means the routed
#     hooks silently do not run. If launcher-check.sh itself is missing, the
#     probe cannot be run and the line says so instead of blaming the launcher.
#   - The switched-off hooks: one line per hook whose OWN note currently counts,
#     in alphabetical order, so a guard that is off on purpose is not off by
#     forgetting. A valid all-off note gets one line, not one per hook. The
#     reading is done by hooks/lib/hook_switches.py, the same code the launcher's
#     decision is checked against; if it will not load, one line says so.
# Nothing here is probed or reported until something is routed, so a settings.json
# with no launcher command is exactly as silent as it was before.
#
# Output form. Plain SessionStart stdout reaches Claude but never the screen. A
# `systemMessage` field in a JSON object does reach the screen
# (code.claude.com/docs/en/hooks.md). So when the launcher is broken or untested,
# an all-off note is valid, or at least one hook's OWN note counts, stdout is one
# JSON line: `systemMessage` for the person, and the same finding lines in
# `additionalContext` for Claude. The sentences in `systemMessage` come in this
# order, each only when it applies: the launcher, all-off, then "Switched off:"
# with the hooks whose own note counts, alphabetical, each with "(kept off)" or
# "(until <time>)". The lines Claude gets do not depend on the sentences. Every
# other finding stays plain text, as before: with nothing switched off and a
# working launcher, nothing here makes the output JSON.
#
# It is a smoke alarm, not a lock. It cannot detect its own absence (if
# settings.json vanishes, so does this hook's registration — that is ADR 0032's
# job, since the file is tracked), and it cannot tell a working guard from a
# broken one that returns 0 (only that guard's own suite can).

HOME_DIR="${HOME:-}"
[ -n "$HOME_DIR" ] || exit 0

CLAUDE_DIR="$HOME_DIR/.claude"
SETTINGS="$CLAUDE_DIR/settings.json"
[ -f "$SETTINGS" ] || exit 0

# Check 2's precondition, resolved here so python never has to shell out.
# `symbolic-ref HEAD` failing is the single condition that covers both a plain
# detached HEAD and a rebase in progress: neither has a branch whose HEAD is a
# meaningful "what was reviewed". An empty HEAD_SETTINGS means "skip check 2",
# so every one of these bail-outs is the same silent path.
HEAD_JSON=""
if [ -e "$CLAUDE_DIR/.git" ] &&
   git -C "$CLAUDE_DIR" symbolic-ref -q HEAD >/dev/null 2>&1; then
  HEAD_JSON="$(git -C "$CLAUDE_DIR" show HEAD:settings.json 2>/dev/null)" || HEAD_JSON=""
fi

HEAD_SETTINGS="$HEAD_JSON" python3 - "$SETTINGS" <<'PY' 2>/dev/null
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

PREFIX = "verify-hook-wiring:"

LAUNCHER_NAME = "run-hook.sh"
# The probe target: a hook that is not in switch-rules.conf, so no note can skip it.
CHECKER_RELATIVE = ".claude/hooks/lib/launcher-check.sh"
PROBE_TIMEOUT_SECONDS = 2
PROBE_OK_EXIT = 47
# Claude Code reads exit 2 from a hook as "block this call".
PROBE_BLOCKING_EXIT = 2
TIME_FORMAT = "%Y-%m-%d %H:%M"
KIND_UNTESTED = "untested"
KIND_BLOCKING = "blocking"
KIND_NOT_RUNNING = "not running"
RESTORE_LAUNCHER = "cd ~/.claude && git checkout -- hooks/run-hook.sh"
RESTORE_CHECKER = "cd ~/.claude && git checkout -- hooks/lib/launcher-check.sh"
NO_HOOK_FINDING = "run-hook.sh is given no hook to run"

# The keys that describe how this machine is wired, and the ones deliberately
# left out. model/effortLevel are excluded because ADR 0032 accepted that /model
# rewrites them: comparing them would make this fire after every model switch,
# and a check that cries wolf stops being read — which is the exact failure this
# feature exists to prevent. Everything else (theme, tui, notification
# preferences) is a preference, and drift there is not a safety event.
WIRING_KEYS = ("hooks", "permissions", "statusLine", "enabledPlugins")

# A leading word from this set means the script is the NEXT word. Kept
# deliberately small: an interpreter this does not know about makes the command
# unidentifiable, which is the safe answer.
INTERPRETERS = frozenset(
    ("bash", "sh", "zsh", "python3", "/bin/bash", "/bin/sh", "/bin/zsh")
)

# Any of these means the string is more than one simple command, so the script
# it ends up running cannot be identified by reading the first word or two. The
# orca entries are the live example: one `if [ -f … ] && [ -r … ]; then /bin/sh
# …; fi` carrying four references to the same path. Reporting a guess there
# would be a false alarm, and a reader who learns to ignore this output is worse
# off than one who never had it.
SHELL_METACHARACTERS = ";&|<>`()\n"

MISSING = object()


def expand_home(path, home):
    """$HOME/~ expanded; None if any variable is left that we cannot resolve."""
    if path.startswith("~/"):
        path = home + path[1:]
    path = path.replace("${HOME}", home).replace("$HOME", home)
    return None if "$" in path else path


def split_command(command):
    """(words, index of the script word), or None if the script is not identifiable."""
    if any(c in command for c in SHELL_METACHARACTERS):
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if not words:
        return None
    head = words[0]
    if head in INTERPRETERS:
        if len(words) < 2:
            return None
        return words, 1
    if "=" in head:
        return None  # a leading VAR=value assignment: the script is elsewhere
    return words, 0


def script_path(command, home):
    """The script a hook command invokes, or None if it is not identifiable."""
    parsed = split_command(command)
    if parsed is None:
        return None
    words, index = parsed
    candidate = words[index]
    if "/" not in candidate:
        return None  # a bare name resolved through PATH is not one of ours
    return expand_home(candidate, home)


def launcher_hook(command, home):
    """(launcher path, hook path or None) for a command run through the launcher,
    None for any other command. The hook is the word after the launcher; None
    means that word is absent, has no "/" or holds a variable we cannot resolve."""
    path = script_path(command, home)
    if path is None or os.path.basename(path) != LAUNCHER_NAME:
        return None
    words, index = split_command(command)
    if index + 1 >= len(words) or "/" not in words[index + 1]:
        return path, None
    return path, expand_home(words[index + 1], home)


def named_script(command, home):
    """The script a command is ABOUT: the hook behind the launcher when there is
    one, so a drift line never names run-hook.sh."""
    launched = launcher_hook(command, home)
    if launched is not None:
        return launched[1]
    return script_path(command, home)


def command_hooks(settings):
    """Yield (event, command) for every type:"command" hook, shape permitting."""
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict):
                continue
            entries = group.get("hooks")
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                command = entry.get("command")
                if entry.get("type") == "command" and isinstance(command, str):
                    yield event, command


def check_registered_hooks_can_run(settings, home):
    findings = []
    for event, command in command_hooks(settings):
        launched = launcher_hook(command, home)
        if launched is None:
            paths = [script_path(command, home)]
        else:
            # Both ends have to exist: a present launcher in front of a missing
            # hook is the same silent failure, and so is the reverse.
            paths = list(launched)
            if launched[1] is None:
                findings.append(
                    "%s %s hook cannot run — %s" % (PREFIX, event, NO_HOOK_FINDING)
                )
        for path in paths:
            if path is None:
                continue
            if not os.path.exists(path):
                findings.append(
                    "%s %s hook cannot run — no such file: %s" % (PREFIX, event, path)
                )
            elif not os.access(path, os.X_OK):
                findings.append(
                    "%s %s hook cannot run — not executable: %s" % (PREFIX, event, path)
                )
    return findings


def drift_line(detail):
    return "%s settings.json drift — %s" % (PREFIX, detail)


# Long enough for a mode or a plugin id; short enough that a finding stays one
# readable line. A value longer than this is WITHHELD, never truncated: a prefix
# leaks a credential as thoroughly as the whole string.
VALUE_LIMIT = 60

# Naming a drifted setting means printing its value into session-start stdout,
# which nothing here did before. settings.json is not supposed to carry
# credentials — `env` is excluded from WIRING_KEYS for exactly that reason — but
# "supposed to" is a convention, and a check built because conventions drift
# unobserved should not stake anything on one. Matched against the sub-key name
# AND the rendered value, so a secret is caught under an innocuous name too.
# Deliberately broad: a false redaction costs a little detail in one line, while
# a false negative writes a credential into every session transcript. "author"
# matching "auth" is a price worth paying.
SENSITIVE = re.compile(r"key|token|secret|password|credential|auth|bearer", re.I)
REDACTED = "<redacted>"
WITHHELD = "<changed>"

# A value is printed only if it MATCHES this — default-deny, not default-print.
# Two earlier attempts went the other way, enumerating what to hide, and both
# leaked: first a truncated JWT prefix, then standard base64, whose "+" and "/"
# split a deny-list run test into harmless-looking pieces (measured at roughly
# one in six random 40-byte keys, verdict 210). Enumerating what a credential
# looks like is unbounded; enumerating what a readable setting looks like is not.
#
# The separators a readable setting may contain. This ONE definition is used
# twice, and that is the whole point: SAFE_VALUE permits these characters, and
# looks_opaque() strips exactly these before measuring. When the two disagreed —
# SAFE_VALUE allowing " " and "." while the run test treated them as breaks — a
# secret written in groups ("k033XTNGcymwgnK R5BLmFg8QysGFbu N3z5sbkm2u", which
# is how licence keys and 2FA seeds are pasted) satisfied both at an ~85% rate
# (verdict 211). Two regexes that must agree are two regexes that must share a
# definition.
SEPARATORS = " ._-"
SEPARATOR_RE = re.compile("[%s]" % re.escape(SEPARATORS))

# A letter, then letters, digits or separators. No quotes, no "$", no "/", no
# "+", no "=" — so command strings, paths and every base64 alphabet fall out,
# and "default"/"bypassPermissions"/"acceptEdits" stay.
SAFE_VALUE = re.compile(
    r"^[A-Za-z][A-Za-z0-9%s]{0,%d}$" % (re.escape(SEPARATORS), VALUE_LIMIT - 1)
)

# Even inside that shape, a long letters-and-digits run is token-like, not
# setting-like: "a1b2c3d4e5f6g7h8i9j0" passes SAFE_VALUE but is nobody's config.
OPAQUE_RUN = re.compile(r"[A-Za-z0-9]{20,}")


def looks_opaque(text):
    """True if text has the shape of a credential rather than a setting.

    Separators are stripped before measuring, so grouping a secret cannot hide
    it. A legitimate setting is short once its separators are removed; a
    credential is not.
    """
    for run in OPAQUE_RUN.findall(SEPARATOR_RE.sub("", text)):
        has_digit = any(c.isdigit() for c in run)
        has_alpha = any(c.isalpha() for c in run)
        mixed_case = any(c.islower() for c in run) and any(c.isupper() for c in run)
        # A digit mixed with letters, or both letter cases mixed together. The
        # second signal exists because a digit-free random token is rare but not
        # impossible — measured at ~1% of 25-character keys — while a long
        # identifier that is legitimately mixed-case is rarer still. A single
        # case with no digits, "claudepluginsofficial", stays printable.
        if has_alpha and (has_digit or mixed_case):
            return True
    return False


# A sub-key NAME is printed too, and a name can itself be the credential — an
# API key used as a map key is an ordinary shape. Same test as a value, plus "@"
# because real plugin ids look like "superpowers@claude-plugins-official" and
# withholding those would make the enabledPlugins findings useless.
SAFE_NAME = re.compile(
    r"^[A-Za-z][A-Za-z0-9@%s]{0,%d}$" % (re.escape(SEPARATORS), VALUE_LIMIT - 1)
)


def render_name(name):
    """The sub-key as printed. Withheld names still tell the reader which parent
    key moved, which is less than ideal and far better than echoing a secret.

    Note what is deliberately NOT checked here: SENSITIVE. A name like "apiKey"
    is a label saying a secret lives at that key, not the secret itself —
    hiding it protects nothing and costs the reader the one word that made the
    finding worth reading. The value under it is already redacted by render(),
    which does apply SENSITIVE to the name. Only a name that has the SHAPE of a
    credential is withheld.
    """
    if not SAFE_NAME.match(name) or looks_opaque(name):
        return WITHHELD
    return name


def render(value, name=""):
    """A one-line rendering of a config value, or a marker standing in for it.

    Nothing is truncated: printing a prefix leaks a credential as thoroughly as
    printing all of it — 57 characters of a JWT is still a JWT — and a severed
    string tells the reader nothing. The sub-key is named either way, which is
    the part that makes a finding actionable; the value is a convenience, and
    the convenience is what gets dropped when it cannot be shown safely.
    """
    if SENSITIVE.search(name):
        return REDACTED
    # Scalars carry no room for a secret and read well inline.
    if value is None or isinstance(value, (bool, int, float)):
        return json.dumps(value)
    # A list or dict is a structure, not a legible one-line value, and is a
    # perfectly good hiding place for a credential.
    if not isinstance(value, str):
        return WITHHELD
    if SENSITIVE.search(value):
        return REDACTED
    if not SAFE_VALUE.match(value) or looks_opaque(value):
        return WITHHELD
    return json.dumps(value)


def subkey_drift(key, live_value, head_value):
    """One line per differing sub-key, or None if this key cannot be split.

    "permissions differs" is the finding this feature cannot afford. The drift
    that motivated the whole check was permissions.defaultMode moving unnoticed,
    and a reader told only that "permissions" changed still has to go and diff
    the file by hand — which is the work the check was supposed to have done.
    Only one level deep: nested detail buys less than it costs in line length,
    and the sub-key plus both values is enough to decide whether to care.
    """
    if not isinstance(live_value, dict) or not isinstance(head_value, dict):
        return None
    findings = []
    for name in sorted(set(live_value) | set(head_value)):
        in_live, in_head = name in live_value, name in head_value
        shown = render_name(name)
        if in_live and in_head:
            if live_value[name] == head_value[name]:
                continue
            findings.append(
                drift_line(
                    "%s.%s: live %s, HEAD %s"
                    % (
                        key,
                        shown,
                        render(live_value[name], name),
                        render(head_value[name], name),
                    )
                )
            )
        elif in_live:
            findings.append(
                drift_line(
                    "%s.%s: present in the live file, absent from HEAD" % (key, shown)
                )
            )
        else:
            findings.append(
                drift_line(
                    "%s.%s: present in HEAD, absent from the live file" % (key, shown)
                )
            )
    return findings or None


def hook_drift(live, head, home):
    """Per-hook drift lines, plus whether an unnamed difference was left over."""
    live_set = set(command_hooks(live))
    head_set = set(command_hooks(head))
    findings, unnamed = [], False
    for pairs, phrasing in (
        (head_set - live_set, "%s hook %s is registered in HEAD but not in the live file"),
        (live_set - head_set, "%s hook %s is registered in the live file but not in HEAD"),
    ):
        for event, command in sorted(pairs):
            path = named_script(command, home)
            if path is None:
                unnamed = True
                continue
            findings.append(drift_line(phrasing % (event, os.path.basename(path))))
    return findings, unnamed


def check_live_matches_head(live, head, home):
    """Compare the wiring keys semantically — key order and formatting cannot
    matter, only whether a setting actually changed."""
    findings = []
    for key in WIRING_KEYS:
        live_value = live.get(key, MISSING)
        head_value = head.get(key, MISSING)
        if live_value == head_value:
            continue
        if key != "hooks":
            named = subkey_drift(key, live_value, head_value)
            # No sub-keys to name — one side stopped being an object, or is
            # absent entirely. The key-level line is still the honest answer.
            findings.extend(
                named
                or [drift_line('live "%s" differs from HEAD:settings.json' % key)]
            )
            continue
        named, unnamed = hook_drift(live, head, home)
        findings.extend(named)
        # A matcher, a timeout, or an unidentifiable command changed: the hooks
        # key really did drift, and saying so vaguely beats saying nothing.
        if unnamed or not named:
            findings.append(drift_line('live "hooks" differs from HEAD:settings.json'))
    return findings


def is_routed(settings, home):
    return any(
        launcher_hook(command, home) is not None
        for _, command in command_hooks(settings)
    )


def run_probe(launcher, checker):
    """(kind, reason) when the launcher is not healthy, None when it is.

    The launcher is started on its own process group so a hang can be killed as a
    whole: killing only the launcher would leave whatever it started running.
    """
    try:
        process = subprocess.Popen(
            [launcher, checker],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:  # missing, not executable, or no interpreter line (empty file)
        # Worded as what this test run could do, not as a claim about how Claude Code would start it.
        return KIND_NOT_RUNNING, "could not be started in a test run"
    try:
        code = process.wait(timeout=PROBE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass  # already gone
        process.wait()
        return KIND_NOT_RUNNING, "timed out after %d seconds" % PROBE_TIMEOUT_SECONDS
    if code == PROBE_OK_EXIT:
        return None
    kind = KIND_BLOCKING if code == PROBE_BLOCKING_EXIT else KIND_NOT_RUNNING
    return kind, "exited %d" % code


def check_launcher(home):
    """(finding lines, on-screen sentences) for the launcher probe."""
    hooks_dir = os.path.join(home, ".claude", "hooks")
    launcher = os.path.join(hooks_dir, LAUNCHER_NAME)
    checker = os.path.join(home, CHECKER_RELATIVE)
    if not os.path.exists(checker) or not os.access(checker, os.X_OK):
        state = "missing" if not os.path.exists(checker) else "not executable"
        return (
            ["%s the hook launcher could not be tested — %s is %s" % (PREFIX, checker, state)],
            [
                "The hook launcher could not be tested because hooks/lib/launcher-check.sh is %s."
                " Restore it with: %s." % (state, RESTORE_CHECKER)
            ],
        )
    result = run_probe(launcher, checker)
    if result is None:
        return [], []
    kind, reason = result
    if kind == KIND_BLOCKING:
        line = "%s the hook launcher is broken — %s %s, so the switchable hooks are blocking every command" % (
            PREFIX, launcher, reason)
        sentence = (
            "The hook launcher run-hook.sh is broken (%s) and is blocking every command."
            " Fix it from your own Terminal: %s."
            " If the committed copy is broken too, start one session with no hooks"
            " (claude --settings '{\"disableAllHooks\": true}') and repair it there."
            % (reason, RESTORE_LAUNCHER)
        )
    else:
        line = "%s the hook launcher is broken — %s %s, so the switchable hooks are not running" % (
            PREFIX, launcher, reason)
        sentence = (
            "The hook launcher run-hook.sh is broken (%s), so the switchable hooks are not running."
            " Ask Claude to repair it, or restore it yourself: %s." % (reason, RESTORE_LAUNCHER)
        )
    return [line], [sentence]


def local_time(seconds):
    return time.strftime(TIME_FORMAT, time.localtime(seconds))


def load_switches(home):
    """The hook_switches module, or None when it will not load. Bytecode is not
    written: importing must never leave a __pycache__ in the checkout."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.path.join(home, ".claude", "hooks", "lib"))
    try:
        import hook_switches

        for name in ("load_rules", "hook_switch", "all_off_until", "RulesUnreadable"):
            getattr(hook_switches, name)
        return hook_switches
    except Exception:
        return None


def check_switches(home):
    """(finding lines, on-screen sentences) for hooks that are switched off."""
    switches = load_switches(home)
    if switches is None:
        return (
            ["%s the hook switches could not be read — hooks/lib/hook_switches.py did not load" % PREFIX],
            [],
        )
    hooks_dir = os.path.join(home, ".claude", "hooks")
    now = int(time.time())
    lines, sentences, named = [], [], []
    try:
        rules = switches.load_rules(hooks_dir)
    except switches.RulesUnreadable:
        return (
            ["%s the hook switches could not be read — hooks/switch-rules.conf is missing or unreadable" % PREFIX],
            [],
        )
    # The IDs come from the rules file, never from listing the switches folder,
    # which can hold half-written temp files.
    for hook_id in sorted(rules):
        switch = switches.hook_switch(hooks_dir, hook_id, now, rules)
        if "own" not in switch.applies:
            continue
        if switch.kept_off:
            lines.append("%s %s is kept off until it is switched back on" % (PREFIX, hook_id))
            named.append("%s (kept off)" % hook_id)
        else:
            until = local_time(switch.own.until)
            lines.append("%s %s is switched off until %s" % (PREFIX, hook_id, until))
            named.append("%s (until %s)" % (hook_id, until))
    all_off = switches.all_off_until(hooks_dir, now)
    if all_off is not None:
        until = local_time(all_off)
        lines.append("%s all switchable hooks are switched off until %s" % (PREFIX, until))
        sentences.append(
            "All switchable hooks are switched off until %s. To turn them back on early,"
            " use /hook-dashboard or delete ~/.claude/hooks/state/switches/all." % until
        )
    # After the all-off sentence: the person reads the widest fact first.
    if named:
        sentences.append(
            "Switched off: %s. Use /hook-dashboard to switch them back on." % ", ".join(named)
        )
    return lines, sentences


def guarded(stage, *args):
    """A new check that fails is a silent no-op for itself and for nothing else."""
    try:
        return stage(*args)
    except Exception:
        return [], []


def check_drift(live, home):
    """(finding lines, no sentences). A HEAD copy that is not valid JSON skips
    only this comparison."""
    raw_head = os.environ.get("HEAD_SETTINGS") or ""
    if not raw_head:
        return [], []
    head = json.loads(raw_head)
    if not isinstance(head, dict):
        return [], []
    return check_live_matches_head(live, head, home), []


def main():
    home = os.environ.get("HOME") or ""
    if not home:
        return
    with open(sys.argv[1]) as handle:
        live = json.load(handle)
    if not isinstance(live, dict):
        return

    findings = check_registered_hooks_can_run(live, home)

    # Said on screen, not only to the model: nonempty means the output is JSON.
    on_screen = []
    if is_routed(live, home):
        for stage in (check_launcher, check_switches):
            lines, sentences = guarded(stage, home)
            findings.extend(lines)
            on_screen.extend(sentences)

    lines, _ = guarded(check_drift, live, home)
    findings.extend(lines)

    unique = []
    for line in findings:
        if line not in unique:
            unique.append(line)
    if on_screen:
        print(
            json.dumps(
                {
                    "systemMessage": " ".join(on_screen),
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": "\n".join(unique),
                    },
                }
            )
        )
        return
    for line in unique:
        print(line)


try:
    main()
except Exception:
    pass  # by contract: every internal failure is a silent no-op
sys.exit(0)
PY
exit 0
