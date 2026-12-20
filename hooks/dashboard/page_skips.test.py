#!/usr/bin/env python3
"""Tests for what the dashboard page shows about the skip record, in headless Chrome against the real server.py:
"Skipped N times in the last 30 days, last on <date and time>" under each hook that has a recorded skip, nothing
under one that has none, and the notes about an unreadable record, damaged lines and a failed clean-up.
Contract 2, "reading it on the dashboard". Chrome is driven by page_testkit.py; if it is missing every test here is
reported SKIPPED by name, and a skipped run writes no marker.
Run: /usr/bin/python3 -I hooks/dashboard/page_skips.test.py        (and again with Homebrew python3)

PAGE_UNDER_TEST=<path to an index.html> loads a different page, SERVER_UNDER_TEST=<path to a server.py> a different
server; a run against an override never writes a test marker. TEST_ONLY=<part>|<part> runs only the tests whose name
contains one of the parts. No script is called page_skips.py, so the commit guard does not run this suite for you:
run it by hand before each commit that touches the page's skip code.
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

PERIOD = 2592000
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
SKIPPED = '[data-role="skipped"]'
NOTE = "#skips-note"
UNREADABLE_RECORD = "The skip record could not be read"
CLEANUP_FAILED = "Old skip records could not be deleted"
SETTLE_SECONDS = 8


def this_period():
    return now_i() // PERIOD


def row(when, hook="doc-guard"):
    return "\t".join((str(when), hook, "own", "PreToolUse", "sess-1", "toolu_01")) + "\n"


def put_log(tree, number, text):
    folder = os.path.join(tree.hooks, "state", "skips")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "{}.log".format(number)), "a") as handle:
        handle.write(text)


def when_text(epoch):
    """The date and time the page must show for an epoch, in UTC (the tab is set to UTC)."""
    moment = time.gmtime(epoch)
    return "{} {}, {}:{:02d} {}".format(MONTHS[moment.tm_mon - 1], moment.tm_mday, moment.tm_hour % 12 or 12,
                                        moment.tm_min, "AM" if moment.tm_hour < 12 else "PM")


def in_utc(tab):
    tab.set_timezone("UTC")


def line_of(tab, hook_id):
    """(exists, visible, text) of a hook's skip line."""
    return tab.ev("(function(){var e=document.querySelector(%s); if(!e) return [false,false,null];"
                  "return [true, window.__t.visible(e), window.__t.text(e)];})()" % json.dumps(article_sel(hook_id, SKIPPED)))


def shown_line(tab, hook_id):
    exists, visible, text = line_of(tab, hook_id)
    return text if exists and visible else None


def note_of(tab):
    return top(tab, NOTE)


def served(srv, mutate):
    """A rule for start_intercept: the real GET /api/hooks body, changed by mutate(body); everything else unchanged."""
    def rule(method, path, post):
        if method == "GET" and path.split("?")[0] == "/api/hooks":
            body = srv.state()
            mutate(body)
            return ("fulfill", 200, body)
        return "continue"
    return rule


def two_hooks(tree):
    now = now_i()
    put_log(tree, this_period(), "".join(row(now - 1000 - i) for i in range(14)) + row(now - 50, "git-guard"))


# ------------------------------------------------------------------ the line under each hook

@test("line: 14 skips show 'Skipped 14 times in the last 30 days, last on <date and time>'; one skip shows '1 time'")
def _():
    with pk.with_page(prepare=two_hooks) as s, open_page(s, before=in_utc) as tab:
        api = s.state()["skips"]["by_id"]
        want_doc = "Skipped 14 times in the last 30 days, last on {}".format(when_text(api["doc-guard"]["last"]))
        want_git = "Skipped 1 time in the last 30 days, last on {}".format(when_text(api["git-guard"]["last"]))
        tab.wait("window.__t.text(document.querySelector(%s)) === %s" % (json.dumps(article_sel("doc-guard", SKIPPED)), json.dumps(want_doc)),
                 SETTLE_SECONDS, "doc-guard's line to read " + want_doc)
        expect(shown_line(tab, "doc-guard") == want_doc, shown_line(tab, "doc-guard"), "want", want_doc)
        expect(shown_line(tab, "git-guard") == want_git, shown_line(tab, "git-guard"), "want", want_git)


