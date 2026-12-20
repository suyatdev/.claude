#!/usr/bin/env python3
"""Tests for the dashboard page running in headless Chrome against the real server.py (Contract 5, "the page", on
top of Contract 4's API). Chrome is driven over --remote-debugging-pipe by page_testkit.py; clicks are real mouse
events and typing is real text input. Run: /usr/bin/python3 -I hooks/dashboard/page_browser.test.py
(and again with Homebrew python3). If Chrome is missing every test here is reported SKIPPED, and so is the summary.

PAGE_UNDER_TEST=<path to an index.html> loads a different page (to falsify the suite against a stub); a run against
an override never writes a test marker, and neither does a run with skipped tests.
"""

import importlib.util
import json
import os
import re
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

# ------------------------------------------------------------------ the real catalog

@test("real catalog: every hook is drawn exactly once, in catalog order, inside its category section with title and blurb")
def _():
    cat = real_catalog()
    with pk.with_page(prepare=real_tree) as s, open_page(s) as tab:
        sections = tab.ev("window.__t.qa('#hook-list > section[data-category]').map(function(s){return {cat: s.getAttribute("
                          "'data-category'), text: window.__t.text(s), ids: window.__t.qa('article[data-hook-id]', s).map(function(a)"
                          "{return a.getAttribute('data-hook-id');})};})")
        expect([x["cat"] for x in sections] == [c["id"] for c in cat["categories"]], "sections", [x["cat"] for x in sections])
        for section, category in zip(sections, cat["categories"]):
            expect(plain(category["title"]) in section["text"] and plain(category["blurb"]) in section["text"],
                   "section", category["id"], "lacks its title or blurb")
            want = [h["id"] for h in cat["hooks"] if h["category"] == category["id"]]
            expect(section["ids"] == want, "hooks in", category["id"], section["ids"], "want", want)
        all_ids = tab.ev("window.__t.qa('article[data-hook-id]').map(function(a){return a.getAttribute('data-hook-id');})")
        expect(sorted(all_ids) == sorted(h["id"] for h in cat["hooks"]) and len(all_ids) == len(cat["hooks"]),
               "every catalog hook exactly once; drawn:", len(all_ids), "catalog:", len(cat["hooks"]))
        records = snap(tab)
        for hook in cat["hooks"]:
            rec = records[hook["id"]]
            expect(rec["roles"]["name"]["text"] == plain(hook["name"]), hook["id"], "name", rec["roles"]["name"]["text"])
            expect(rec["roles"]["summary"]["text"] == plain(hook["summary"]), hook["id"], "summary differs from the catalog")
            expect(rec["roles"]["summary"]["codes"] == code_spans(hook["summary"]), hook["id"], "code elements in the summary")
            expect(rec["roles"]["effect"]["text"] == EFFECT_WORDS[hook["effect"]], hook["id"], rec["roles"]["effect"]["text"])


@test("real catalog: zero console errors and zero CSP violations, and the page asks for nothing but / and /api/hooks")
def _():
    with pk.with_page(prepare=real_tree) as s, open_page(s) as tab:
        no_csp_or_console_problems(tab)
        base = "http://127.0.0.1:{}".format(s.port)
        for req in tab.requests:
            path = req["url"][len(base):] if req["url"].startswith(base) else None
            expect(path is not None, "a request left the dashboard's own origin:", req["url"])
            if "favicon" in path:
                continue
            expect(req["method"] == "GET" and path in ("/", "/api/hooks"), "unexpected request", req["method"], path)
        expect(not tab.dialogs, "the page opened a dialog:", tab.dialogs)
        expect(tab.ev("document.title.trim().length > 0"), "the page has no title")


@test("real catalog: the repair steps are on the page verbatim and the scope and counts notes say what the spec requires")
def _():
    with pk.with_page(prepare=real_tree) as s, open_page(s) as tab:
        repair = tab.ev("(function(){var e=document.querySelector('#repair'); return e ? e.textContent.replace(/\\s+/g,' ') : null;})()")
        expect(repair is not None, "no #repair element")
        for step in REPAIR_STEPS:
            expect(repair.count(step) == 1, "#repair must carry exactly once, verbatim:", step)
        scope = top_text(tab, "#scope-note")
        expect(re.search(r"every Claude session", scope, re.I) and re.search(r"\bMac\b", scope), "scope note:", scope)
        note = top_text(tab, "#counts-note")
        for pattern in (r"last 30 days", r"permission prompts?", r"only one hook"):
            expect(re.search(pattern, note, re.I), "the counts note lacks {!r}: {}".format(pattern, note))


@test("real catalog: every control is a native, labelled, keyboard-reachable control and the switches have distinct names")
def _():
    with pk.with_page(prepare=real_tree) as s, open_page(s) as tab:
        bad = tab.ev(r"""(function(){
          var T=window.__t, out=[], names=[];
          function nameOf(e){
            var l=e.getAttribute('aria-label'); if(l&&l.trim()) return l.trim();
            var by=e.getAttribute('aria-labelledby');
            if(by){var t=by.split(/\s+/).map(function(i){var n=document.getElementById(i);return n?n.textContent:'';}).join(' ').trim(); if(t) return t;}
            if(e.labels&&e.labels.length){var t2=T.text(e.labels[0]); if(t2) return t2;}
            if(e.tagName==='BUTTON'||e.tagName==='SUMMARY'){var t3=T.text(e); if(t3) return t3;}
            return '';
          }
          T.qa('button, input, select, summary, textarea').forEach(function(e){
            var n=nameOf(e);
            if(!n) out.push('unlabelled '+e.tagName+(e.id?'#'+e.id:'')+' '+(e.getAttribute('data-role')||''));
            if(e.tabIndex<0) out.push('not keyboard reachable '+e.tagName+' '+n);
            if(e.getAttribute('data-role')==='switch') names.push(n);
          });
          T.qa('[role=button],[role=checkbox],[role=link],[onclick]').forEach(function(e){out.push('fake control '+e.tagName);});
          var seen={}; names.forEach(function(n){ if(seen[n]) out.push('two switches are both called: '+n); seen[n]=1; });
          return out;})()""")
        expect(not bad, bad[:6])
        types = tab.ev("[document.querySelector('#search').type, document.querySelector('#category-filter').tagName,"
                       "document.querySelector('#blocks-only').type, document.querySelector('html').lang]")
        expect(types == ["search", "SELECT", "checkbox", "en"], types)


# ------------------------------------------------------------------ top of the page

def _api_counts(state):
    hooks = state["hooks"]
    tally = {"on": 0, "off": 0, "not-working": 0, "not-connected": 0, "outside": 0}
    for hook in hooks:
        tally["off" if hook["state"] in OFF_STATES else hook["state"]] += 1
    return tally


