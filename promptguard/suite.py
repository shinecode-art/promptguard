"""Reads a suite: a folder with suite.yaml, the prompt and the recorded replies."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from promptguard import PromptGuardError
from promptguard.checks import validate

SETTINGS = {"prompt", "model", "effort", "max_tokens", "samples", "cases"}


@dataclass(frozen=True)
class Case:
    id: str
    input: str
    checks: list[tuple[str, object]]


@dataclass(frozen=True)
class Suite:
    folder: Path
    prompt: str
    model: str
    effort: str | None
    max_tokens: int
    samples: int
    cases: list[Case]

    def request(self, case: Case) -> dict:
        """Everything that affects the reply. A change to any of it needs a new recording."""
        return {
            "model": self.model,
            "effort": self.effort,
            "max_tokens": self.max_tokens,
            "prompt": self.prompt,
            "input": case.input,
        }


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise PromptGuardError(f"{path.name} is not saved as UTF-8 text.") from error


def _whole_number(data: dict, name: str, default: int) -> int:
    value = data.get(name, default)
    if type(value) is not int or value < 1:
        raise PromptGuardError(f"suite.yaml: '{name}' must be a whole number above 0.")
    return value


def _text(data: dict, name: str, where: str) -> str:
    value = data.get(name)
    if not isinstance(value, str) or not value.strip():
        raise PromptGuardError(f"{where}: '{name}' is missing or is not text.")
    return value


def _case(data: object, position: int) -> Case:
    if not isinstance(data, dict):
        raise PromptGuardError(f"Case {position} must have an id, an input and checks.")
    case_id = _text(data, "id", f"Case {position}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", case_id):
        raise PromptGuardError(f"Case {position}: the id may only use letters, numbers, - and _.")
    checks = data.get("checks")
    if not isinstance(checks, list) or not checks:
        raise PromptGuardError(f"Case {case_id} has no checks, so it could never fail.")
    where = f"Case {case_id}"
    return Case(case_id, _text(data, "input", where), [validate(check, where) for check in checks])


def load(folder: Path) -> Suite:
    folder = folder.resolve()
    try:
        data = yaml.safe_load(_read(folder / "suite.yaml"))
    except FileNotFoundError as error:
        raise PromptGuardError(f"There is no suite.yaml in {folder}.") from error
    except yaml.YAMLError as error:
        raise PromptGuardError(f"suite.yaml could not be read: {error}") from error
    if not isinstance(data, dict):
        raise PromptGuardError("suite.yaml is empty or is not a list of settings.")
    if unknown := set(data) - SETTINGS:
        raise PromptGuardError(f"suite.yaml has unknown settings: {', '.join(sorted(map(str, unknown)))}.")

    # The prompt has to be in the folder so that --base-ref can find the old version next to the old suite.
    prompt_path = (folder / _text(data, "prompt", "suite.yaml")).resolve()
    if not prompt_path.is_relative_to(folder) or not prompt_path.is_file():
        raise PromptGuardError("suite.yaml: 'prompt' must name a file inside the suite folder.")
    prompt = _read(prompt_path).strip()
    if not prompt:
        raise PromptGuardError("The prompt file is empty.")

    raw_cases = data.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise PromptGuardError("suite.yaml has no cases.")
    cases = [_case(case, position) for position, case in enumerate(raw_cases, 1)]
    if len({case.id for case in cases}) != len(cases):
        raise PromptGuardError("Two cases have the same id.")
    return Suite(
        folder=folder,
        prompt=prompt,
        model=_text(data, "model", "suite.yaml"),
        effort=_text(data, "effort", "suite.yaml") if "effort" in data else None,
        max_tokens=_whole_number(data, "max_tokens", 1024),
        samples=_whole_number(data, "samples", 1),
        cases=cases,
    )