@test("line: a hook with no recorded skip shows no line at all, and no zero anywhere on the page")
def _():
    with pk.with_page(prepare=two_hooks) as s, open_page(s, before=in_utc) as tab:
        tab.wait("window.__t.qa(%s).some(function(e){return window.__t.visible(e);})" % json.dumps(article_sel("doc-guard", SKIPPED)),
                 SETTLE_SECONDS, "a skip line on the page")
        quiet = [h["id"] for h in s.state()["hooks"] if h["id"] not in ("doc-guard", "git-guard")]
        expect(len(quiet) >= 8, "weak fixture", quiet)
        for hook_id in quiet:
            exists, visible, text = line_of(tab, hook_id)
            expect(not visible and not text, hook_id, "shows a skip line:", text)
        body = tab.ev("document.body.innerText")
        expect("Skipped 0" not in body and "0 times" not in body, "the page shows a zero count of skips")
        expect(body.count("Skipped ") == 2, "want exactly two skip lines, the page says:", body.count("Skipped "))


@test("line: with nothing recorded at all, no hook has a line and the page says nothing is wrong")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        for hook in s.state()["hooks"]:
            expect(not shown_line(tab, hook["id"]), hook["id"], "shows a line")
        text = top_text(tab, NOTE)
        expect(UNREADABLE_RECORD not in text and CLEANUP_FAILED not in text and "damaged" not in text, text)


@test("line: a skip written while the page is open appears when the page looks again (window focus)")
def _():
    with pk.with_page() as s, open_page(s, before=in_utc) as tab:
        expect(shown_line(tab, "doc-guard") is None, "precondition: a line before any skip")
        last = now_i() - 5
        put_log(s.tree, this_period(), row(last))
        tab.ev("window.dispatchEvent(new Event('focus'))")
        want = "Skipped 1 time in the last 30 days, last on {}".format(when_text(last))
        tab.wait("window.__t.text(document.querySelector(%s)) === %s" % (json.dumps(article_sel("doc-guard", SKIPPED)), json.dumps(want)),
                 SETTLE_SECONDS, "the new skip line")


@test("line: a flip of one hook keeps every skip line; so does everything off, then on")
def _():
    with pk.with_page(prepare=two_hooks) as s, open_page(s, before=in_utc) as tab:
        tab.wait("!!window.__t.text(document.querySelector(%s))" % json.dumps(article_sel("doc-guard", SKIPPED)), SETTLE_SECONDS, "the line")
        first = shown_line(tab, "doc-guard")
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        wait_state(tab, "git-guard", "off")
        expect(shown_line(tab, "doc-guard") == first and shown_line(tab, "git-guard"), "a line vanished after one flip")
        tab.click("#all-off-button")
        tab.wait("document.getElementById('all-on-button') && !document.getElementById('all-on-button').hidden", SETTLE_SECONDS, "all-off")
        expect(shown_line(tab, "doc-guard") == first, "the line changed after switch-all:", shown_line(tab, "doc-guard"))


# ------------------------------------------------------------------ the note

@test("note: it says a skip means 'not checked', not 'would have been refused'")
def _():
    with pk.with_page(prepare=two_hooks) as s, open_page(s) as tab:
        item = top(tab, NOTE)
        expect(item is not None and item["visible"], "the skips note is not on screen:", item)
        text = item["text"]
        expect("not checked" in text, "does not say a skipped call was not checked:", text)
        expect("refus" in text and ("not mean" in text or "does not" in text), "does not say it is not a refusal:", text)


@test("note: it sits right under the refusal totals, with only the 'Check again' button between")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        order = tab.ev("(function(){var a=document.getElementById('counts-note'), n=document.querySelector(%s);"
                       "if(!a||!n) return null; var between=[]; for(var e=a.nextElementSibling; e && e!==n; e=e.nextElementSibling){between.push(e.id||e.tagName);}"
                       "return {found: !!(a.compareDocumentPosition(n) & 4), between: between};})()" % json.dumps(NOTE))
        expect(order is not None and order["found"], "no skips note after the counts note:", order)
        expect(all(x in ("P", "counts-retry") for x in order["between"]) and len(order["between"]) <= 1, order)


@test("note: a record that cannot be read says so, in the note, and no hook shows a skip line")
def _():
    def fifo(tree):
        put_log(tree, this_period() - 1, row(now_i() - 10))
        os.mkfifo(os.path.join(tree.hooks, "state", "skips", "{}.log".format(this_period())))
    with pk.with_page(prepare=fifo) as s, open_page(s) as tab:
        expect(s.state()["skips"]["status"] == "failed", "precondition: the server says failed")
        text = top_text(tab, NOTE)
        expect(UNREADABLE_RECORD in text, text)
        for hook in s.state()["hooks"]:
            expect(not shown_line(tab, hook["id"]), hook["id"], "shows a line from a record that failed")