@test("summary: every state is drawn on its article, in plain distinct words, and the five counts equal the API's")
def _():
    with pk.with_page(prepare=state_variety) as s:
        want = _api_counts(s.state())
        expect(all(want.values()), "the fixture must hold every state at least once:", want)
        expect({h["state"] for h in s.state()["hooks"]} == {"on", "off", "kept-off", "not-working", "not-connected", "outside"},
               "fixture states", {h["state"] for h in s.state()["hooks"]})
        with open_page(s) as tab:
            for hid, rec in snap(tab).items():
                api = s.hooks()[hid]
                expect(rec["attrState"] == api["state"], hid, "data-state", rec["attrState"], "API", api["state"])
            got = {"on": top_text(tab, "#count-on"), "off": top_text(tab, "#count-off"),
                   "not-working": top_text(tab, "#count-not-working"), "not-connected": top_text(tab, "#count-not-connected"),
                   "outside": top_text(tab, "#count-outside")}
            expect(got == {k: str(v) for k, v in want.items()}, "counts", got, "want", want)
            words = {}
            for hid, rec in snap(tab).items():
                words.setdefault(rec["attrState"], set()).add(shown(rec, "state"))
            expect(all(len(v) == 1 and None not in v and "" not in v for v in words.values()), "state words", words)
            flat = [next(iter(v)) for v in words.values()]
            expect(len(set(flat)) == len(flat), "two states share one word:", words)
            expect(all(w.lower() != k for k, v in words.items() if "-" in k for w in v), "a state shows its raw id:", words)


@test("top: the test-copy banner is visible, with its words, only when the API says live is false")
def _():
    with pk.with_page(live=False) as s, open_page(s) as tab:
        item = top(tab, "#test-copy-banner")
        expect(item and item["visible"] and not item["hidden"], "a test copy must show the banner", item)
        expect(re.search(r"test copy", item["text"], re.I) and re.search(r"switches here change nothing", item["text"], re.I), item["text"])
    with pk.with_page(live=True) as s, open_page(s) as tab:
        expect(not top_visible(tab, "#test-copy-banner"), "the live dashboard must not show the test-copy banner")


@test("top: nothing off and no all-off note: all-off button shown with its words, all-on hidden, no banner, no message")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        item = top(tab, "#all-off-button")
        expect(item and item["visible"] and item["text"] == "Turn all off for 8 hours", item)
        expect(not top_visible(tab, "#all-on-button"), "all-on must be hidden when nothing is off")
        expect(not top_visible(tab, "#all-off-banner"), "the all-off banner must be hidden")
        expect(not top_text(tab, "#message") and not top_visible(tab, "#message"), "#message must be empty and hidden")
        expect(tab.ev("document.querySelector('#message').getAttribute('role')") == "alert", "#message needs role=alert")
        expect(not top_visible(tab, "#unlisted"), "#unlisted must be hidden when nothing is unlisted")


@test("top: with a hook off by its own note, all-on appears, all-off stays, and there is no all-off banner")
def _():
    with pk.with_page(prepare=lambda t: t.put_note("git-guard", "until {}\n".format(kit.now_i() + 600))) as s, open_page(s) as tab:
        item = top(tab, "#all-on-button")
        expect(item and item["visible"] and item["text"] == "Turn everything back on", item)
        expect(top_visible(tab, "#all-off-button") and not top_visible(tab, "#all-off-banner"), "all-off button/banner wrong")


@test("all-off: banner says until when, every switch and keep button is disabled with 'Turn everything back on first'")
def _():
    until = kit.now_i() + 3600
    with pk.with_page(prepare=lambda t: t.put_note("all", "until {}\n".format(until))) as s, open_page(s) as tab:
        banner = top(tab, "#all-off-banner")
        expect(banner and banner["visible"] and re.search(r"Back on at \d{1,2}:\d{2}\s?[AP]M", banner["text"]), banner)
        expect(top_visible(tab, "#all-on-button") and not top_visible(tab, "#all-off-button"), "button visibility under all-off")
        switchable = 0
        for hid, rec in snap(tab).items():
            api = s.hooks()[hid]
            if api["can_switch"]:
                switchable += 1
                expect(rec["sw"] and rec["sw"]["disabled"], hid, "its switch must be disabled while all-off is on")
                expect(shown(rec, "all-off-lock") == "Turn everything back on first", hid, rec["roles"]["all-off-lock"])
                expect(rec["keep"] is None or rec["keep"]["disabled"], hid, "its keep button must be disabled")
            else:
                expect(rec["sw"] is None, hid, "an unswitchable hook must have no switch")
        expect(switchable >= 5, "the fixture should hold several switchable hooks", switchable)


@test("all-off: with the note on disk, a click on a disabled switch changes nothing and sends no request")
def _():
    with pk.with_page(prepare=lambda t: t.put_note("all", "until {}\n".format(kit.now_i() + 3600))) as s, open_page(s) as tab:
        before = len(tab.requests)
        expect(snap(tab)["git-guard"]["sw"]["disabled"], "the switch must be disabled while all-off is on")
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        time.sleep(0.5)
        expect(len(tab.posts()) == 0 and s.tree.note("git-guard") is None, "a disabled switch must do nothing")
        expect(len(tab.requests) == before, "a disabled switch made requests", tab.requests[before:])


@test("unlisted: a registered script with no catalog entry is listed on the page, and the box is hidden otherwise")
def _():
    def add(tree):
        settings = tree.settings()
        settings["hooks"]["PreToolUse"][0]["hooks"].append(kit.cmd(kit.routed("mystery-script.sh")))
        tree.write_settings(settings)
        tree.put("hooks/mystery-script.sh", "#!/bin/bash\nexit 0\n", 0o755)
    with pk.with_page(prepare=add) as s, open_page(s) as tab:
        want = s.state()["unlisted"]
        expect(want == ["mystery-script.sh"], "fixture unlisted", want)
        item = top(tab, "#unlisted")
        expect(item and item["visible"] and "mystery-script.sh" in item["text"], item)


# ------------------------------------------------------------------ per hook

