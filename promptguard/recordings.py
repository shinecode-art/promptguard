"""Saved AI replies, one file per request, so that a run can be repeated for free."""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from promptguard import PromptGuardError


@dataclass(frozen=True)
class Reply:
    text: str
    stop_reason: str
    model: str
    input_tokens: int
    output_tokens: int
    source: str  # "live", or "invented" for the hand-written replies in the example


def path_for(folder: Path, request: dict) -> Path:
    key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:32]
    return folder / "recordings" / f"{key}.json"


def read(folder: Path, request: dict) -> list[Reply]:
    path = path_for(folder, request)
    if not path.exists():
        return []
    try:
        return [Reply(**reply) for reply in json.loads(path.read_text(encoding="utf-8"))["replies"]]
    except (ValueError, KeyError, TypeError) as error:
        raise PromptGuardError(f"The recording {path.name} is damaged. Delete it and record it again.") from error


def append(folder: Path, request: dict, reply: Reply) -> None:
    replies = [*read(folder, request), reply]
    path = path_for(folder, request)
    path.parent.mkdir(exist_ok=True)
    body = {"input": request["input"], "replies": [asdict(item) for item in replies]}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
