"""Writes docs/hooks-guide.md, the plain-English guide to every hook, from hooks/catalog.json.

    build_guide.py            write the guide
    build_guide.py --check    exit 0 if the guide on disk is exactly what would be written, else exit 1

The guide is generated so it cannot drift from the catalog: edit hooks/catalog.json, never the guide.
render() is a pure function of the catalog and the switch rules; the command line only reads and writes.
Spec: docs/features/hook-dashboard.md, "Contract 3 -- the catalog".

Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import os
import sys
import tempfile
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "hooks", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import catalog as catalog_module  # noqa: E402  (needs the path set above)
import hook_switches  # noqa: E402

HOOKS_DIR = os.path.join(ROOT, "hooks")
CATALOG_PATH = os.path.join(HOOKS_DIR, "catalog.json")
GUIDE_RELATIVE = "docs/hooks-guide.md"
GUIDE_PATH = os.path.join(ROOT, "docs", "hooks-guide.md")
CHECK_FLAG = "--check"
EXIT_OK = 0
EXIT_STALE = 1
EXIT_ERROR = 2

KIND_LABELS = {"switchable": "Can be switched off", "always-on": "Always on",
               "outside": "Run by another program", "not-connected": "Not connected"}
EFFECT_LABELS = {"blocks": "Blocks", "asks": "Asks you first", "reminds": "Reminds",
                 "works-quietly": "Works quietly"}
RULE_LABELS = {"timer": "Off for up to 8 hours at a time",
               "keep": "Off for up to 8 hours, or kept off until switched back on"}
NOT_LISTED_LABEL = "Not in hooks/switch-rules.conf, so no switch works on it"

TITLE = "# Hooks guide"
GENERATED_LINE = ("<!-- Generated from hooks/catalog.json and hooks/switch-rules.conf by "
                  "hooks/dashboard/build_guide.py. Do not edit by hand. -->")
INTRO = (
    "A hook is a small script that Claude Code runs by itself at set moments, for example just before it runs "
    "a shell command. This guide describes each hook: when it runs, what it does, and what you lose while it is "
    "off. Hooks marked \"Can be switched off\" can be turned off from the dashboard for up to 8 hours, and some "
    "of them can also be kept off until you switch them back on. An all-off switch turns off every hook that "
    "can be switched off, in one go. This file is generated from `hooks/catalog.json`: edit the catalog, not "
    "this file."
)
STALE_MESSAGE = "{} is out of date; run: /usr/bin/python3 hooks/dashboard/build_guide.py".format(GUIDE_RELATIVE)
USAGE = "usage: build_guide.py [{}]".format(CHECK_FLAG)


def _status_line(hook: Dict[str, Any], rules: Dict[str, str]) -> str:
    parts = ["**Status:** {}.".format(KIND_LABELS[hook["kind"]]),
             "**Effect:** {}.".format(EFFECT_LABELS[hook["effect"]])]
    if hook["kind"] == "switchable":
        rule = rules.get(hook["id"])
        parts.append("**Switch:** {}.".format(RULE_LABELS[rule] if rule in RULE_LABELS else NOT_LISTED_LABEL))
    return " ".join(parts)


def _example_block(number: int, example: Dict[str, str]) -> str:
    # Each part starts with a label so a text that begins with === or --- can never become a heading or rule.
    return "\n".join([
        "**Example {}:** {}".format(number, example["title"]),
        "",
        "- **What you or Claude do:** {}".format(example["you_or_claude"]),
        "- **What the hook says:** {}".format(example["hook"]),
        "- **What happens next:** {}".format(example["result"]),
    ])


def _hook_blocks(hook: Dict[str, Any], rules: Dict[str, str]) -> List[str]:
    blocks = ['<a id="hook-{}"></a>\n### {}'.format(hook["id"], hook["name"]),
              _status_line(hook, rules),
              "**When it runs:** {}".format(hook["when"]),
              "**In short:** {}".format(hook["summary"]),
              "**Details:**"]
    blocks.extend(hook["details"])
    blocks.append("**Examples:**")
    blocks.extend(_example_block(number, example) for number, example in enumerate(hook["examples"], 1))
    blocks.append("**What you lose if it is off:** {}".format(hook["if_off"]))
    if hook["bypass"]:
        blocks.append("**One-time way past it:** {}".format(hook["bypass"]))
    if hook["kind_reason"]:
        blocks.append("**Why there is no switch:** {}".format(hook["kind_reason"]))
    if hook["events"]:
        blocks.append("**Events:** {}".format(", ".join("`{}`".format(event) for event in hook["events"])))
    return blocks


def render(catalog: Dict[str, Any], rules: Dict[str, str]) -> str:
    """The whole guide as text. Same inputs, same text: nothing here reads the clock, a path or the environment."""
    blocks = [TITLE, GENERATED_LINE, INTRO, "## Contents"]
    blocks.append("\n".join("- [{}](#cat-{})".format(cat["title"], cat["id"]) for cat in catalog["categories"]))
    for category in catalog["categories"]:
        blocks.append('<a id="cat-{}"></a>\n## {}'.format(category["id"], category["title"]))
        blocks.append(category["blurb"])
        for hook in catalog["hooks"]:
            if hook["category"] == category["id"]:
                blocks.extend(_hook_blocks(hook, rules))
    return "\n\n".join(blocks) + "\n"


def _read_guide() -> Optional[bytes]:
    try:
        with open(GUIDE_PATH, "rb") as handle:
            return handle.read()
    except OSError:  # a missing or unreadable guide is, for --check, a guide that is not current
        return None


def _write_guide(data: bytes) -> None:
    """Replace the guide in one step, so a crash part-way leaves the old guide, not half a new one."""
    folder = os.path.dirname(GUIDE_PATH)
    handle, temp_path = tempfile.mkstemp(prefix=".hooks-guide-", dir=folder)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, GUIDE_PATH)
    except OSError:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        raise


def _fail(message: str) -> int:
    sys.stderr.write("build_guide: {}\n".format(message))
    return EXIT_ERROR


def main(argv: List[str]) -> int:
    if argv not in ([], [CHECK_FLAG]):
        sys.stderr.write(USAGE + "\n")
        return EXIT_ERROR
    try:
        catalog = catalog_module.load(CATALOG_PATH)
        rules = hook_switches.load_rules(HOOKS_DIR)
    except (catalog_module.CatalogError, hook_switches.RulesUnreadable) as exc:
        return _fail(str(exc))
    wanted = render(catalog, rules).encode("utf-8")
    if argv == [CHECK_FLAG]:
        if _read_guide() == wanted:
            return EXIT_OK
        sys.stderr.write(STALE_MESSAGE + "\n")
        return EXIT_STALE
    try:
        _write_guide(wanted)
    except OSError as exc:
        return _fail("cannot write {}: {}".format(GUIDE_RELATIVE, exc))
    sys.stdout.write("wrote {}\n".format(GUIDE_RELATIVE))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
