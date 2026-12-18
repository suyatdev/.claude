#!/usr/bin/env python3
"""Tests for the dashboard page's static rules, the page as the real server serves it, and the /hook-dashboard command.
Run: /usr/bin/python3 -I hooks/dashboard/page.test.py        (and again with Homebrew python3)

Spec: docs/features/hook-dashboard.md, "Contract 5 -- the page" and "Contract 4 -- the server" (the CSP).
The page in the browser is tested by page_browser.test.py; this suite needs no browser.

PAGE_UNDER_TEST=<path to an index.html> and COMMAND_UNDER_TEST=<path to a command .md> load different files (to
falsify the suite against a stub); a run against an override never writes a test marker. A missing file turns each
test red; it does not stop the runner.

Every static rule is a function from source text to a list of problems. The page test applies it to the page under
test; the last test proves each rule can fail, by running it on a small good page (must pass) and on that page
with one deliberate break per rule (must be flagged), so a rule that always passes cannot hide here.
"""

import html as html_lib
import html.parser
import importlib.util
import os
import re
import sys

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page_testkit.py")
_spec = importlib.util.spec_from_file_location("page_testkit", _PATH)
pk = importlib.util.module_from_spec(_spec)
sys.modules["page_testkit"] = pk
_spec.loader.exec_module(pk)
kit = pk.kit
page_source = pk.page_source
globals().update({k: v for k, v in vars(kit).items() if not k.startswith("__") and k not in ("main", "finish")})

MAX_LINES = 800
MAX_COMMAND_LINES = 40
NONCE = "__CSP_NONCE__"
TOKEN = "__HOOKS_TOKEN__"
SERVER_COMMAND = "/usr/bin/python3 ~/.claude/hooks/dashboard/server.py"
FORBIDDEN_TAGS = ("link", "iframe", "form", "base", "object", "embed", "frame", "frameset")
FORBIDDEN_CREATE = ("script", "style", "link", "iframe", "img", "form", "base", "object", "embed")


# ------------------------------------------------------------------ reading a page

class _Doc(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags, self.scripts, self.styles, self.titles = [], [], [], []
        self._in = None

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict((k, v if v is not None else "") for k, v in attrs)))
        if tag in ("script", "style", "title"):
            self._in = tag
            {"script": self.scripts, "style": self.styles, "title": self.titles}[tag].append("")

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag == self._in:
            self._in = None

    def handle_data(self, data):
        if self._in:
            {"script": self.scripts, "style": self.styles, "title": self.titles}[self._in][-1] += data


def parse(src):
    doc = _Doc()
    doc.feed(src)
    doc.close()
    return doc


def strip_js_comments(js):
    """Block comments, whole-line // comments, and trailing // comments whose line has balanced quotes before them.
    A line with an odd quote count (a regex literal holding a backtick, say) is left alone: at worst a rule then
    sees a comment's words, which is a red you can reword away, never a hidden violation."""
    js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    out = []
    for line in js.split("\n"):
        if line.lstrip().startswith("//"):
            continue
        cut = line.find(" //")
        if cut != -1 and all(line[:cut].count(q) % 2 == 0 for q in ("'", '"', "`")):
            line = line[:cut]
        out.append(line)
    return "\n".join(out)


def js_of(src):
    return strip_js_comments("\n".join(parse(src).scripts))


# ------------------------------------------------------------------ the rules (source -> problems)

def rule_one_script_one_style(src):
    doc, problems = parse(src), []
    for name in ("script", "style"):
        found = [attrs for tag, attrs in doc.tags if tag == name]
        if len(found) != 1:
            problems.append("want exactly one <{}> tag, found {}".format(name, len(found)))
        elif found[0] != {"nonce": NONCE}:
            problems.append("the one <{}> must be exactly <{} nonce=\"{}\">, it is {}".format(name, name, NONCE, found[0]))
    if src.count(NONCE) != 2:
        problems.append("{} must appear exactly twice (script and style), found {}".format(NONCE, src.count(NONCE)))
    return problems