@test("hooks: switch, keep, cannot-switch, reason and logging-only notes match the API for every hook")
def _():
    with pk.with_page(prepare=state_variety) as s, open_page(s) as tab:
        api = s.hooks()
        expect(any(not h["can_switch"] for h in api.values()) and any(h["can_keep_off"] for h in api.values()), "weak fixture")
        expect(any(h["can_switch"] and h["state"] == "not-working" for h in api.values()), "weak fixture: no not-working hook with a live switch")
        for hid, rec in snap(tab).items():
            hook = api[hid]
            # A not-working hook is never offered a switch: "not working" outranks "off", so a flip would spring back unseen.
            offered = hook["can_switch"] and hook["state"] != "not-working"
            if hook["can_switch"] and not offered:
                expect(rec["sw"] is None and rec["keep"] is None, hid, "a not-working hook offers no switch and no Keep off", rec["sw"], rec["keep"])
                expect(shown(rec, "cannot-switch") == SWITCH_HIDDEN, hid, "cannot-switch shows", shown(rec, "cannot-switch"))
            elif hook["can_switch"]:
                sw = rec["sw"]
                expect(sw and sw["tag"] == "INPUT" and sw["type"] == "checkbox" and sw["roleAttr"] == "switch" and sw["visible"],
                       hid, "needs a visible <input type=checkbox role=switch data-role=switch>", sw)
                expect(sw["checked"] == (hook["state"] not in OFF_STATES), hid, "checked is", sw["checked"], "for state", hook["state"])
                expect(rec["roles"]["cannot-switch"] is None or not rec["roles"]["cannot-switch"]["visible"], hid, "cannot-switch shown")
            else:
                expect(rec["sw"] is None and rec["keep"] is None, hid, "no switch and no keep button when it cannot be switched")
                expect(shown(rec, "cannot-switch") == hook["cannot_switch_reason"], hid, "cannot-switch shows", shown(rec, "cannot-switch"))
            wants_keep = offered and hook["can_keep_off"] and hook["state"] != "kept-off"
            expect((rec["keep"] is not None and rec["keep"]["visible"]) == wants_keep, hid, "keep button", rec["keep"], "can_keep_off", hook["can_keep_off"], hook["state"])
            if wants_keep:
                expect(rec["keep"]["text"] == "Keep off" and not rec["keep"]["disabled"], hid, rec["keep"])
            reason = shown(rec, "state-reason")
            expect(reason == (hook["state_reason"] or None), hid, "state-reason", reason, "want", hook["state_reason"])
            expect((shown(rec, "logging-only") is not None) == hook["logging_only"], hid, "logging-only note")
            expect(shown(rec, "all-off-lock") is None, hid, "all-off lock shown without an all-off note")
            expect((shown(rec, "back-on") is not None) == (hook["state"] in OFF_STATES), hid, "back-on note for state", hook["state"])
        expect(api["worktree-guard"]["logging_only"], "the fixture's worktree-guard must be logging only")


@test("hooks: an unswitchable hook whose cannot_switch_reason is empty shows its kind_reason instead")
def _():
    with pk.with_page() as s:
        body = dict(s.state())
        body["hooks"] = [dict(h, can_switch=False, can_keep_off=False, cannot_switch_reason="", kind_reason="KIND-REASON-TEXT")
                         if h["id"] == "git-guard" else h for h in body["hooks"]]
        with open_page(s, before=lambda tab: tab.start_intercept(lambda m, path, post: ("fulfill", 200, body))) as tab:
            rec = snap(tab)["git-guard"]
            expect(shown(rec, "cannot-switch") == "KIND-REASON-TEXT" and rec["sw"] is None and rec["keep"] is None, rec["roles"]["cannot-switch"], rec["sw"])


@test("hooks: worktree-guard in log mode says it records what it would block and blocks nothing; in deny mode it does not")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        note = shown(snap(tab)["worktree-guard"], "logging-only")
        expect(note and re.search(r"records?|writes? down|logs?", note, re.I) and re.search(r"block(s)? nothing", note, re.I), note)
    with pk.with_page(settings=kit.default_settings({"WORKTREE_GUARD_MODE": "deny"})) as s, open_page(s) as tab:
        expect(shown(snap(tab)["worktree-guard"], "logging-only") is None, "deny mode must not show the logging-only note")


@test("hooks: 'Back on at <time>' for a timed note, 'tomorrow' only when the date differs, and a kept-off hook says it stays off")
def _():
    for want_hour, tomorrow in ((20, True), (8, False)):
        zone, offset = pk.zone_for_local_hour(want_hour)
        until = kit.now_i() + (28000 if tomorrow else 600)
        expect((pk.local_clock(until, offset)[1] != pk.local_clock(kit.now_i(), offset)[1]) == tomorrow, "bad fixture arithmetic")
        with pk.with_page(prepare=lambda t: (t.put_note("git-guard", "until {}\n".format(until)), t.put_note("doc-guard", "keep\n"))) as s:
            with open_page(s, before=lambda tab: tab.set_timezone(zone)) as tab:
                rec = snap(tab)
                text = shown(rec["git-guard"], "back-on")
                clock = pk.local_clock(s.hooks()["git-guard"]["off_until"], offset)[0]
                expect(text and "Back on at" in text, "back-on text", text)
                expect(re.sub(r"\s", " ", clock) in re.sub(r"\s", " ", text), "back-on shows", text, "want the time", clock, "in", zone)
                expect(("tomorrow" in text.lower()) == tomorrow, "'tomorrow' wrong in", text, "zone", zone)
                kept = shown(rec["doc-guard"], "back-on")
                expect(kept and re.search(r"stays? off", kept, re.I) and re.search(r"turn(ed)? (it )?back on", kept, re.I)
                       and "Back on at" not in kept, "kept-off note:", kept)


