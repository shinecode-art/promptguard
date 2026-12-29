"""Grades replies and works out what a change improved or broke."""

import io
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

from promptguard import PromptGuardError
from promptguard.checks import failures
from promptguard.live import cost
from promptguard.recordings import Reply, read
from promptguard.suite import Case, Suite


@dataclass(frozen=True)
class Outcome:
    replies: list[Reply]
    failed: list[list[str]]  # for each reply, the checks it failed

    @property
    def passes(self) -> int:
        return sum(not failed for failed in self.failed)

    @property
    def rate(self) -> float:
        return self.passes / len(self.replies)

    @property
    def cost(self) -> float | None:
        """The average for one reply, so runs with different sample counts can be compared."""
        costs = [cost(reply) for reply in self.replies]
        return None if None in costs else sum(costs) / len(costs)


@dataclass(frozen=True)
class Row:
    case: Case
    before: Outcome | None
    after: Outcome

    @property
    def change(self) -> str:
        if self.before is None:
            return "new"
        if self.after.rate != self.before.rate:
            return "improved" if self.after.rate > self.before.rate else "broke"
        return "same"


def grade(case: Case, replies: list[Reply]) -> Outcome:
    failed = []
    for reply in replies:
        # A refusal or a cut-off reply is a failure even if the text happens to pass.
        stopped = [] if reply.stop_reason == "end_turn" else [f"the reply ended early: {reply.stop_reason}"]
        failed.append(stopped + failures(reply.text, case.checks))
    return Outcome(replies, failed)


def missing(suite: Suite) -> list[tuple[Case, int]]:
    counts = [(case, suite.samples - len(read(suite.folder, suite.request(case)))) for case in suite.cases]
    return [(case, count) for case, count in counts if count > 0]


def evaluate(suite: Suite, base: Suite | None = None) -> list[Row]:
    """Grades both prompts with the new suite's cases, so that editing a check never looks like progress."""
    if gaps := missing(suite):
        names = ", ".join(case.id for case, _ in gaps)
        raise PromptGuardError(
            f"{sum(count for _, count in gaps)} replies are not recorded yet, for: {names}.\n"
            "Record them with 'promptguard run --live' (paid), then commit the recordings folder."
        )
    rows = []
    for case in suite.cases:
        before = None
        if base and (replies := read(base.folder, base.request(case))[: suite.samples]):
            before = grade(case, replies)
        rows.append(Row(case, before, grade(case, read(suite.folder, suite.request(case))[: suite.samples])))
    return rows


def _git(folder: Path, *args: str) -> bytes:
    result = subprocess.run(["git", *args], cwd=folder, capture_output=True)
    if result.returncode:
        raise PromptGuardError(f"git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def extract_base(folder: Path, ref: str, target: Path) -> Path | None:
    """Copies the suite as it was at a git ref into target. None if it did not exist there."""
    folder = folder.resolve()
    commit = _git(folder, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    prefix = _git(folder, "rev-parse", "--show-prefix").decode().strip()
    root = Path(_git(folder, "rev-parse", "--show-toplevel").decode().strip())
    if not _git(root, "ls-tree", commit, "--", f"{prefix}suite.yaml"):
        return None
    archive = _git(root, "archive", "--format=tar", commit, "--", prefix or ".")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")
    return target / prefix