def rule_token_meta(src):
    metas = [attrs for tag, attrs in parse(src).tags if tag == "meta" and attrs.get("name") == "hooks-token"]
    problems = []
    if len(metas) != 1:
        problems.append("want exactly one <meta name=\"hooks-token\">, found {}".format(len(metas)))
    elif metas[0].get("content") != TOKEN:
        problems.append("the token meta's content must be {}, it is {!r}".format(TOKEN, metas[0].get("content")))
    if src.count(TOKEN) != 1:
        problems.append("{} must appear exactly once (in that meta), found {}".format(TOKEN, src.count(TOKEN)))
    js = js_of(src)
    for needle in ("hooks-token", "X-Hooks-Token"):
        if needle not in js:
            problems.append("the script must read the token from the meta and send it: {!r} is not in it".format(needle))
    return problems


def rule_forbidden_tags(src):
    problems = []
    for tag, attrs in parse(src).tags:
        if tag in FORBIDDEN_TAGS:
            problems.append("<{}> is not allowed".format(tag))
        if tag == "img" and not attrs.get("src", "").startswith("data:"):
            problems.append("<img> is only allowed with a data: source")
    return problems


def rule_no_inline_attributes(src):
    problems = []
    for tag, attrs in parse(src).tags:
        for name in attrs:
            if name == "style" or name.startswith("on"):
                problems.append("<{}> has a {}= attribute (the CSP has no unsafe-inline)".format(tag, name))
    return problems


JS_SETTERS = [
    (r"setAttribute\s*\(\s*['\"`]\s*(style|on[a-z]+)\s*['\"`]", "setAttribute of style or an on... handler"),
    (r"\.style\s*(\.|\[|=)", ".style assignment"),
    (r"\.cssText", ".cssText"),
    (r"\.on[a-z]{3,}\s*=(?!=)", "an .onXXX = handler"),
    (r"\.style\.setProperty|\.setProperty\s*\(", "setProperty"),
]


def rule_js_sets_no_inline_style_or_handlers(src):
    js = js_of(src)
    return ["{}: {!r}".format(what, m.group(0)) for pattern, what in JS_SETTERS for m in re.finditer(pattern, js)]


JS_SINKS = [
    (r"\.innerHTML", "innerHTML"), (r"\.outerHTML", "outerHTML"), (r"insertAdjacentHTML", "insertAdjacentHTML"),
    (r"document\s*\.\s*write", "document.write"), (r"(?<![\w$.])eval\s*\(", "eval"),
    (r"new\s+Function\b", "new Function"), (r"(?<![\w$])Function\s*\(", "Function()"),
    (r"set(Timeout|Interval)\s*\(\s*['\"`]", "setTimeout/setInterval with a string"),
    (r"createContextualFragment", "createContextualFragment"), (r"\.srcdoc", "srcdoc"), (r"DOMParser", "DOMParser"),
]


def rule_js_no_html_sinks(src):
    js = js_of(src)
    return ["{} in the script".format(what) for pattern, what in JS_SINKS if re.search(pattern, js)]


def rule_no_external_urls_or_fonts(src):
    problems = []
    for match in re.finditer(r"https?://", src):
        problems.append("{!r} at offset {}: no URL anywhere, comments included".format(match.group(0), match.start()))
    for match in re.finditer(r"['\"`]//[A-Za-z0-9]", src):
        problems.append("protocol-relative URL {!r}".format(match.group(0)))
    if re.search(r"@font-face|@import", src):
        problems.append("@font-face / @import: no fonts, no CDN")
    for match in re.finditer(r"url\(\s*['\"]?(?!data:|#)", src):
        problems.append("css url() that is not a data: URI")
    return problems


def rule_fetch_only_relative_api(src):
    js = js_of(src)
    calls = list(re.finditer(r"(?<![\w$.])fetch\s*\(\s*([^,)]*)", js))
    problems = []
    if not calls:
        problems.append("the script never calls fetch( ...")
    for call in calls:
        arg = call.group(1).strip()
        if not (re.match(r"^['\"`]/api/", arg) or re.match(r"^[A-Za-z_$][\w$.]*$", arg)):
            problems.append("fetch argument {!r} is not a /api/ path or a plain variable".format(arg))
    for match in re.finditer(r"['\"`]([^'\"`\n]*/api/[^'\"`\n]*)['\"`]", js):
        if not match.group(1).startswith("/api/"):
            problems.append("an /api/ string that is not a relative /api/ path: {!r}".format(match.group(1)))
    for pattern, what in ((r"XMLHttpRequest", "XMLHttpRequest"), (r"WebSocket", "WebSocket"), (r"EventSource", "EventSource"),
                          (r"sendBeacon", "sendBeacon"), (r"(?<![\w$.])import\s*\(", "dynamic import()")):
        if re.search(pattern, js):
            problems.append("{}: the page may only fetch() its own /api/ paths".format(what))
    return problems