@test("hooks: opening a hook by keyboard shows when, details, examples, if-off and the one-time way past; closed shows none")
def _():
    def mutate(cat):
        git = hook_of(cat, "git-guard")
        git.update(when="Before every shell command.", bypass="Say `git-guard quiet` once.",
                   details=["First detail paragraph.", "Second detail with `code` in it."], if_off="Nothing stops a bad commit.",
                   examples=[{"title": "Example one", "you_or_claude": "You type X.", "hook": "It says no.", "result": "Stopped."},
                             {"title": "Example two", "you_or_claude": "Claude runs Y.", "hook": "It asks.", "result": "Allowed after asking."}])
    with pk.with_page(catalog=fixture_catalog(mutate)) as s, open_page(s) as tab:
        before = snap(tab)["git-guard"]
        expect(not any(d["visible"] for d in before["details"]) and not any(e["visible"] for e in before["examples"]),
               "details and examples must be hidden until the hook is opened")
        expect(not (before["roles"]["if-off"] or {}).get("visible") and not (before["roles"]["bypass"] or {}).get("visible"), "if-off/bypass visible while closed")
        toggle = article_sel("git-guard", "summary, button[aria-expanded]")
        tab.ev("document.querySelector(%s).focus()" % json.dumps(toggle))
        tab.key("Enter")
        tab.wait("(function(){var t=document.querySelector(%s); return t.tagName==='SUMMARY' ? t.parentElement.open : t.getAttribute('aria-expanded')==='true';})()" % json.dumps(toggle), 5, "the hook to open on Enter")
        rec = snap(tab)["git-guard"]
        body = " ".join([d["text"] for d in rec["details"]] + [e["text"] for e in rec["examples"]] +
                        [(rec["roles"][r] or {}).get("text", "") for r in ("if-off", "bypass")])
        expect(tab.ev("window.__t.text(document.querySelector(%s))" % json.dumps(article_sel("git-guard"))).count("Before every shell command") >= 1, "the 'when' text is not shown")
        expect(all(d["visible"] for d in rec["details"]) and plain("First detail paragraph.") in body and plain("Second detail with `code` in it.") in body, "details", rec["details"])
        expect(len(rec["examples"]) == 2 and all(e["visible"] for e in rec["examples"]), "one [data-role=example] per example", rec["examples"])
        for example, want in zip(rec["examples"], ({"title": "Example one", "you": "You type X.", "hook": "It says no.", "result": "Stopped."},
                                                   {"title": "Example two", "you": "Claude runs Y.", "hook": "It asks.", "result": "Allowed after asking."})):
            for label, value in (("You or Claude:", want["you"]), ("The hook:", want["hook"]), ("Result:", want["result"])):
                expect(label in example["text"] and value in example["text"], "example lacks", label, value, "in", example["text"])
            expect(want["title"] in example["text"], "example title", example["text"])
        expect("While it is off" in rec["roles"]["if-off"]["text"] and "Nothing stops a bad commit." in rec["roles"]["if-off"]["text"], rec["roles"]["if-off"])
        expect("One-time way past it" in rec["roles"]["bypass"]["text"] and "Say git-guard quiet once." in rec["roles"]["bypass"]["text"], rec["roles"]["bypass"])
        expect(rec["roles"]["bypass"]["codes"] == 1, "a backticked span in bypass must be one <code>")
        other = snap(tab)["doc-guard"]
        expect(other["roles"]["bypass"] is None or not other["roles"]["bypass"]["visible"], "a hook with no bypass must not show the heading")


# ------------------------------------------------------------------ catalog text is data, never markup

@test("safe text: markup in catalog text shows as literal text, backticks become exactly one <code> each, a lone one stays")
def _():
    evil = '<img src=x onerror="window.__xss=1"> <script>window.__xss=2</script> <b>bold</b>'

    def mutate(cat):
        git = hook_of(cat, "git-guard")
        git.update(name="Name " + evil, summary="Runs `git commit` and `git push` " + evil + " then `" + evil + "` and a ` lone " + evil,
                   when="When " + evil, if_off="Off " + evil, bypass="Way " + evil, details=["Para " + evil],
                   examples=[{"title": "T " + evil, "you_or_claude": "Y " + evil, "hook": "H " + evil, "result": "R " + evil}])
        cat["categories"][0].update(title="Title " + evil, blurb="Blurb `code` " + evil)
        hook_of(cat, "gamma-app")["kind_reason"] = "Outside " + evil
    with pk.with_page(catalog=fixture_catalog(mutate)) as s, open_page(s) as tab:
        expect(tab.ev("document.querySelectorAll('img').length") == 0, "an <img> element exists: catalog text was parsed as markup")
        expect(tab.ev("document.querySelectorAll('script').length") == 1 and tab.ev("window.__xss") is None, "a script ran or was added")
        expect(tab.ev("document.querySelectorAll('#hook-list b, #hook-list i').length") == 0, "<b> from catalog text became an element")
        rec = snap(tab)["git-guard"]
        summary = "Runs `git commit` and `git push` " + evil + " then `" + evil + "` and a ` lone " + evil
        expect(rec["roles"]["summary"]["text"] == plain(summary), "summary shows", rec["roles"]["summary"]["text"])
        expect(rec["roles"]["summary"]["codes"] == 3, "three backticked spans must be three <code> elements, got", rec["roles"]["summary"]["codes"])
        expect(tab.ev("Array.prototype.map.call(document.querySelectorAll(%s + ' [data-role=summary] code'), function(c){return c.textContent;})" % json.dumps(article_sel("git-guard"))) == ["git commit", "git push", evil], "code contents")
        expect(rec["roles"]["name"]["text"] == "Name " + evil, "name must show literally:", rec["roles"]["name"]["text"])
        page_text = tab.ev("document.body.textContent")
        for piece in (evil, "Para " + evil, "T " + evil, "Y " + evil, "R " + evil, "Way " + evil, "Off " + evil, "Title " + evil, "Outside " + evil):
            expect(piece in re.sub(r"\s+", " ", page_text), "catalog text not shown literally:", piece[:50])
        expect(tab.ev("document.querySelector('section[data-category]').textContent").count("code") >= 1, "category blurb lost")
        no_csp_or_console_problems(tab)


# ------------------------------------------------------------------ counts

@test("counts: while counting every count is empty (not 0) and the note says so; when ready the counts and totals appear")
def _():
    with pk.with_page(prepare=lambda t: (write_refusals(t), block_fifo(t))) as s:
        if s.state()["counts"]["status"] != "counting":
            raise Skip("the counter did not block on a FIFO, so 'counting' cannot be held")
        with open_page(s, settle=False) as tab:
            rec = snap(tab)
            expect(all(r["roles"]["count"] is not None and r["roles"]["count"]["raw"].strip() == "" for r in rec.values()),
                   "while counting, [data-role=count] must be empty, not 0")
            note = top_text(tab, "#counts-note")
            expect(re.search(r"counting", note, re.I) and re.search(r"progress", note, re.I) and not re.search(r"\b0\b", note), note)
            fifo = os.path.join(s.tree.projects, "-p", "blocker.jsonl")
            deadline, fd = time.time() + 5, None
            while fd is None and time.time() < deadline:
                try:
                    fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                except OSError:
                    time.sleep(0.05)
            expect(fd is not None, "the counter never opened the FIFO")
            os.close(fd)
            wait_counts_ready(s)
            tab.wait("document.querySelector('[data-hook-id=\"git-guard\"] [data-role=count]').textContent.trim() !== ''", 12, "the page to poll and pick up the counts (every 5 s)")
            counts = s.state()["counts"]
            expect(counts["by_id"] == {"git-guard": 5, "doc-guard": 2} and counts["undated"] == 2 and counts["unattributed"] == 3, counts)
            rec = snap(tab)
            expect(rec["git-guard"]["roles"]["count"]["text"] == "5" and rec["doc-guard"]["roles"]["count"]["text"] == "2", "counts shown")
            expect(all(r["roles"]["count"]["text"] == "0" for h, r in rec.items() if h not in ("git-guard", "doc-guard")), "a ready hook with no refusals shows 0")
            note = top_text(tab, "#counts-note")
            for label, number in (("total", counts["total"]), ("undated", counts["undated"]), ("unattributed", counts["unattributed"])):
                expect(re.search(r"(?<!\d){}(?!\d)".format(number), note), "the ready note must give", label, number, "in:", note)


