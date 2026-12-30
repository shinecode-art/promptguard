import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from promptguard import PromptGuardError
from promptguard.checks import failures, validate
from promptguard.cli import main
from promptguard.recordings import Reply, append, path_for, read
from promptguard.suite import load

EXAMPLES = Path(__file__).parent.parent / "examples"


def write_suite(folder: Path, prompt="Be brief.", checks="[{contains: 'yes'}]", extra="", ids=("one",)) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.md").write_text(prompt, encoding="utf-8")
    cases = "".join(f"  - {{id: {case_id}, input: 'Question {case_id}', checks: {checks}}}\n" for case_id in ids)
    text = f"prompt: prompt.md\nmodel: claude-opus-5-6\nmax_tokens: 100\n{extra}\ncases:\n{cases}"
    (folder / "suite.yaml").write_text(text, encoding="utf-8")
    return folder


def record(folder: Path, *texts: str, case=0, stop="end_turn", model="claude-opus-5-6") -> None:
    suite = load(folder)
    for text in texts:
        append(folder, suite.request(suite.cases[case]), Reply(text, stop, model, 1000, 100, "live"))


@pytest.mark.parametrize(
    ("check", "good", "bad"),
    [
        ({"contains": "Refund"}, "a refund is due", "no"),
        ({"not_contains": "sorry"}, "fine", "So SORRY"),
        ({"equals": "yes"}, " yes\n", "yes!"),
        ({"matches": r"^\d+$"}, "42", "42a"),
        ({"max_words": 2}, "two words", "now three words"),
        ({"json_has": {"a": 1}}, '{"a": 1, "b": 2}', '{"a": true}'),
        ({"json_has": {"a": True}}, '{"a": true}', "not json"),
        ({"json_has": {"a": None}}, '{"a": null}', "{}"),
        ({"json_has": {"a": 1}}, '{"a": 1}', "[1]"),
        ({"json_has": {"a": {"b": 1}}}, '{"a": {"b": 1}}', '{"a": {"b": true}}'),
        ({"json_has": {"a": [1, 2]}}, '{"a": [1, 2]}', '{"a": [true, 2]}'),
        ({"json_has": {"a": [1]}}, '{"a": [1]}', '{"a": [1, 2]}'),
        ({"json_has": {"a": {"b": 1}}}, '{"a": {"b": 1}}', '{"a": {"b": 1, "c": 2}}'),
    ],
)
def test_checks(check, good, bad):
    parsed = [validate(check, "test")]
    assert failures(good, parsed) == []
    assert len(failures(bad, parsed)) == 1


@pytest.mark.parametrize(
    "check", [{"contain": "x"}, {"contains": ""}, {"contains": 5}, {"max_words": True}, {"matches": "("}, "x", {}]
)
def test_bad_checks_are_explained(check):
    with pytest.raises(PromptGuardError):
        validate(check, "test")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "a: [",
        "prompt: prompt.md\nmodel: m\ncases: []",
        "prompt: ../secret.md\nmodel: m\ncases: [{id: a, input: b, checks: [{contains: c}]}]",
        "prompt: prompt.md\nmodel: m\nsample: 3\ncases: [{id: a, input: b, checks: [{contains: c}]}]",
        "prompt: prompt.md\nmodel: m\nsamples: 0\ncases: [{id: a, input: b, checks: [{contains: c}]}]",
        "prompt: prompt.md\nmodel: m\ncases: [{id: a, input: b, checks: []}]",
        "prompt: prompt.md\nmodel: m\ncases: [{id: 'a|b', input: b, checks: [{contains: c}]}]",
        "prompt: prompt.md\nmodel: m\ncases: [just text]",
        "prompt: prompt.md\nmodel: m\ncases: [{id: a, checks: [{contains: c}]}]",
        "prompt: prompt.md\nmodel: m\ncases: [{id: a, input: b, checks: [{json_has: {due: 2026-01-01}}]}]",
        "prompt: prompt.md\nmodel: m\n"
        "cases: [{id: a, input: b, checks: [{contains: c}]}, {id: a, input: b, checks: [{contains: c}]}]",
    ],
)
def test_bad_suites_exit_with_2(tmp_path, capsys, text):
    (tmp_path / "secret.md").write_text("secret")
    folder = write_suite(tmp_path / "suite")
    (folder / "suite.yaml").write_text(text)
    assert main(["run", str(folder)]) == 2
    error = capsys.readouterr().err
    assert "PromptGuard:" in error
    assert "not recorded yet" not in error  # stopped by the suite itself, not by the missing replies


def test_missing_recordings_stop_the_run_without_calling_the_api(tmp_path, capsys):
    folder = write_suite(tmp_path)
    assert main(["run", str(folder)], client="would crash if used") == 2
    assert "1 replies are not recorded yet, for: one" in capsys.readouterr().err