def rule_head_basics(src):
    doc, problems = parse(src), []
    html_tags = [attrs for tag, attrs in doc.tags if tag == "html"]
    if not html_tags or html_tags[0].get("lang") != "en":
        problems.append('<html lang="en"> is required')
    viewport = [attrs for tag, attrs in doc.tags if tag == "meta" and attrs.get("name") == "viewport"]
    if len(viewport) != 1 or viewport[0].get("content") != "width=device-width, initial-scale=1":
        problems.append('want exactly <meta name="viewport" content="width=device-width, initial-scale=1">')
    if not doc.titles or not doc.titles[0].strip():
        problems.append("a non-empty <title> is required")
    return problems


def rule_css_media(src):
    css = "\n".join(parse(src).styles)
    problems = []
    if not re.search(r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)", css):
        problems.append("the CSS has no @media (prefers-color-scheme: dark) block")
    if not re.search(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)", css):
        problems.append("the CSS has no @media (prefers-reduced-motion: reduce) block")
    return problems


def rule_dom_built_safely(src):
    js = js_of(src)
    problems = []
    if not re.search(r"['\"]code['\"]", js):
        problems.append("the script never names a 'code' element: backticked spans must become <code> elements")
    if "textContent" not in js and "createTextNode" not in js:
        problems.append("text must go in with textContent / createTextNode")
    for name in FORBIDDEN_CREATE:
        if re.search(r"createElement\s*\(\s*['\"`]{}['\"`]".format(name), js, re.I):
            problems.append("createElement('{}') is not allowed".format(name))
    return problems


def rule_size(src):
    lines = src.count("\n") + 1
    return [] if lines <= MAX_LINES else ["{} lines; the limit is {}".format(lines, MAX_LINES)]


def rule_stop_message_names_the_way_back(src):
    problems = []
    if "/hook-dashboard" not in src:
        problems.append("the page never names /hook-dashboard (the way to start the dashboard again)")
    if SERVER_COMMAND not in src:
        problems.append("the page never gives the command {}".format(SERVER_COMMAND))
    return problems


RULES = [
    ("one script and one style, both nonce'd, no others", rule_one_script_one_style),
    ("the token meta appears once and the script reads and sends it", rule_token_meta),
    ("no link/iframe/form/base/object/embed tag and no non-data img", rule_forbidden_tags),
    ("no style= or on...= attribute in the markup", rule_no_inline_attributes),
    ("the script never sets style, cssText or an on... handler", rule_js_sets_no_inline_style_or_handlers),
    ("the script uses no HTML-string sink (innerHTML, eval, document.write ...)", rule_js_no_html_sinks),
    ("no http(s) URL, no font, no CDN, no non-data css url()", rule_no_external_urls_or_fonts),
    ("fetch is only ever called on relative /api/ paths; no other network API", rule_fetch_only_relative_api),
    ("html lang=en, the exact viewport meta, a title", rule_head_basics),
    ("the CSS has a dark and a reduced-motion @media block", rule_css_media),
    ("the DOM is built with createElement + textContent, with a <code> for backticks", rule_dom_built_safely),
    ("the page file is under 800 lines", rule_size),
    ("the stop message names /hook-dashboard and the server command", rule_stop_message_names_the_way_back),
]

for _title, _rule in RULES:
    def _make(rule):
        def _():
            problems = rule(page_source())
            expect(not problems, "; ".join(problems))
        return _
    test("static: " + _title)(_make(_rule))


# ------------------------------------------------------------------ the rules can fail