@test("counts: a count that failed says counting failed and shows no numbers")
def _():
    def broken(tree):
        tree.put("hooks/dashboard/block_counts.py", "DAYS = 30\n\ndef count_refusals(*args, **kwargs):\n    raise RuntimeError('boom')\n")
    with pk.with_page(prepare=broken) as s:
        wait_counts_ready(s, "failed")
        with open_page(s, settle=False) as tab:
            note = top_text(tab, "#counts-note")
            expect(re.search(r"failed", note, re.I) and not re.search(r"\b0\b", note), note)
            expect(all(r["roles"]["count"]["raw"].strip() == "" for r in snap(tab).values()), "failed counts must be empty, not 0")


def _counting_stub(tab, state):
    body = dict(state, counts={"status": "counting", "days": 30, "total": None, "by_id": {}, "undated": None, "unattributed": None})
    tab.start_intercept(lambda method, path, post: ("fulfill", 200, body))


@test("counts: while counting the page re-reads about every 5 s and, after 2 minutes, stops and offers one 'Check again'")
def _():
    # Time runs 60x faster in the page (timers, Date, performance.now) so two minutes pass in two seconds.
    speed = ("(function(){var F=60,R=Date,t0=R.now(),st=window.setTimeout,si=window.setInterval,pn=performance.now.bind(performance);"
             "window.setTimeout=function(f,ms){return st.apply(window,[f,(ms||0)/F].concat([].slice.call(arguments,2)));};"
             "window.setInterval=function(f,ms){return si.apply(window,[f,(ms||0)/F].concat([].slice.call(arguments,2)));};"
             "function now(){return t0+(R.now()-t0)*F;}"
             "class FD extends R{constructor(...a){if(a.length===0)super(now());else super(...a);} static now(){return now();}}"
             "window.Date=FD;performance.now=function(){return pn()*F;};})();")
    with pk.with_page() as s:
        state = s.state()
        chrome = pk.shared_chrome()
        tab = chrome.new_tab()
        try:
            tab.send("Page.addScriptToEvaluateOnNewDocument", {"source": speed})
            _counting_stub(tab, state)
            tab.goto("http://127.0.0.1:{}/".format(s.port))
            tab.wait("document.querySelectorAll(%r).length > 0" % ARTICLES, 10, "the stubbed page to draw")
            tab.wait("window.__t.visible(document.querySelector('#counts-retry'))", 12, "the retry button after two (accelerated) minutes")
            time.sleep(1.5)
            polls = len(tab.api_gets())
            expect(15 <= polls <= 30, "about 24 re-reads fit in two minutes at one per 5 s, saw", polls)
            time.sleep(3)
            expect(len(tab.api_gets()) == polls, "the page kept polling after giving up")
            item = top(tab, "#counts-retry")
            expect(item["text"] == "Check again", item)
            tab.click("#counts-retry")
            time.sleep(1)
            expect(len(tab.api_gets()) == polls + 1, "'Check again' must re-read exactly once, saw", len(tab.api_gets()) - polls)
            time.sleep(2)
            expect(len(tab.api_gets()) == polls + 1, "nothing may repeat after 'Check again'")
        finally:
            tab.close()


@test("refresh: with nothing counting and no timer pending, the page makes no requests of its own for 7 seconds")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        before = len(tab.requests)
        time.sleep(7)
        expect(len(tab.requests) == before, "unexpected background requests:", tab.requests[before:])


@test("refresh: a window focus and a visibilitychange to visible each re-read the state; one to hidden does not")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        n = len(tab.api_gets())
        s.tree.put_note("git-guard", "until {}\n".format(kit.now_i() + 600))
        tab.ev("window.dispatchEvent(new Event('focus'))")
        wait_state(tab, "git-guard", "off", 5)
        expect(len(tab.api_gets()) == n + 1, "focus must cause exactly one re-read, saw", len(tab.api_gets()) - n)
        s.tree.put_note("doc-guard", "keep\n")
        tab.ev("document.dispatchEvent(new Event('visibilitychange', {bubbles: true}))")
        wait_state(tab, "doc-guard", "kept-off", 5)
        expect(len(tab.api_gets()) == n + 2, "visibilitychange must cause exactly one re-read")
        tab.ev("Object.defineProperty(document, 'visibilityState', {configurable: true, get: function(){return 'hidden';}});"
               "document.dispatchEvent(new Event('visibilitychange', {bubbles: true}))")
        time.sleep(1)
        expect(len(tab.api_gets()) == n + 2, "becoming hidden must not re-read")


def _timers(notes):
    """(expiry epoch per note name, a prepare() that writes the notes); notes are (name, seconds ahead)."""
    untils = {name: kit.now_i() + ahead for name, ahead in notes}

    def put(tree):
        for name, until in untils.items():
            tree.put_note(name, "until {}\n".format(until))
    return untils, put


@test("refresh: a hook's own timer running out re-reads once at about (until - now) + 1 s, then nothing repeats")
def _():
    untils, put = _timers([("git-guard", 5)])
    with pk.with_page(prepare=put) as s, open_page(s, check_states=False) as tab:
        for _again in range(2):  # each re-read replaces the pending timer: two more must not mean two timer reads
            tab.ev("window.dispatchEvent(new Event('focus'))")
        wait_state(tab, "git-guard", "on", 12)
        until = untils["git-guard"]
        gets = [r["wall"] for r in tab.api_gets()]
        expect(len(gets) == 4, "want the load read, 2 focus reads and exactly one timer read, saw", len(gets))
        expect(until <= gets[3] <= until + 3.2, "the timer read came {:.1f}s after the expiry; want within (0, 3]".format(gets[3] - until))
        time.sleep(3)
        expect(len(tab.api_gets()) == 4, "no timer is pending after the last note ran out; the page kept reading")


@test("refresh: the nearest of several timers is used, and a new timer is set after each re-read (one at a time)")
def _():
    untils, put = _timers([("git-guard", 3), ("doc-guard", 8)])
    with pk.with_page(prepare=put) as s, open_page(s, check_states=False) as tab:
        wait_state(tab, "git-guard", "on", 8)
        wait_state(tab, "doc-guard", "on", 14)
        gets = [r["wall"] for r in tab.api_gets()]
        expect(len(gets) == 3, "load + one read per timer expected, saw", len(gets))
        expect(untils["git-guard"] <= gets[1] <= untils["git-guard"] + 3.2, "first timer read at", gets[1] - untils["git-guard"])
        expect(untils["doc-guard"] <= gets[2] <= untils["doc-guard"] + 3.2, "second timer read at", gets[2] - untils["doc-guard"])