@test("note: damaged lines are stated beside the totals: 1 line, 3 lines, and nothing when there are none")
def _():
    for count in (1, 3):
        def prepare(tree, count=count):
            put_log(tree, this_period(), row(now_i() - 10) + "".join("broken\n" for _ in range(count)))
        with pk.with_page(prepare=prepare) as s, open_page(s) as tab:
            expect(s.state()["skips"]["unreadable"] == count, s.state()["skips"])
            text = top_text(tab, NOTE)
            want = "{} line{} in the skip record {} damaged and {} left out".format(
                count, "" if count == 1 else "s", "was" if count == 1 else "were", "is" if count == 1 else "are")
            expect(want in text, "want", want, "in", text)
    with pk.with_page(prepare=two_hooks) as s, open_page(s) as tab:
        expect("damaged" not in top_text(tab, NOTE), top_text(tab, NOTE))


@test("note: a failed clean-up says 'Old skip records could not be deleted'; a good one says nothing")
def _():
    if os.geteuid() == 0:
        raise Skip("running as root: permissions do not stop it")

    def undeletable(tree):
        put_log(tree, this_period() - 2, row(now_i() - 100 * 86400))
        put_log(tree, this_period(), row(now_i() - 10))
        os.chmod(os.path.join(tree.hooks, "state", "skips"), 0o500)
    with pk.with_page(prepare=undeletable) as s, open_page(s) as tab:
        expect(s.state()["skips"]["cleanup"] == "failed", "precondition", s.state()["skips"])
        text = top_text(tab, NOTE)
        expect(CLEANUP_FAILED in text, text)
        expect(UNREADABLE_RECORD not in text, "a failed clean-up is not an unreadable record:", text)
    with pk.with_page(prepare=two_hooks) as s, open_page(s) as tab:
        expect(CLEANUP_FAILED not in top_text(tab, NOTE), top_text(tab, NOTE))


# ------------------------------------------------------------------ the page does not trust what it is sent

HOSTILE = "<img src=x onerror=\"document.title='pwned'\">"


def _nothing_injected(tab):
    expect(tab.ev("document.querySelectorAll('img').length") == 0, "an img element was built from the data")
    expect(tab.ev("document.title") != "pwned", "the page ran code from the data")
    expect(not tab.dialogs, "a dialog opened:", tab.dialogs)
    no_csp_or_console_problems(tab)


@test("hostile data: markup in a count, a time, a hook name or a state is shown as nothing or as plain text, never as elements")
def _():
    def evil(body):
        body["skips"] = {"status": "ready", "days": 30, "cleanup": HOSTILE, "unreadable": HOSTILE, "by_id": {
            "doc-guard": {"count": HOSTILE, "last": HOSTILE},
            "git-guard": {"count": 5, "last": HOSTILE},
            "worktree-guard": {"count": HOSTILE, "last": 1765000000},
            HOSTILE: {"count": 3, "last": 1765000000}}}
    with pk.with_page() as s:
        with open_page(s, before=lambda tab: (in_utc(tab), tab.start_intercept(served(s, evil)))) as tab:
            _nothing_injected(tab)
            for hook_id in ("doc-guard", "git-guard", "worktree-guard"):
                text = shown_line(tab, hook_id)
                expect(not text, hook_id, "shows a line built from data that is not a whole count and a time:", text)


@test("hostile data: a count of zero, a negative or fractional count and a failed record with counts shown anyway draw no line")
def _():
    def odd(body):
        body["skips"] = {"status": "ready", "days": 30, "cleanup": "ok", "unreadable": 0, "by_id": {
            "doc-guard": {"count": 0, "last": 1765000000}, "git-guard": {"count": -2, "last": 1765000000},
            "worktree-guard": {"count": 2.5, "last": 1765000000}, "merge-guard": {"count": 3, "last": None},
            "phase-guard": {"count": 3}, "judge-guard": None}}
    with pk.with_page() as s:
        with open_page(s, before=lambda tab: tab.start_intercept(served(s, odd))) as tab:
            for hook_id in ("doc-guard", "git-guard", "worktree-guard", "merge-guard", "phase-guard", "judge-guard"):
                expect(not shown_line(tab, hook_id), hook_id, "shows", shown_line(tab, hook_id))
            expect("Skipped 0" not in tab.ev("document.body.innerText"), "a zero count on the page")

    def failed_with_counts(body):
        body["skips"] = {"status": "failed", "cleanup": "ok", "days": 30, "unreadable": 0,
                         "by_id": {"doc-guard": {"count": 9, "last": 1765000000}}}
    with pk.with_page() as s:
        with open_page(s, before=lambda tab: tab.start_intercept(served(s, failed_with_counts))) as tab:
            expect(not shown_line(tab, "doc-guard"), "a failed record still shows a line:", shown_line(tab, "doc-guard"))
            expect(UNREADABLE_RECORD in top_text(tab, NOTE), top_text(tab, NOTE))


