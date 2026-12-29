# PromptGuard

Change an AI prompt and see what improved, what broke and what it costs, before you merge it.

```
# PromptGuard: 1 broke, 2 improved

| 5 cases with a reply on both sides | Before | After |
|---|---|---|
| Cases passing | 3 | 4 |
| Cost of one run | $0.00244 | $0.00366 (+50%) |

## Broke

- **change-address**: 1 of 1 replies passed before, 0 of 1 pass now
  - Failed `json_has: {"category": "delivery", "urgent": false}`
  - Reply: `{"category": "delivery", "urgent": true}`
```

This is the real output for the suite in `examples/`. The replies in that example were **written by hand** to show each kind of result. They say nothing about how a real model does.

## Try it

You need Python 3.12 or newer. This makes no API calls:

```
pip install -e .
promptguard compare --base examples/triage-before examples/triage
```

## Write a suite

A suite is a folder with a prompt file and a `suite.yaml`:

```yaml
prompt: prompt.md
model: claude-opus-5-6
effort: low        # optional
max_tokens: 1000
samples: 3         # replies per case, because the same prompt can give different replies

cases:
  - id: charged-twice
    input: I was charged twice for order 1042.
    checks:
      - json_has: { category: refund, urgent: true }
```

| Check | Passes when the reply |
|---|---|
| `contains`, `not_contains` | has, or does not have, this text (upper and lower case are the same) |
| `equals` | is exactly this text |
| `matches` | matches this regular expression |
| `max_words` | is no longer than this |
| `json_has` | is a JSON object with these values |

A reply that was refused or cut off always fails.

## Record replies

```
pip install -e ".[live]"
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
promptguard run --live path/to/suite
```

`--live` is the only thing that costs money. It calls the API only for replies that are not recorded yet, prints the number of calls first, and refuses to make more than 50 unless you raise `--max-calls`.

Commit the `recordings` folder with your prompt. Recordings contain your inputs and the replies, so do not use real customer data. `claude-opus-5-6` also requires Anthropic to keep the data for 30 days.

## Use it on GitHub

```yaml
on: pull_request
permissions:
  contents: read
jobs:
  prompts:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0   # the old version of the prompt is needed too
      - uses: shinecode-art/promptguard@main
        with:
          suite: path/to/suite
```

The report appears in the job summary, and the job fails if a case broke. It uses the recorded replies, so it is free and GitHub needs no API key. If someone changes the prompt without recording new replies, the job fails and says so.

## Design choices

- **Both prompts are graded with the new checks.** Loosening a check therefore never looks like an improvement.
- **A recording belongs to one exact request.** Changing the prompt, model, effort, token limit or input needs a new one, so old replies are never mistaken for new ones.
- **No fallback model.** If the model refuses, that counts as a failure instead of being answered by another model.
- **Unknown prices are shown as unknown**, not guessed.
- **Replies are treated as untrusted text**, so they cannot add links or images to the report.

## Limits

- Checks are simple rules. Nothing here judges tone or quality.
- One reply per case can pass or fail by chance. Even with 3 samples, a small change may be noise.
- Only single-message prompts to Claude models are supported.
- Prices are a fixed list in `promptguard/live.py`, from 10 December 2026.
- Live recording is tested with the real SDK against a local stand-in, not yet against the real API.

## Tests

```
pip install -e ".[live,dev]"
pytest
```

The tests are free and need no API key.

## How it was made

I built this with the help of AI coding assistants.
