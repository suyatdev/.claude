"""The one list of secret file names that every layer uses.

Its users: the Read deny rules in settings.json (secret_names.test.py fails when one is missing), the Bash guard,
and later the check on other tools. This module only looks at strings; it never touches a file.

    is_listed(path, in_text=False)  ->  True when any part of the path is a listed name, in any case
    settings_rules()                ->  the deny rules settings.json has to hold

A match on a folder covers everything inside it. The .env template endings exempt .env names only, so a template
inside a secret or .env folder is still listed. With in_text=True, for words found in a command's text, "*" also
stops at a space, so that prose such as "load prod.env" does not match.

Spec: docs/features/git-guard-folder-checks-and-secret-reads.md, "The secret names" and "Contract, Part B".
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import re
from typing import List, Pattern, Tuple

ENV_NAMES = (".env", ".env.*", "*.env", "*.env.*")
SECRET_NAMES = (".secret", ".secrets", ".secret.*", ".secrets.*", "*.secret", "*.secrets")
ENV_TEMPLATE_ENDINGS = (".example", ".sample", ".template")  # exempt, for ENV_NAMES only


def _compile(patterns: Tuple[str, ...], star: str) -> Tuple[Pattern[str], ...]:
    return tuple(re.compile(re.escape(p).replace(r"\*", star), re.IGNORECASE | re.DOTALL) for p in patterns)


# Keyed by in_text. A pattern is matched against one part of a path, so "*" never crosses a "/".
_ENV_RE = {False: _compile(ENV_NAMES, ".*"), True: _compile(ENV_NAMES, "[^ ]*")}
_SECRET_RE = {False: _compile(SECRET_NAMES, ".*"), True: _compile(SECRET_NAMES, "[^ ]*")}
_TEMPLATE_RE = _compile(tuple("*" + ending for ending in ENV_TEMPLATE_ENDINGS), ".*")


def _matches(patterns: Tuple[Pattern[str], ...], part: str) -> bool:
    return any(pattern.fullmatch(part) for pattern in patterns)


def _is_listed_part(part: str, in_text: bool) -> bool:
    if _matches(_SECRET_RE[in_text], part):
        return True
    return _matches(_ENV_RE[in_text], part) and not _matches(_TEMPLATE_RE, part)


def is_listed(path: str, in_text: bool = False) -> bool:
    return any(_is_listed_part(part, in_text) for part in path.split("/"))


def settings_rules() -> List[str]:
    """For each name, a rule for the file and one for everything inside a folder of that name."""
    return [rule.format(name)
            for name in ENV_NAMES + SECRET_NAMES
            for rule in ("Read(//**/{})", "Read(//**/{}/**)")]