@test("refresh: the all-off note running out clears the banner by itself")
def _():
    untils, put = _timers([("all", 4)])
    with pk.with_page(prepare=put) as s, open_page(s, check_states=False) as tab:
        expect(top_visible(tab, "#all-off-banner"), "the banner must show while the note is valid")
        tab.wait("!window.__t.visible(document.querySelector('#all-off-banner'))", 12, "the banner to go once the note ran out")
        expect(top_visible(tab, "#all-off-button"), "all-off button returns")
        expect(not any(r["sw"]["disabled"] for r in snap(tab).values() if r["sw"]), "switches must be enabled again")


# ------------------------------------------------------------------ filters

def _filter_catalog():
    def mutate(cat):
        for index, hook in enumerate(cat["hooks"]):
            hook.update(name="Hook number {}".format(index), summary="Plain summary {}.".format(index), details=["Plain detail {}.".format(index)])
        hook_of(cat, "git-guard")["name"] = "Zebra Keeper"
        hook_of(cat, "doc-guard").update(summary="Counts okapi herds.", effect="asks")
        hook_of(cat, "phase-guard").update(details=["The quokka is hidden here."], effect="reminds")
        hook_of(cat, "merge-guard")["effect"] = "works-quietly"
    return fixture_catalog(mutate)


def _visible_ids(tab):
    return tab.ev("window.__t.qa('#hook-list article[data-hook-id]').filter(function(a){return !a.hasAttribute('hidden');}).map(function(a){return a.getAttribute('data-hook-id');})")


def _visible_sections(tab):
    return tab.ev("window.__t.qa('#hook-list > section[data-category]').filter(function(s){return window.__t.visible(s);}).map(function(s){return s.getAttribute('data-category');})")


@test("filter: the search matches name, summary, details and id, ignoring case, hides the rest and empty sections")
def _():
    with pk.with_page(catalog=_filter_catalog()) as s, open_page(s) as tab:
        words = {h: r["roles"]["effect"]["text"] for h, r in snap(tab).items()}
        expect([words[h] for h in ("git-guard", "doc-guard", "phase-guard", "merge-guard")] == ["Blocks", "Asks first", "Reminds", "Works quietly"], words)
        total = len(_visible_ids(tab))
        expect(total == 13 and _visible_sections(tab) == ["safety", "other"], "all hooks and both sections start visible", total)
        for text, want in (("zebra", ["git-guard"]), ("OKAPI", ["doc-guard"]), ("QuOkKa", ["phase-guard"]), ("JUDGE-GUARD", ["judge-guard"]),
                           ("gamma-app", ["gamma-app"])):
            tab.type_into("#search", text)
            tab.wait("window.__t.qa('#hook-list article[data-hook-id]').filter(function(a){return !a.hasAttribute('hidden');}).length === %d" % len(want), 5, "the filter to apply: " + text)
            expect(_visible_ids(tab) == want, "search", text, "shows", _visible_ids(tab), "want", want)
        expect(_visible_sections(tab) == ["other"], "a section with no visible hook must be hidden", _visible_sections(tab))
        tab.type_into("#search", "nothing-matches-this-xyz")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').every(function(a){return a.hasAttribute('hidden');})", 5, "no match")
        expect(_visible_sections(tab) == [], "every section must be hidden when nothing matches")
        tab.type_into("#search", "")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').every(function(a){return !a.hasAttribute('hidden');})", 5, "clearing the search")
        expect(_visible_sections(tab) == ["safety", "other"], "clearing the search restores the sections")


@test("filter: the category menu starts at All (value empty), lists each category in order, and narrows the list")
def _():
    with pk.with_page(catalog=_filter_catalog()) as s, open_page(s) as tab:
        options = tab.ev("Array.prototype.map.call(document.querySelector('#category-filter').options, function(o){return [o.value, o.textContent.trim()];})")
        expect(options[0][0] == "" and options[0][1] == "All" and [o[0] for o in options[1:]] == ["safety", "other"], options)
        expect(options[1][1] == "Safety" and options[2][1] == "Other", "option labels are the category titles", options)
        tab.ev("(function(){var s=document.querySelector('#category-filter'); s.value='other'; s.dispatchEvent(new Event('change',{bubbles:true}));})()")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').filter(function(a){return !a.hasAttribute('hidden');}).length === 2", 5, "the category filter")
        expect(_visible_ids(tab) == ["gamma-app", "delta-idle"] and _visible_sections(tab) == ["other"], _visible_ids(tab))
        tab.ev("(function(){var s=document.querySelector('#category-filter'); s.value=''; s.dispatchEvent(new Event('change',{bubbles:true}));})()")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').every(function(a){return !a.hasAttribute('hidden');})", 5, "All")


@test("filter: 'only hooks that block' keeps just effect=blocks, and works together with search and category")
def _():
    with pk.with_page(catalog=_filter_catalog()) as s, open_page(s) as tab:
        blockers = [h["id"] for h in _filter_catalog()["hooks"] if h["effect"] == "blocks"]
        expect(0 < len(blockers) < 13, "fixture needs a mix of effects")
        tab.click("#blocks-only")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').filter(function(a){return !a.hasAttribute('hidden');}).length === %d" % len(blockers), 5, "blocks-only")
        expect(_visible_ids(tab) == blockers, _visible_ids(tab), blockers)
        tab.type_into("#search", "doc-guard")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').every(function(a){return a.hasAttribute('hidden');})", 5, "doc-guard asks, so it is hidden under blocks-only")
        tab.type_into("#search", "git-guard")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').filter(function(a){return !a.hasAttribute('hidden');}).length === 1", 5, "git-guard blocks")
        expect(_visible_ids(tab) == ["git-guard"], _visible_ids(tab))
        tab.click("#blocks-only")
        tab.type_into("#search", "")
        tab.wait("window.__t.qa('#hook-list article[data-hook-id]').every(function(a){return !a.hasAttribute('hidden');})", 5, "everything again")


# ------------------------------------------------------------------ flipping

def _last_post(tab):
    posts = tab.posts()
    expect(posts, "the page sent no POST")
    return posts[-1]