@pytest.mark.parametrize("change", [{"prompt": "Be kind."}, {"extra": "effort: low"}])
def test_changing_the_request_needs_a_new_recording(tmp_path, change):
    record(write_suite(tmp_path), "yes")
    assert main(["run", str(tmp_path)]) == 0
    write_suite(tmp_path, **change)
    assert main(["run", str(tmp_path)]) == 2


def test_line_endings_do_not_change_the_recording(tmp_path):
    folder = write_suite(tmp_path)
    (folder / "prompt.md").write_bytes(b"One\nTwo\n")
    before = load(folder)
    (folder / "prompt.md").write_bytes(b"One\r\nTwo\r\n")
    after = load(folder)
    assert path_for(folder, before.request(before.cases[0])) == path_for(folder, after.request(after.cases[0]))


def test_compare_finds_broken_improved_and_new_cases(tmp_path, capsys):
    base = write_suite(tmp_path / "base", prompt="Old", ids=("a", "b", "c"))
    head = write_suite(tmp_path / "head", prompt="New", ids=("a", "b", "c", "d"))
    for case, (before, after) in enumerate([("yes", "no"), ("no", "yes"), ("yes", "yes")]):
        record(base, before, case=case)
        record(head, after, case=case)
    record(head, "yes", case=3)
    output = tmp_path / "summary.md"
    assert main(["compare", "--base", str(base), str(head), "--output", str(output)]) == 1
    report = capsys.readouterr().out
    assert "1 broke, 1 improved" in report
    assert "| Cases passing | 2 | 2 |" in report
    assert "| Cost of one run | $0.01800 | $0.01800 (+0%) |" in report
    assert report.index("## Broke") < report.index("**a**") < report.index("## Improved") < report.index("**b**")
    assert report.index("## New") < report.index("**d**")
    assert output.read_text(encoding="utf-8").strip() == report.strip()


def test_loosening_a_check_does_not_count_as_an_improvement(tmp_path, capsys):
    base = write_suite(tmp_path / "base", checks="[{contains: 'yes'}]")
    head = write_suite(tmp_path / "head", checks="[{contains: 'n'}]")
    record(base, "no")
    record(head, "no")
    assert main(["compare", "--base", str(base), str(head)]) == 0
    assert "0 broke, 0 improved" in capsys.readouterr().out


def test_samples_catch_a_case_that_became_less_reliable(tmp_path, capsys):
    base = write_suite(tmp_path / "base", prompt="Old", extra="samples: 3")
    head = write_suite(tmp_path / "head", prompt="New", extra="samples: 3")
    record(base, "yes", "yes", "yes")
    record(head, "yes", "no", "yes")
    assert main(["compare", "--base", str(base), str(head)]) == 1
    report = capsys.readouterr().out
    assert "3 of 3 replies passed before, 2 of 3 pass now" in report
    assert "can be chance" not in report


def test_refusals_and_cut_off_replies_fail(tmp_path, capsys):
    record(write_suite(tmp_path), "yes", stop="max_tokens")
    assert main(["run", str(tmp_path)]) == 1
    assert "the reply ended early: max_tokens" in capsys.readouterr().out


def test_unknown_prices_are_not_guessed(tmp_path, capsys):
    record(write_suite(tmp_path), "yes", model="some-new-model")
    assert main(["run", str(tmp_path)]) == 0
    assert "Cost of one run: unknown" in capsys.readouterr().out


def test_replies_cannot_add_markdown_to_the_report(tmp_path, capsys):
    record(write_suite(tmp_path), "`![x](https://evil.example/x.png)`\n# Heading | cell")
    main(["run", str(tmp_path)])
    line = next(line for line in capsys.readouterr().out.splitlines() if "evil" in line)
    assert line == "  - Reply: `'![x](https://evil.example/x.png)' # Heading \\| cell`"


def git(folder, *args):
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    subprocess.run(["git", *identity, *args], cwd=folder, check=True, capture_output=True)


@pytest.mark.parametrize("place", [".", "prompts/triage"])
def test_compare_with_a_git_ref(tmp_path, capsys, place):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "notes.txt").write_text("first")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "empty")
    folder = write_suite(tmp_path / place, prompt="Old")
    record(folder, "yes")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "old")
    write_suite(folder, prompt="New")
    record(folder, "no")

    assert main(["compare", "--base-ref", "main", str(folder)]) == 1
    assert "1 broke" in capsys.readouterr().out
    assert main(["compare", "--base-ref", "main~1", str(folder)]) == 0
    assert "## New" in capsys.readouterr().out
    for ref in ("no-such-branch", "--output=x"):
        assert main(["compare", f"--base-ref={ref}", str(folder)]) == 2
    assert (folder / "prompt.md").read_text() == "New"


