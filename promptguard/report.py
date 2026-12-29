"""Writes the result as Markdown, which reads well in a terminal and on GitHub."""

from promptguard.compare import Outcome, Row

EXCERPT = 200


def _code(text: str) -> str:
    """Replies are untrusted text. Inside a code span they cannot add links, images or table cells."""
    text = " ".join(text.replace("`", "'").replace("|", "\\|").split())
    return f"`{text[:EXCERPT] + '…' if len(text) > EXCERPT else text or '(empty reply)'}`"


def _passes(outcome: Outcome) -> str:
    return f"{outcome.passes} of {len(outcome.replies)}"


def _money(value: float | None) -> str:
    return "unknown" if value is None else f"${value:.5f}"


def _total(outcomes: list[Outcome]) -> float | None:
    costs = [outcome.cost for outcome in outcomes]
    return None if None in costs else sum(costs)


def _detail(row: Row) -> list[str]:
    before = f"{_passes(row.before)} replies passed before, " if row.before else ""
    lines = [f"- **{row.case.id}**: {before}{_passes(row.after)} pass{'es' if row.after.passes == 1 else ''} now"]
    for reply, failed in zip(row.after.replies, row.after.failed, strict=True):
        if failed:
            lines.append(f"  - Failed {', '.join(map(_code, failed))}")
            lines.append(f"  - Reply: {_code(reply.text)}")
            break  # one example is enough to see the problem
    return lines


def render(rows: list[Row], comparing: bool) -> str:
    groups = {name: [row for row in rows if row.change == name] for name in ("broke", "improved", "new", "same")}
    passing = [row for row in rows if row.after.rate == 1]
    both = [row for row in rows if row.before]
    if comparing:
        lines = [f"# PromptGuard: {len(groups['broke'])} broke, {len(groups['improved'])} improved", ""]
    else:
        lines = [f"# PromptGuard: {len(passing)} of {len(rows)} cases pass", ""]

    if both:
        cases_before = sum(row.before.rate == 1 for row in both)
        cases_after = sum(row.after.rate == 1 for row in both)
        cost_before, cost_after = _total([row.before for row in both]), _total([row.after for row in both])
        change = ""
        if cost_before and cost_after is not None:
            change = f" ({(cost_after - cost_before) / cost_before:+.0%})"
        lines += [
            f"| {len(both)} cases with a reply on both sides | Before | After |",
            "|---|---|---|",
            f"| Cases passing | {cases_before} | {cases_after} |",
            f"| Cost of one run | {_money(cost_before)} | {_money(cost_after)}{change} |",
            "",
        ]
    elif not comparing:
        lines += [f"Cost of one run: {_money(_total([row.after for row in rows]))}", ""]

    sections = [("Broke", groups["broke"]), ("Improved", groups["improved"])]
    if comparing:
        sections.append(("New, with nothing to compare against", groups["new"]))
        sections.append(("Still failing", [row for row in groups["same"] if row.after.rate < 1]))
    else:
        sections = [("Failing", [row for row in rows if row.after.rate < 1])]
    for title, members in sections:
        if members:
            lines += [f"## {title}", "", *(line for row in members for line in _detail(row)), ""]

    replies = [reply for row in rows for side in (row.before, row.after) if side for reply in side.replies]
    if any(reply.source != "live" for reply in replies):
        lines += ["> Some replies here were written by hand as an example. They do not show how a real model does.", ""]
    if min(len(side.replies) for row in rows for side in (row.before, row.after) if side) == 1:
        lines += ["> With one reply per case, a change can be chance. Set `samples: 3` or more to be surer.", ""]
    return "\n".join(lines)
