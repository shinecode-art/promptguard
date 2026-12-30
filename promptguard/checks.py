"""The checks a reply can be tested with. Each returns True when the reply passes."""

import json
import re

from promptguard import PromptGuardError


def _same(got: object, want: object) -> bool:
    """Compares types too, at every level, because 1 == True in Python."""
    if type(got) is not type(want):
        return False
    if isinstance(want, dict):
        return got.keys() == want.keys() and all(_same(got[key], want[key]) for key in want)
    if isinstance(want, list):
        return len(got) == len(want) and all(map(_same, got, want))
    return got == want


def _json_has(reply: str, expected: dict) -> bool:
    try:
        data = json.loads(reply)
    except ValueError:
        return False
    if not isinstance(data, dict):
        return False
    return all(key in data and _same(data[key], want) for key, want in expected.items())


CHECKS = {
    "contains": (str, lambda reply, want: want.lower() in reply.lower()),
    "not_contains": (str, lambda reply, want: want.lower() not in reply.lower()),
    "equals": (str, lambda reply, want: reply.strip() == want.strip()),
    "matches": (str, lambda reply, want: re.search(want, reply) is not None),
    "max_words": (int, lambda reply, want: len(reply.split()) <= want),
    "json_has": (dict, _json_has),
}


def validate(check: object, where: str) -> tuple[str, object]:
    if not isinstance(check, dict) or len(check) != 1:
        raise PromptGuardError(f"{where}: each check needs exactly one name and value.")
    name, want = next(iter(check.items()))
    if name not in CHECKS:
        raise PromptGuardError(f"{where}: unknown check '{name}'. Use one of: {', '.join(CHECKS)}.")
    if type(want) is not CHECKS[name][0] or want in ("", {}):
        raise PromptGuardError(f"{where}: '{name}' needs a non-empty {CHECKS[name][0].__name__}.")
    if name == "json_has":
        try:
            json.dumps(want)
        except TypeError as error:
            # YAML turns 2026-01-01 into a date, which JSON does not have.
            raise PromptGuardError(f"{where}: 'json_has' has a value that is not JSON. Put dates in quotes.") from error
    if name == "matches":
        try:
            re.compile(want)
        except re.error as error:
            raise PromptGuardError(f"{where}: the pattern is not valid: {error}.") from error
    return name, want


def describe(name: str, want: object) -> str:
    return f"{name}: {json.dumps(want, ensure_ascii=False) if isinstance(want, dict) else want}"


def failures(reply: str, checks: list[tuple[str, object]]) -> list[str]:
    return [describe(name, want) for name, want in checks if not CHECKS[name][1](reply, want)]
