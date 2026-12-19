"""Reader and validator for hooks/catalog.json, the plain-English description of every hook.

The dashboard page and docs/hooks-guide.md both read the catalog, so a catalog that is wrong in shape must
stop both before it reaches a reader. This module only checks shape and consistency; whether the words are
true is checked elsewhere (the catalog test suite compares the catalog with settings.json and the rules file).
Spec: docs/features/hook-dashboard.md, "Contract 3 -- the catalog".

Pure: no printing, no reading of any file but the one handed to load(), no network.
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import json
import re
from typing import Any, Dict, List

KIND_SWITCHABLE = "switchable"
KINDS = ("switchable", "always-on", "outside", "not-connected")
# The two kinds settings.json registers; the other two have no events by definition.
WIRED_KINDS = ("switchable", "always-on")
EFFECTS = ("blocks", "asks", "reminds", "works-quietly")
TOP_FIELDS = ("categories", "hooks")
CATEGORY_FIELDS = ("id", "title", "blurb")
HOOK_FIELDS = ("id", "script", "name", "category", "kind", "kind_reason", "events", "when", "summary",
               "details", "effect", "examples", "if_off", "bypass")
EXAMPLE_FIELDS = ("title", "you_or_claude", "hook", "result")
# Hook fields that hold one non-empty string and nothing else is asked of them.
PLAIN_TEXT_FIELDS = ("script", "name", "when", "summary", "if_off")
MIN_EXAMPLES = 1
MAX_EXAMPLES = 3
# fullmatch, never `$`: in Python's re, `$` also matches before a trailing newline.
ID_PATTERN = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
LINE_BREAKS = ("\n", "\r")
SHOWN_VALUE_LIMIT = 40


class CatalogError(Exception):
    """The catalog is unreadable or breaks a rule; the message names the hook (or category) and the field."""


def _shown(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= SHOWN_VALUE_LIMIT else text[:SHOWN_VALUE_LIMIT] + "..."


def _name_of(item: Any, index: int, noun: str) -> str:
    """'hook alpha-guard', or 'hook #3' when the item has no usable ID yet."""
    ident = item.get("id") if isinstance(item, dict) else None
    if isinstance(ident, str) and ident:
        return "{} {}".format(noun, ident)
    return "{} #{}".format(noun, index)


def _text(value: Any, where: str, field: str, allow_empty: bool = False) -> None:
    if not isinstance(value, str):
        raise CatalogError("{}: field {} must be a string, not {}".format(where, field, _shown(value)))
    if not value and not allow_empty:
        raise CatalogError("{}: field {} must not be empty".format(where, field))
    if any(mark in value for mark in LINE_BREAKS):
        raise CatalogError("{}: field {} must not contain a line break".format(where, field))


def _exact_keys(item: Dict[str, Any], expected: tuple, where: str, field_prefix: str = "") -> None:
    for key in expected:
        if key not in item:
            raise CatalogError("{}: missing field {}{}".format(where, field_prefix, key))
    for key in item:
        if key not in expected:
            raise CatalogError("{}: unexpected field {}{}".format(where, field_prefix, key))


def _list(value: Any, where: str, field: str) -> List[Any]:
    if not isinstance(value, list):
        raise CatalogError("{}: field {} must be a list, not {}".format(where, field, _shown(value)))
    return value


def _check_categories(categories: List[Any]) -> List[str]:
    if not categories:
        raise CatalogError("catalog: field categories must not be empty")
    seen = []  # type: List[str]
    for index, category in enumerate(categories):
        where = _name_of(category, index, "category")
        if not isinstance(category, dict):
            raise CatalogError("{} is not an object".format(where))
        _exact_keys(category, CATEGORY_FIELDS, where)
        for field in CATEGORY_FIELDS:
            _text(category[field], where, field)
        if category["id"] in seen:
            raise CatalogError("{}: duplicate id".format(where))
        seen.append(category["id"])
    return seen


def _check_example(example: Any, where: str, index: int) -> None:
    label = "examples[{}]".format(index)
    if not isinstance(example, dict):
        raise CatalogError("{}: field {} must be an object".format(where, label))
    _exact_keys(example, EXAMPLE_FIELDS, where, label + ".")
    for field in EXAMPLE_FIELDS:
        _text(example[field], where, "{}.{}".format(label, field))


def _check_events(hook: Dict[str, Any], where: str) -> None:
    events = _list(hook["events"], where, "events")
    for event in events:
        _text(event, where, "events")
    if len(set(events)) != len(events):
        raise CatalogError("{}: field events lists a name twice".format(where))
    wired = hook["kind"] in WIRED_KINDS
    if wired and not events:
        raise CatalogError("{}: field events must not be empty for a {} hook".format(where, hook["kind"]))
    if not wired and events:
        raise CatalogError("{}: field events must be empty for a {} hook".format(where, hook["kind"]))


def _check_hook(hook: Any, index: int, category_ids: List[str]) -> None:
    where = _name_of(hook, index, "hook")
    if not isinstance(hook, dict):
        raise CatalogError("{} is not an object".format(where))
    _exact_keys(hook, HOOK_FIELDS, where)
    _text(hook["id"], where, "id")
    if ID_PATTERN.fullmatch(hook["id"]) is None:
        raise CatalogError("{}: field id must be lower-case words joined by single hyphens".format(where))
    for field in PLAIN_TEXT_FIELDS:
        _text(hook[field], where, field)
    if not isinstance(hook["category"], str) or hook["category"] not in category_ids:
        raise CatalogError("{}: field category {} is not one of the category ids".format(
            where, _shown(hook["category"])))
    if not isinstance(hook["kind"], str) or hook["kind"] not in KINDS:
        raise CatalogError("{}: field kind {} is not one of {}".format(where, _shown(hook["kind"]), ", ".join(KINDS)))
    if not isinstance(hook["effect"], str) or hook["effect"] not in EFFECTS:
        raise CatalogError("{}: field effect {} is not one of {}".format(
            where, _shown(hook["effect"]), ", ".join(EFFECTS)))
    # A hook without a switch must say why, and a switchable one has nothing to explain.
    _text(hook["kind_reason"], where, "kind_reason", allow_empty=True)
    if (hook["kind"] == KIND_SWITCHABLE) != (hook["kind_reason"] == ""):
        raise CatalogError("{}: field kind_reason must be empty if and only if kind is {}".format(
            where, KIND_SWITCHABLE))
    _check_events(hook, where)
    details = _list(hook["details"], where, "details")
    if not details:
        raise CatalogError("{}: field details must not be empty".format(where))
    for paragraph in details:
        _text(paragraph, where, "details")
    examples = _list(hook["examples"], where, "examples")
    if not MIN_EXAMPLES <= len(examples) <= MAX_EXAMPLES:
        raise CatalogError("{}: field examples must hold {} to {} examples, not {}".format(
            where, MIN_EXAMPLES, MAX_EXAMPLES, len(examples)))
    for example_index, example in enumerate(examples):
        _check_example(example, where, example_index)
    _text(hook["bypass"], where, "bypass", allow_empty=True)


def validate(data: Any) -> None:
    """Raise CatalogError on the first rule the catalog breaks; return None when it is sound."""
    if not isinstance(data, dict):
        raise CatalogError("catalog: the top level must be an object, not {}".format(_shown(data)))
    _exact_keys(data, TOP_FIELDS, "catalog")
    category_ids = _check_categories(_list(data["categories"], "catalog", "categories"))
    hooks = _list(data["hooks"], "catalog", "hooks")
    if not hooks:
        raise CatalogError("catalog: field hooks must not be empty")
    seen = []  # type: List[str]
    for index, hook in enumerate(hooks):
        _check_hook(hook, index, category_ids)
        if hook["id"] in seen:
            raise CatalogError("hook {}: duplicate id".format(hook["id"]))
        seen.append(hook["id"])
    used = set(hook["category"] for hook in hooks)
    for category_id in category_ids:
        if category_id not in used:
            raise CatalogError("category {}: no hook uses it (field id)".format(category_id))


def _no_duplicate_keys(pairs: List[tuple]) -> Dict[str, Any]:
    """json.loads keeps the last of two equal keys; in a catalog that would silently drop a field."""
    result = {}  # type: Dict[str, Any]
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key {!r}".format(key))
        result[key] = value
    return result


def load(path: str) -> Dict[str, Any]:
    """Read the UTF-8 JSON catalog at path, validate it and return it."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except OSError as exc:  # missing, a folder, no permission: all "cannot read"
        raise CatalogError("cannot read {}: {}".format(path, exc)) from exc
    except ValueError as exc:  # invalid UTF-8 (UnicodeDecodeError) and invalid JSON are both ValueErrors
        raise CatalogError("{} is not valid UTF-8 JSON: {}".format(path, exc)) from exc
    validate(data)
    return data