@test("hostile data: a body with no skips at all, or with skips of the wrong type, still draws every hook and says nothing wrong")
def _():
    def gone(body):
        body.pop("skips", None)

    def wrong(body):
        body["skips"] = "ready"
    for label, mutate in (("no skips key", gone), ("skips is a string", wrong)):
        with pk.with_page() as s:
            with open_page(s, before=lambda tab, mutate=mutate: tab.start_intercept(served(s, mutate))) as tab:
                n = tab.ev("document.querySelectorAll(%s).length" % json.dumps("#hook-list article[data-hook-id]"))
                expect(n == len(IDS), label, "drew", n, "hooks")
                no_csp_or_console_problems(tab)
                for hook_id in IDS:
                    expect(not shown_line(tab, hook_id), label, hook_id, "shows a line")


# ------------------------------------------------------------------ the look

CONTRAST_JS = r"""(function(sels){""" + pk.luminance_js() + r"""
  var worst={r:99,el:''}, n=0;
  sels.forEach(function(sel){ window.__t.qa(sel).forEach(function(e){
    if(!window.__t.visible(e)) return;
    var fg=rgba(getComputedStyle(e).color), bg=bgOf(e), a=fg[3];
    var fgm=[0,1,2].map(function(i){return fg[i]*a+bg[i]*(1-a);});
    var l1=lum(fgm), l2=lum(bg), r=(Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05); n++;
    if(r<worst.r) worst={r:r,el:sel};
  });});
  return {worst:worst,n:n};})"""


@test("look: the skip line and the note have readable text in light and dark (contrast 4.5:1), and the line is as small as the refusal count's")
def _():
    def with_damage(tree):
        two_hooks(tree)
        put_log(tree, this_period(), "broken\n")
    with pk.with_page(prepare=with_damage) as s, open_page(s) as tab:
        tab.wait("window.__t.qa(%s).some(function(e){return window.__t.visible(e);})" % json.dumps(article_sel("doc-guard", SKIPPED)),
                 SETTLE_SECONDS, "a skip line")
        for scheme in ("light", "dark"):
            tab.emulate_media(prefers_color_scheme=scheme)
            time.sleep(0.2)
            got = tab.ev(CONTRAST_JS + "([%s, %s])" % (json.dumps(ARTICLES + " " + SKIPPED), json.dumps(NOTE)))
            expect(got["n"] >= 3, scheme, "too little text found to judge:", got)
            expect(got["worst"]["r"] >= 4.5, scheme, "contrast {:.2f} on {}".format(got["worst"]["r"], got["worst"]["el"]))
        sizes = tab.ev("(function(){var a=document.querySelector(%s), b=document.querySelector(%s);"
                       "return [getComputedStyle(a).fontSize, getComputedStyle(b).fontSize];})()"
                       % (json.dumps(article_sel("doc-guard", SKIPPED)), json.dumps(article_sel("doc-guard", ".counter"))))
        expect(sizes[0] == sizes[1], "the skip line's text size differs from the refusal count's:", sizes)


@test("look: at phone width (375 px) nothing scrolls sideways with a skip line and a long note on screen")
def _():
    def long_note(tree):
        two_hooks(tree)
        put_log(tree, this_period(), "".join("broken\n" for _ in range(20)))
    with pk.with_page(prepare=long_note) as s, open_page(s, size=(375, 800)) as tab:
        tab.wait("window.__t.qa(%s).some(function(e){return window.__t.visible(e);})" % json.dumps(article_sel("doc-guard", SKIPPED)),
                 SETTLE_SECONDS, "a skip line")
        got = tab.ev("({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})")
        expect(got["scroll"] <= got["inner"], "sideways overflow:", got)


if __name__ == "__main__":
    pk.run_suite("page_skips", os.path.abspath(__file__))