@test("flip: clicking a switch off writes the note, the article turns off with 'Back on at'; clicking again turns it on")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        before = kit.now_i()
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        wait_state(tab, "git-guard", "off", 8)
        kit.now_window(s.tree.note("git-guard"), before, kit.now_i())
        rec = snap(tab)["git-guard"]
        expect(rec["sw"]["checked"] is False and "Back on at" in (shown(rec, "back-on") or ""), rec["sw"], shown(rec, "back-on"))
        post = _last_post(tab)
        expect(json.loads(post["post"]) == {"id": "git-guard", "action": "off"} and len(post["post"]) < 60, "POST body", post["post"])
        expect(post["url"].endswith("/api/switch") and post["headers"].get("Content-Type", "").startswith("application/json")
               and post["headers"].get("X-Hooks-Token") == s.token, "POST url/headers", post["url"], post["headers"])
        expect(len(tab.api_gets()) >= 2, "the page must re-read the state after every flip")
        expect(top_visible(tab, "#all-on-button") and top_text(tab, "#count-off") == "1", "the counts and all-on button follow the flip")
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        wait_state(tab, "git-guard", "on", 8)
        expect(s.tree.note("git-guard") is None and snap(tab)["git-guard"]["sw"]["checked"] is True, "turning it on must delete the note")
        expect(json.loads(_last_post(tab)["post"]) == {"id": "git-guard", "action": "on"}, "second POST body")
        expect(not tab.dialogs, "the page must not open dialogs")


@test("flip: the switch works from the keyboard (Space), and 'Keep off' writes a keep note and shows kept-off")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        tab.ev("document.querySelector(%s).focus()" % json.dumps(article_sel("worktree-guard", '[data-role="switch"]')))
        tab.key("Space")
        wait_state(tab, "worktree-guard", "off", 8)
        expect((s.tree.note("worktree-guard") or "").startswith("until "), "Space on the focused switch must flip it")
        tab.click(article_sel("doc-guard", 'button[data-action="keep"]'))
        wait_state(tab, "doc-guard", "kept-off", 8)
        expect(s.tree.note("doc-guard") == "keep\n", s.tree.note("doc-guard"))
        expect(json.loads(_last_post(tab)["post"]) == {"id": "doc-guard", "action": "keep"}, _last_post(tab)["post"])
        rec = snap(tab)["doc-guard"]
        expect(rec["keep"] is None and rec["sw"]["checked"] is False, "a kept-off hook offers no second Keep off and its switch is off", rec["keep"], rec["sw"])
        tab.click(article_sel("doc-guard", '[data-role="switch"]'))
        wait_state(tab, "doc-guard", "on", 8)
        expect(s.tree.note("doc-guard") is None, "switching a kept-off hook on removes the note")


@test("flip: while the request is in flight the hook's controls are disabled; a refused flip puts the switch back and shows the message")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        tab.start_intercept(lambda method, path, post: "hold" if method == "POST" else "continue")
        tab.click(article_sel("doc-guard", '[data-role="switch"]'))
        deadline = time.time() + 5
        while not tab.held and time.time() < deadline:
            time.sleep(0.05)
        expect(tab.held, "the POST never reached the network")
        rec = snap(tab)["doc-guard"]
        expect(rec["sw"]["disabled"] and rec["keep"]["disabled"], "controls must be disabled while in flight", rec["sw"], rec["keep"])
        gets = len(tab.api_gets())
        tab.release(("fulfill", 409, {"error": "keep_not_allowed", "message": FRESH_MESSAGE}))
        tab.wait("window.__t.text(document.querySelector('#message')).indexOf(%s) >= 0" % json.dumps(FRESH_MESSAGE), 5, "the server's message")
        rec = snap(tab)["doc-guard"]
        expect(rec["sw"]["checked"] is True and not rec["sw"]["disabled"] and not rec["keep"]["disabled"], "switch back, controls enabled", rec["sw"])
        expect(top_visible(tab, "#message"), "#message must be visible")
        time.sleep(1)
        expect(len(tab.api_gets()) > gets, "a failed flip must be followed by a re-read of the state")
        expect(top_visible(tab, "#message") and FRESH_MESSAGE in top_text(tab, "#message"), "the re-read must not wipe the message")
        expect(s.tree.note("doc-guard") is None, "nothing was written")


@test("flip: a real server refusal (the switches folder is not writable, 500) restores the switch and shows the server's message")
def _():
    def lock(tree):
        os.makedirs(tree.sw, mode=0o700, exist_ok=True)
        os.chmod(tree.sw, 0o500)
    with pk.with_page(prepare=lock) as s, open_page(s) as tab:
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        tab.wait("window.__t.text(document.querySelector('#message')).length > 0", 8, "the failure message")
        want = "The switch could not be written, so nothing was changed."
        expect(top_text(tab, "#message") == want and top_visible(tab, "#message"), top_text(tab, "#message"))
        time.sleep(0.7)
        rec = snap(tab)["git-guard"]
        expect(rec["sw"]["checked"] is True and rec["attrState"] == "on" and not rec["sw"]["disabled"], "the switch must go back to on", rec["sw"], rec["attrState"])
        expect(top_text(tab, "#message") == want, "the message must stay after the re-read")
        os.chmod(s.tree.sw, 0o700)
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        wait_state(tab, "git-guard", "off", 8)
        expect(not top_visible(tab, "#message") or top_text(tab, "#message") == "", "a successful flip must clear the old message", top_text(tab, "#message"))


@test("flip: an all-off note written behind the page's back is refused (409) and the page then shows the all-off state")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        s.tree.put_note("all", "until {}\n".format(kit.now_i() + 3600))
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        tab.wait("window.__t.text(document.querySelector('#message')).length > 0", 8, "the 409 message")
        expect("Switch everything back on first" in top_text(tab, "#message"), top_text(tab, "#message"))
        tab.wait("window.__t.visible(document.querySelector('#all-off-banner'))", 8, "the re-read to show all-off")
        rec = snap(tab)["git-guard"]
        expect(s.tree.note("git-guard") is None and rec["sw"]["disabled"] and shown(rec, "all-off-lock"), "nothing written; the switch now locked", rec["sw"])


@test("flip: with the server stopped, a click puts the switch back and says the dashboard stopped, naming /hook-dashboard")
def _():
    with pk.with_page() as s, open_page(s) as tab:
        s.stop()
        tab.click(article_sel("git-guard", '[data-role="switch"]'))
        tab.wait("window.__t.text(document.querySelector('#message')).length > 0", 8, "the stopped message")
        time.sleep(0.5)
        message = top_text(tab, "#message")
        expect(re.search(r"stopped", message, re.I) and re.search(r"30 minutes", message), message)
        expect("/hook-dashboard" in message and SERVER_COMMAND in message, "the message must say how to start it again:", message)
        expect(snap(tab)["git-guard"]["sw"]["checked"] is True, "the switch must go back")
        expect(not [e for e in tab.console if e[0] == "exception"], "an uncaught error:", tab.console)
        tab.ev("window.dispatchEvent(new Event('focus'))")
        time.sleep(0.7)
        expect("/hook-dashboard" in top_text(tab, "#message"), "a failed re-read must keep saying the dashboard stopped")


