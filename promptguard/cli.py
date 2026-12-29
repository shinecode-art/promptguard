"""promptguard run and promptguard compare. Exit codes: 0 fine, 1 something failed or broke, 2 could not run."""

import argparse
import sys
import tempfile
from pathlib import Path

from promptguard import PromptGuardError
from promptguard.compare import evaluate, extract_base, missing
from promptguard.live import PRICES, ask, make_client
from promptguard.recordings import append
from promptguard.report import render
from promptguard.suite import Suite, load


def record(suite: Suite, max_calls: int, client=None) -> None:
    gaps = missing(suite)
    calls = sum(count for _, count in gaps)
    if not calls:
        print("Every reply is already recorded, so no paid calls are needed.", file=sys.stderr)
        return
    if calls > max_calls:
        raise PromptGuardError(
            f"This needs {calls} paid calls, but the limit is {max_calls}. Raise it with --max-calls."
        )
    limit = ""
    if suite.model in PRICES:
        limit = f" Output will cost at most ${calls * suite.max_tokens * PRICES[suite.model][1] / 1_000_000:.2f}."
    print(f"Making {calls} paid calls to {suite.model}.{limit}", file=sys.stderr)
    client = client or make_client()
    for case, count in gaps:
        for _ in range(count):
            # Saved one at a time, so a failure later on does not waste replies already paid for.
            append(suite.folder, suite.request(case), ask(client, suite.request(case)))
            print(f"  recorded {case.id}", file=sys.stderr)


def main(argv: list[str] | None = None, client=None) -> int:
    parser = argparse.ArgumentParser(prog="promptguard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="grade one suite")
    compare = commands.add_parser("compare", help="show what changed since another version")
    source = compare.add_mutually_exclusive_group(required=True)
    source.add_argument("--base-ref", help="git branch, tag or commit to compare with, such as origin/main")
    source.add_argument("--base", type=Path, help="folder with the older suite")
    for command in (run, compare):
        command.add_argument("suite", type=Path, help="folder with suite.yaml")
        command.add_argument("--live", action="store_true", help="make paid API calls for replies not recorded yet")
        command.add_argument("--max-calls", type=int, default=50, help="refuse to make more paid calls (default 50)")
        command.add_argument("--output", type=Path, help="also add the report to the end of this file")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        suite = load(args.suite)
        if args.live:
            record(suite, args.max_calls, client)
        comparing = args.command == "compare"
        with tempfile.TemporaryDirectory() as temporary:
            base = args.base if comparing else None
            if comparing and args.base_ref:
                base = extract_base(suite.folder, args.base_ref, Path(temporary))
            rows = evaluate(suite, load(base) if base else None)
    except PromptGuardError as error:
        print(f"PromptGuard: {error}", file=sys.stderr)
        return 2

    report = render(rows, comparing)
    print(report)
    if args.output:
        with args.output.open("a", encoding="utf-8") as file:
            file.write(report + "\n")
    if comparing:
        return int(any(row.change == "broke" for row in rows))
    return int(any(row.after.rate < 1 for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