GOOD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="hooks-token" content="__HOOKS_TOKEN__">
<title>Hooks</title>
<style nonce="__CSP_NONCE__">
body { color: #111; } @media (prefers-color-scheme: dark) { body { color: #eee; } }
@media (prefers-reduced-motion: reduce) { * { transition: none; } }
</style></head>
<body><main id="hook-list"></main>
<script nonce="__CSP_NONCE__">
// never innerHTML, never eval( here: this comment must not trip a rule
/* nor document.write */
var token = document.querySelector('meta[name="hooks-token"]').content;
fetch('/api/hooks', {headers: {'X-Hooks-Token': token}}).then(function (r) { return r.json(); }).then(function (s) {
  var code = document.createElement('code'); code.textContent = String(s.now);
  document.body.appendChild(document.createTextNode('stopped: /hook-dashboard or %s'));
  var re = /`([^`]*)`/g;
});
</script></body></html>
""".replace("%s", SERVER_COMMAND)

BREAKS = [  # (rule function, how to break GOOD, a short name)
    (rule_one_script_one_style, lambda s: s.replace("</body>", "<script>1</script></body>"), "a second script"),
    (rule_one_script_one_style, lambda s: s.replace('<style nonce="__CSP_NONCE__">', "<style>"), "a style with no nonce"),
    (rule_one_script_one_style, lambda s: s.replace("</head>", "<style nonce=\"__CSP_NONCE__\"></style></head>"), "a second style"),
    (rule_token_meta, lambda s: s.replace("</head>", '<meta name="hooks-token" content="__HOOKS_TOKEN__"></head>'), "two token metas"),
    (rule_token_meta, lambda s: s.replace('name="hooks-token"', 'name="tok"'), "no token meta"),
    (rule_token_meta, lambda s: s.replace("'X-Hooks-Token'", "'X-Token'"), "token header never sent"),
    (rule_forbidden_tags, lambda s: s.replace("</head>", '<link rel="stylesheet" href="/x.css"></head>'), "a link tag"),
    (rule_forbidden_tags, lambda s: s.replace("<main", '<iframe></iframe><main'), "an iframe"),
    (rule_forbidden_tags, lambda s: s.replace("<main", '<img src="x.png"><main'), "an img with a file source"),
    (rule_forbidden_tags, lambda s: s.replace("<main", "<form></form><main"), "a form"),
    (rule_forbidden_tags, lambda s: s.replace("<main", '<base href="/"><main'), "a base"),
    (rule_no_inline_attributes, lambda s: s.replace("<main", '<main style="color:red"'), "a style attribute"),
    (rule_no_inline_attributes, lambda s: s.replace("<main", '<main onclick="x()"'), "an onclick attribute"),
    (rule_js_sets_no_inline_style_or_handlers, lambda s: s.replace("var re", "code.style.display = 'none'; var re"), ".style.display"),
    (rule_js_sets_no_inline_style_or_handlers, lambda s: s.replace("var re", "code.setAttribute('style', 'x'); var re"), "setAttribute style"),
    (rule_js_sets_no_inline_style_or_handlers, lambda s: s.replace("var re", "code.onclick = function () {}; var re"), ".onclick ="),
    (rule_js_sets_no_inline_style_or_handlers, lambda s: s.replace("var re", "code.setAttribute(\"onclick\", 'x'); var re"), "setAttribute onclick"),
    (rule_js_no_html_sinks, lambda s: s.replace("var re", "code.innerHTML = '<b>'; var re"), "innerHTML"),
    (rule_js_no_html_sinks, lambda s: s.replace("var re", "code.insertAdjacentHTML('beforeend', 'x'); var re"), "insertAdjacentHTML"),
    (rule_js_no_html_sinks, lambda s: s.replace("var re", "document.write('x'); var re"), "document.write"),
    (rule_js_no_html_sinks, lambda s: s.replace("var re", "eval('1'); var re"), "eval"),
    (rule_js_no_html_sinks, lambda s: s.replace("var re", "new Function('1')(); var re"), "new Function"),
    (rule_js_no_html_sinks, lambda s: s.replace("var re", "setTimeout('x()', 5); var re"), "setTimeout with a string"),
    (rule_js_no_html_sinks, lambda s: s.replace("var re", "code.outerHTML = 'x'; var re"), "outerHTML"),
    (rule_no_external_urls_or_fonts, lambda s: s.replace("<main", "<!-- http://example.com --><main"), "a URL in a comment"),
    (rule_no_external_urls_or_fonts, lambda s: s.replace("body { color: #111; }", "@font-face { src: url(f.woff); }"), "a font"),
    (rule_fetch_only_relative_api, lambda s: s.replace("'/api/hooks'", "'/other'"), "fetch of a non-api path"),
    (rule_fetch_only_relative_api, lambda s: s.replace("'/api/hooks'", "'//evil.example/api/hooks'"), "fetch of a protocol-relative url"),
    (rule_fetch_only_relative_api, lambda s: s.replace("var re", "new XMLHttpRequest(); var re"), "XMLHttpRequest"),
    (rule_fetch_only_relative_api, lambda s: s.replace("fetch(", "load("), "no fetch at all"),
    (rule_head_basics, lambda s: s.replace(' lang="en"', ""), "no lang"),
    (rule_head_basics, lambda s: s.replace("width=device-width, initial-scale=1", "width=1024"), "a fixed-width viewport"),
    (rule_head_basics, lambda s: s.replace("<title>Hooks</title>", ""), "no title"),
    (rule_css_media, lambda s: s.replace("prefers-color-scheme", "prefers-x"), "no dark block"),
    (rule_css_media, lambda s: s.replace("prefers-reduced-motion", "prefers-y"), "no reduced-motion block"),
    (rule_dom_built_safely, lambda s: s.replace("createElement('code')", "createElement('span')"), "no code element"),
    (rule_dom_built_safely, lambda s: s.replace("var re", "document.createElement('img'); var re"), "createElement img"),
    (rule_size, lambda s: s + "\n" * 800, "an 801-line page"),
    (rule_stop_message_names_the_way_back, lambda s: s.replace("/hook-dashboard", "/other"), "a stop message without the command"),
    (rule_stop_message_names_the_way_back, lambda s: s.replace(SERVER_COMMAND, "server.py"), "a stop message without the path"),
]

@test("static self-check: every rule passes a small good page, and flags each deliberate break of it")
def _():
    pk.page_source()  # a suite wired to a page that is not there is red, even though this check reads only its own rules
    for _title, rule in RULES:
        expect(not rule(GOOD), "{} flags the good page: {}".format(rule.__name__, rule(GOOD)))
    missed = [name for rule, mutate, name in BREAKS if mutate(GOOD) == GOOD or not rule(mutate(GOOD))]
    expect(not missed, "these deliberate breaks were not flagged (or did not change the page):", missed)
    covered = {rule for rule, _m, _n in BREAKS}
    expect(covered == {rule for _t, rule in RULES}, "a rule has no deliberate break:",
           sorted(rule.__name__ for _t, rule in RULES if rule not in covered))


# ------------------------------------------------------------------ the served page

def _served(srv):
    r = srv.get("/")
    expect(r.status == 200, "GET / answered", r.status, r.body[:120])
    return r


@test("served: GET / has no placeholder left, one token, and the script and style carry the CSP header's nonce")
def _():
    with pk.with_page() as s:
        r = _served(s)
        page = r.text
        expect(TOKEN not in page and NONCE not in page, "a placeholder was left in the served page")
        tokens = re.findall(r'<meta name="hooks-token" content="([^"]+)"', page)
        expect(tokens == [s.token], "the token meta must carry exactly the server's token once", tokens)
        expect(page.count(s.token) == 1, "the token appears", page.count(s.token), "times; the only copy belongs in the meta")
        scripts = re.findall(r"<script\b([^>]*)>", page)
        styles = re.findall(r"<style\b([^>]*)>", page)
        expect(len(scripts) == 1 and len(styles) == 1, "want one script and one style tag", scripts, styles)
        nonces = [re.fullmatch(r'\s*nonce="([^"]+)"\s*', attrs) for attrs in scripts + styles]
        expect(all(nonces) and nonces[0].group(1) == nonces[1].group(1), "script and style need one nonce", scripts, styles)
        expect(r.headers.get("content-type") == "text/html; charset=utf-8", r.headers.get("content-type"))
        kit.check_headers(r, "live", nonces[0].group(1))


@test("served: the server serves this very file, changed only by the token and the nonce")
def _():
    with pk.with_page() as s:
        r = _served(s)
        nonce = re.search(r'<script nonce="([^"]+)"', r.text).group(1)
        expected = page_source().replace(TOKEN, s.token).replace(NONCE, nonce)
        expect(r.text == expected, "the served page differs from index.html beyond the two placeholders")


@test("served: every request gets a fresh nonce and the same token")
def _():
    with pk.with_page() as s:
        seen = [_served(s).text for _i in range(3)]
        nonces = [re.search(r'<script nonce="([^"]+)"', page).group(1) for page in seen]
        expect(len(set(nonces)) == 3, "nonces repeated:", nonces)
        expect(all(re.search(r'name="hooks-token" content="([^"]+)"', page).group(1) == s.token for page in seen),
               "the token changed between requests")


# ------------------------------------------------------------------ /hook-dashboard

def _frontmatter(text):
    lines = text.split("\n")
    expect(lines[0] == "---", "the file must open with a --- frontmatter fence, it opens with", lines[0][:40])
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise Fail("the frontmatter is never closed with ---")
    return lines[1:end], lines[end + 1:]


def _sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+|\n\s*\n|\n\s*[-*]\s+", re.sub(r"[ \t]*\n[ \t]*(?!\n)", " ", text)) if s.strip()]


@test("command: frontmatter has a one-line description, and the file is under 40 lines")
def _():
    text = pk.command_source()
    expect(text.count("\n") + 1 <= MAX_COMMAND_LINES, "the command file is {} lines; the limit is {}".format(
        text.count("\n") + 1, MAX_COMMAND_LINES))
    front, body = _frontmatter(text)
    descriptions = [i for i, line in enumerate(front) if line.startswith("description:")]
    expect(len(descriptions) == 1, "want exactly one description: line in the frontmatter", front)
    at = descriptions[0]
    expect(front[at][len("description:"):].strip().strip(">|-").strip(), "the description is empty or a block scalar")
    expect(at + 1 >= len(front) or not front[at + 1].startswith((" ", "\t")), "the description must stay on one line")
    expect("".join(body).strip(), "the command has no body")


@test("command: it starts the server in the background with the exact command and does not suppress the browser")
def _():
    text = pk.command_source()
    expect(SERVER_COMMAND in text, "the command must give", SERVER_COMMAND)
    expect(re.search(r"background", text, re.I), "it must say to start the server in the background")
    expect("--no-open" not in text, "the server opens the browser itself; the command must not pass --no-open")
    expect(re.search(r"open(s|ed)?\s+(the\s+)?(browser|page|dashboard)|browser", text, re.I),
           "it must say the server opens the browser itself")


@test("command: it tells Mark the URL http://127.0.0.1:8423/ in one line")
def _():
    text = pk.command_source()
    expect("http://127.0.0.1:8423/" in text, "the URL http://127.0.0.1:8423/ is not in the command")
    expect(re.search(r"one line|single line|one short line", text, re.I), "it must say to give the URL in one line")


@test("command: a dashboard already running is opened and the command exits 0; exit 1 is relayed with --port")
def _():
    text = pk.command_source()
    flat = re.sub(r"\s+", " ", text)
    expect(re.search(r"already running", flat, re.I), "it must cover the dashboard already running")
    expect(re.search(r"exits?( with)?( code| status)? 0|exit 0|exit code 0", flat, re.I), "it must say that case exits 0")
    expect(re.search(r"exits?( with)?( code| status)? 1|exit 1|exit code 1", flat, re.I), "it must cover exit 1")
    expect("--port" in flat, "it must suggest --port when the port is held by something else")
    expect(re.search(r"relay|pass on|report|tell (mark )?(its|the) message|show", flat, re.I),
           "it must say to relay the server's message")


@test("command: it states that Claude never flips a switch or turns all-off on from this command")
def _():
    flat = re.sub(r"\s+", " ", pk.command_source())
    never = [s for s in _sentences(flat) if re.search(r"\bnever\b|\bmust not\b|\bdo not\b|\bdon't\b", s, re.I)
             and re.search(r"switch", s, re.I)]
    expect(never, "no sentence says Claude must never flip a switch")
    expect(any(re.search(r"all[- ]off|everything off|all hooks off|turn(s|ing)? (them )?all off", s, re.I) for s in never),
           "the never-flip sentence must also cover turning all-off on", never)
    expect(re.search(r"\bMark\b", flat), "it must say the page is for Mark")
    expect(not re.search(r"\b(flip|turn off|switch off) (a|the|any) (hook|switch)\b[^.]*\b(for you|on request)\b", flat, re.I),
           "it must not offer to flip switches")


if __name__ == "__main__":
    pk.run_suite("page", os.path.abspath(__file__))