@test("flip: 'Turn all off for 8 hours' writes the all-off note and the page locks; 'Turn everything back on' removes every note")
def _():
    with pk.with_page(prepare=lambda t: t.put_note("doc-guard", "keep\n")) as s, open_page(s) as tab:
        before = kit.now_i()
        tab.click("#all-off-button")
        tab.wait("window.__t.visible(document.querySelector('#all-off-banner'))", 8, "the all-off banner")
        kit.now_window(s.tree.note("all"), before, kit.now_i())
        expect(json.loads(_last_post(tab)["post"]) == {"action": "off"} and _last_post(tab)["url"].endswith("/api/switch-all"), _last_post(tab))
        expect("Back on at" in top_text(tab, "#all-off-banner"), top_text(tab, "#all-off-banner"))
        expect(all(r["sw"]["disabled"] for h, r in snap(tab).items() if r["sw"]), "every switch locks")
        tab.click("#all-on-button")
        tab.wait("!window.__t.visible(document.querySelector('#all-off-banner'))", 8, "the banner to go")
        expect(s.tree.notes() == [], "every note must be gone:", s.tree.notes())
        expect(json.loads(_last_post(tab)["post"]) == {"action": "on"}, _last_post(tab)["post"])
        rec = snap(tab)
        expect(rec["doc-guard"]["attrState"] == "on" and not any(r["sw"]["disabled"] for r in rec.values() if r["sw"]), "back to normal")
        expect(top_visible(tab, "#all-off-button") and not top_visible(tab, "#all-on-button") and not tab.dialogs, "buttons / dialogs")


@test("errors: when the first read of the state is refused, the page shows the server's message and does not hammer the server")
def _():
    with pk.with_page() as s:
        os.remove(s.tree.p("settings.json"))
        with open_page(s, articles=False, settle=False) as tab:
            tab.wait("window.__t.text(document.querySelector('#message')).length > 0", 8, "the read_failed message")
            expect("could not read settings.json" in top_text(tab, "#message"), top_text(tab, "#message"))
            time.sleep(3)
            expect(len(tab.api_gets()) <= 2, "a refused read must not be retried in a loop; GETs:", len(tab.api_gets()))


# ------------------------------------------------------------------ look

@test("look: light and dark both have readable text (contrast 4.5:1) and the dark scheme really changes the background")
def _():
    js = "(function(){" + luminance_js() + r"""
      var worst={r:99,el:''}, n=0;
      window.__t.qa('body *').forEach(function(e){
        if(e.disabled || !window.__t.visible(e)) return;
        var own=Array.prototype.some.call(e.childNodes,function(c){return c.nodeType===3&&c.textContent.trim();}); if(!own) return;
        var fg=rgba(getComputedStyle(e).color), bg=bgOf(e); var a=fg[3];
        var fgm=[0,1,2].map(function(i){return fg[i]*a+bg[i]*(1-a);});
        var l1=lum(fgm), l2=lum(bg), r=(Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05); n++;
        if(r<worst.r) worst={r:r,el:e.tagName+(e.id?'#'+e.id:'')+' '+window.__t.text(e).slice(0,30)};
      });
      return {worst:worst,n:n,bg:lum(bgOf(document.body))};})()"""
    with pk.with_page(prepare=real_tree) as s, open_page(s) as tab:
        results = {}
        for scheme in ("light", "dark"):
            tab.emulate_media(prefers_color_scheme=scheme)
            time.sleep(0.2)
            results[scheme] = tab.ev(js)
            expect(results[scheme]["n"] > 50, "too little text found to judge", results[scheme]["n"])
            expect(results[scheme]["worst"]["r"] >= 4.5, scheme, "scheme: contrast {:.2f} on {}".format(results[scheme]["worst"]["r"], results[scheme]["worst"]["el"]))
        expect(results["dark"]["bg"] < 0.2 < results["light"]["bg"], "the page background must be light in light mode and dark in dark mode", results["light"]["bg"], results["dark"]["bg"])


@test("look: with reduced motion requested, no element has a transition or animation longer than 10 ms")
def _():
    with pk.with_page(prepare=real_tree) as s, open_page(s) as tab:
        tab.emulate_media(prefers_reduced_motion="reduce")
        time.sleep(0.2)
        worst = tab.ev(r"""(function(){var w=[0,''];function secs(v){return Math.max.apply(null,v.split(',').map(function(x){x=x.trim(); return x.endsWith('ms')?parseFloat(x)/1000:parseFloat(x)||0;}));}
          window.__t.qa('*').forEach(function(e){var cs=getComputedStyle(e);var d=Math.max(secs(cs.transitionDuration),secs(cs.animationDuration));if(d>w[0]) w=[d,e.tagName+(e.id?'#'+e.id:'')];});return w;})()""")
        expect(worst[0] <= 0.01, "an element still animates under reduced motion:", worst)


@test("look: at phone width (375 px) nothing scrolls sideways, even with every hook opened, narrow and mobile-emulated")
def _():
    probe = r"""(function(){
      window.__t.qa('details').forEach(function(d){d.open=true;});
      var w=window.innerWidth, bad=[];
      window.__t.qa('body *').forEach(function(e){
        if(!window.__t.visible(e)) return; var r=e.getBoundingClientRect(); if(r.width===0) return;
        if(r.right>w+1||r.left<-1){var clipped=false; for(var n=e.parentElement;n&&n!==document.documentElement;n=n.parentElement){var o=getComputedStyle(n).overflowX; if(o!=='visible'){clipped=true;break;}} if(!clipped) bad.push(e.tagName+(e.id?'#'+e.id:'')+'.'+(e.getAttribute('data-role')||'')+' right='+Math.round(r.right));}
      });
      return {scroll:document.documentElement.scrollWidth, inner:w, bad:bad.slice(0,5)};})()"""
    with pk.with_page(prepare=real_tree) as s:
        for mobile in (False, True):
            with open_page(s, size=(375, 800)) as tab:
                tab.set_size(375, 800, mobile=mobile)
                tab.ev("location.reload()")
                tab.wait("document.readyState==='complete' && document.querySelectorAll(%r).length > 20" % ARTICLES, 12, "reload")
                got = tab.ev(probe)
                expect(got["scroll"] <= got["inner"] and not got["bad"], "mobile={} sideways overflow:".format(mobile), got)


if __name__ == "__main__":
    pk.run_suite("page_browser", os.path.abspath(__file__))