@pytest.fixture
def api():
    """A local stand-in for the API, so that the real SDK is used without paid calls."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            if len(seen) == server.fail_at:
                self.send_response(400)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"type":"error","error":{"type":"invalid_request_error","message":"nope"}}')
                return
            usage = {"input_tokens": 30, "output_tokens": 1}
            message = {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": []}
            message |= {"stop_reason": None, "stop_sequence": None, "usage": usage}
            events = [
                {"type": "message_start", "message": message},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "yes"}},
                {"type": "content_block_stop", "index": 0},
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {"output_tokens": 7},
                },
                {"type": "message_stop"},
            ]
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

        def log_message(self, *args):
            pass

    anthropic = pytest.importorskip("anthropic")
    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.fail_at = 0
    server.seen = seen
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    server.client = anthropic.Anthropic(api_key="test", base_url=url, max_retries=0)
    yield server
    server.shutdown()


def test_live_records_only_what_is_missing(tmp_path, api):
    folder = write_suite(tmp_path, extra="samples: 2\neffort: low", ids=("a", "b"))
    record(folder, "yes")
    assert main(["run", "--live", str(folder)], client=api.client) == 0
    assert len(api.seen) == 3
    assert api.seen[0]["system"] == "Be brief."
    assert api.seen[0]["output_config"] == {"effort": "low"}
    assert api.seen[0]["messages"] == [{"role": "user", "content": "Question a"}]
    suite = load(folder)
    assert read(folder, suite.request(suite.cases[1]))[0] == Reply("yes", "end_turn", "claude-opus-5-6", 30, 7, "live")
    assert main(["run", "--live", str(folder)], client=api.client) == 0
    assert len(api.seen) == 3


def test_live_respects_the_call_limit(tmp_path, api):
    folder = write_suite(tmp_path, ids=("a", "b"))
    assert main(["run", "--live", "--max-calls", "1", str(folder)], client=api.client) == 2
    assert api.seen == []


def test_a_failed_call_keeps_the_replies_already_paid_for(tmp_path, api, capsys):
    folder = write_suite(tmp_path, ids=("a", "b"))
    api.fail_at = 2
    assert main(["run", "--live", str(folder)], client=api.client) == 2
    assert "nope" in capsys.readouterr().err
    suite = load(folder)
    assert [len(read(folder, suite.request(case))) for case in suite.cases] == [1, 0]


def test_the_example_shows_one_of_each(capsys):
    assert main(["compare", "--base", str(EXAMPLES / "triage-before"), str(EXAMPLES / "triage")]) == 1
    report = capsys.readouterr().out
    assert "1 broke, 2 improved" in report
    assert "written by hand" in report


def test_missing_and_unreadable_files_exit_with_2(tmp_path, capsys):
    assert main(["run", str(tmp_path / "nowhere")]) == 2
    assert "no suite.yaml" in capsys.readouterr().err
    folder = write_suite(tmp_path / "suite", prompt=" \n")
    assert main(["run", str(folder)]) == 2
    assert "prompt file is empty" in capsys.readouterr().err
    for name in ("prompt.md", "suite.yaml"):
        write_suite(folder)
        (folder / name).write_bytes("Café".encode("cp1252"))
        assert main(["run", str(folder)]) == 2
        assert f"{name} is not saved as UTF-8" in capsys.readouterr().err


def test_a_damaged_recording_is_explained(tmp_path, capsys):
    folder = write_suite(tmp_path)
    record(folder, "yes")
    suite = load(folder)
    path_for(folder, suite.request(suite.cases[0])).write_text('{"replies": [{"text": "yes"}]}')
    assert main(["run", str(folder)]) == 2
    assert "is damaged" in capsys.readouterr().err


def test_output_is_added_to_the_end_of_the_file(tmp_path, capsys):
    record(write_suite(tmp_path), "yes")
    output = tmp_path / "summary.md"
    output.write_text("Earlier step\n", encoding="utf-8")
    assert main(["run", str(tmp_path), "--output", str(output)]) == 0
    assert output.read_text(encoding="utf-8") == "Earlier step\n" + capsys.readouterr().out


def test_live_without_the_sdk_says_how_to_install_it(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    assert main(["run", "--live", str(write_suite(tmp_path))]) == 2
    assert "pip install" in capsys.readouterr().err


def test_live_without_a_sign_in_says_how_to_sign_in(tmp_path, capsys):
    pytest.importorskip("anthropic")

    class SignedOut:
        @property
        def messages(self):
            raise TypeError("Could not resolve authentication method.")

    folder = write_suite(tmp_path)
    assert main(["run", "--live", str(folder)], client=SignedOut()) == 2
    assert "No API sign-in was found" in capsys.readouterr().err
    assert not (folder / "recordings").exists()
