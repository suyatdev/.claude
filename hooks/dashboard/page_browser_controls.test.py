#!/usr/bin/env python3
"""Tests for four rough edges of the dashboard page, in headless Chrome against the real server.py: a hook's reason is
shown once (not twice), a "not working" hook with a live switch shows no switch, keyboard focus survives a flip, and a
failure message stays on screen when the page is scrolled. Sibling of page_browser.test.py (kept apart so neither
file outgrows its limit); Chrome is driven by page_testkit.py, clicks are real mouse events, keys are real key events.
Run: /usr/bin/python3 -I hooks/dashboard/page_browser_controls.test.py
(and again with Homebrew python3). If Chrome is missing every test here is reported SKIPPED by name, and so is the
summary; a skipped run writes no marker.

PAGE_UNDER_TEST=<path to an index.html> loads a different page, SERVER_UNDER_TEST=<path to a server.py> a different
server (to falsify the suite against the code as it was before a fix); a run against an override never writes a test
marker. TEST_ONLY=<part>|<part> runs only the tests whose name contains one of the parts.
"""

import importlib.util
import json
import os
import sys
import time

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page_testkit.py")
_spec = importlib.util.spec_from_file_location("page_testkit", _PATH)
pk = importlib.util.module_from_spec(_spec)
sys.modules["page_testkit"] = pk
_spec.loader.exec_module(pk)
kit = pk.kit
globals().update({k: v for k, v in vars(kit).items() if not k.startswith("__") and k not in ("main", "finish")})
globals().update({k: v for k, v in vars(pk).items() if not k.startswith("_") and k not in ("kit", "pk")})

WRITE_FAILED = "The switch could not be written, so nothing was changed."
FOCUS_SECONDS = 3
MUST_SHOW_REASON = ("orca", "checkpoint-before-modify", "create-worktree", "verify-hook-wiring")
MIN_NOT_WORKING = 5


def _switch(hook_id):
    return article_sel(hook_id, '[data-role="switch"]')


def _keep(hook_id):
    return article_sel(hook_id, 'button[data-action="keep"]')


def _active(tab):
    """A short description of what has keyboard focus, for a failure message."""
    return tab.ev("(function(){var e=document.activeElement; if(!e) return 'nothing'; var a=e.closest&&e.closest('article');"
                  "return e.tagName+(e.id?'#'+e.id:'')+(e.getAttribute('data-role')?'[data-role='+e.getAttribute('data-role')+']':'')"
                  "+(e.getAttribute('data-action')?'[data-action='+e.getAttribute('data-action')+']':'')"
                  "+(a?' in '+a.getAttribute('data-hook-id'):'')+(e.disabled?' (disabled)':'');})()")


def _focus(tab, selector):
    tab.ev("document.querySelector(%s).focus()" % json.dumps(selector))
    expect(tab.ev("document.activeElement === document.querySelector(%s)" % json.dumps(selector)),
           "precondition: could not give", selector, "the keyboard focus; focus is on", _active(tab))


def _expect_focus(tab, selector, after):
    """Within FOCUS_SECONDS the element matching `selector` (looked up afresh: the page may have rebuilt it) has focus."""
    try:
        tab.wait("document.activeElement === document.querySelector(%s)" % json.dumps(selector), FOCUS_SECONDS,
                 "keyboard focus on " + selector)
    except Fail:
        raise Fail("after {}, keyboard focus should be on {} but is on: {}".format(after, selector, _active(tab)))


def _flip_held(tab, key, hook_id, state):
    """Press `key` on the focused control with the POST held for 0.3 s (long enough for a browser to drop focus from a
    control that was disabled in flight), then let it through and wait for the hook to reach `state`."""
    tab.held[:] = []
    tab.key(key)
    deadline = time.time() + 5
    while not tab.held and time.time() < deadline:
        time.sleep(0.05)
    expect(tab.held, "the POST never reached the network after pressing", key)
    time.sleep(0.3)
    tab.release()
    wait_state(tab, hook_id, state, 8)


def _hold_posts(method, path, post):
    return "hold" if method == "POST" else "continue"


# ------------------------------------------------------------------ a reason is shown once

@test("reason once: for every hook with no switch, its kind_reason is on screen exactly once (state reason and no-switch note together)")
def _():
    with pk.with_page(prepare=real_tree) as s, open_page(s) as tab:
        api = {h["id"]: h for h in s.state()["hooks"]}
        covered = [i for i, h in api.items() if h["kind"] != "switchable"]
        expect(all(i in covered for i in MUST_SHOW_REASON), "weak fixture: the real catalog lacks one of", MUST_SHOW_REASON, "among", covered)
        records = snap(tab)
        for hook_id in covered:
            reason = api[hook_id]["kind_reason"]
            expect(reason, hook_id, "has no kind_reason in the catalog")
            text = " ".join(t for t in (shown(records[hook_id], "state-reason"), shown(records[hook_id], "cannot-switch")) if t)
            seen = text.count(plain(reason))
            expect(seen == 1, hook_id, "shows its reason", seen, "times (want 1):", text)


# ------------------------------------------------------------------ a hook that is not working shows no switch


def _broken_launcher(with_all_off):
    def prepare(tree):
        real_tree(tree)
        os.chmod(tree.p("hooks/run-hook.sh"), 0o644)  # the launcher cannot start: every routed hook is not working
        if with_all_off:
            tree.put_note("all", "until {}\n".format(kit.now_i() + 3600))
    return prepare


@test("not working: a hook the API reports not working shows no switch and no Keep off, and says why the switch is hidden, with or without an all-off note")
def _():
    for with_all_off in (False, True):
        label = "with an all-off note" if with_all_off else "without an all-off note"
        with pk.with_page(prepare=_broken_launcher(with_all_off)) as s, open_page(s) as tab:
            api = {h["id"]: h for h in s.state()["hooks"]}
            broken = [i for i, h in api.items() if h["can_switch"] and h["state"] == "not-working"]
            expect(len(broken) >= MIN_NOT_WORKING, label, "weak fixture: only", len(broken), "not-working hooks with a live switch:", broken)
            records = snap(tab)
            for hook_id in broken:
                rec = records[hook_id]
                expect(rec["sw"] is None, hook_id, label, "still shows a switch:", rec["sw"])
                expect(rec["keep"] is None, hook_id, label, "still shows Keep off:", rec["keep"])
                expect(shown(rec, "cannot-switch") == SWITCH_HIDDEN, hook_id, label, "cannot-switch shows", shown(rec, "cannot-switch"))
                expect(shown(rec, "state-reason") == plain(api[hook_id]["state_reason"]), hook_id, label, "state reason",
                       shown(rec, "state-reason"), "want", plain(api[hook_id]["state_reason"]))
                expect(shown(rec, "all-off-lock") is None, hook_id, label, "shows the all-off lock note:", shown(rec, "all-off-lock"))


# ------------------------------------------------------------------ keyboard focus survives a flip

@test("focus: a switch flipped by Space keeps keyboard focus when its request is slow, off and back on")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        tab.start_intercept(_hold_posts)
        sel = _switch("git-guard")
        _focus(tab, sel)
        _flip_held(tab, "Space", "git-guard", "off")
        _expect_focus(tab, sel, "turning git-guard off with Space")
        _flip_held(tab, "Space", "git-guard", "on")
        _expect_focus(tab, sel, "turning git-guard back on with Space")


@test("focus: 'Keep off' pressed with Enter hands keyboard focus to the hook's switch")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        _focus(tab, _keep("doc-guard"))
        tab.key("Enter")
        wait_state(tab, "doc-guard", "kept-off", 8)
        _expect_focus(tab, _switch("doc-guard"), "pressing Keep off on doc-guard")


@test("focus: the all-off button hands focus to 'Turn everything back on' and back again")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        _focus(tab, "#all-off-button")
        tab.key("Enter")
        tab.wait("window.__t.visible(document.querySelector('#all-off-banner'))", 8, "the all-off banner")
        _expect_focus(tab, "#all-on-button", "pressing Turn all off")
        tab.key("Enter")
        tab.wait("!window.__t.visible(document.querySelector('#all-off-banner'))", 8, "the banner to go")
        _expect_focus(tab, "#all-off-button", "pressing Turn everything back on")


# ------------------------------------------------------------------ the failure message stays on screen

@test("message: a failed flip on a scrolled page shows its message inside the window, on top of whatever is under it")
def _():
    def lock(tree):
        os.makedirs(tree.sw, mode=0o700, exist_ok=True)
        os.chmod(tree.sw, 0o500)
    height = 600
    with pk.with_page(prepare=lock) as s, open_page(s, size=(1280, height)) as tab:
        tab.click(_switch("live-handoff"))
        tab.wait("window.__t.text(document.querySelector('#message')).length > 0", 8, "the failure message")
        time.sleep(0.7)
        ledger = tab.ev("document.querySelector('.ledger').getBoundingClientRect().bottom")
        expect(ledger < 0, "precondition: the page must be scrolled past the top for this test to mean anything; the counts end at", ledger)
        expect(top_text(tab, "#message") == WRITE_FAILED, top_text(tab, "#message"))
        box = tab.ev("(function(){var m=document.querySelector('#message'), r=m.getBoundingClientRect(); var hit=document.elementFromPoint("
                     "r.left+r.width/2, r.top+r.height/2); return {top:r.top, bottom:r.bottom, inner:window.innerHeight,"
                     "hit:!!hit&&m.contains(hit)};})()")
        expect(box["inner"] == height, "the window is not", height, "high:", box["inner"])
        expect(box["top"] >= 0 and box["bottom"] <= box["inner"], "the message is off screen: top", box["top"], "bottom", box["bottom"], "window", box["inner"])
        expect(box["hit"], "something else covers the message's centre:", box)


if __name__ == "__main__":
    pk.run_suite("page_browser_controls", os.path.abspath(__file__))
