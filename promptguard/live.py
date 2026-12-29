"""Paid calls to the Claude API. Nothing else in the project uses the network."""

from promptguard import PromptGuardError
from promptguard.recordings import Reply

# US dollars per million input and output tokens, as listed on 10 December 2026.
PRICES = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-opus-5-6": (4.0, 20.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
}


def cost(reply: Reply) -> float | None:
    """None when the price is not known, so that a guess is never shown as a fact."""
    if reply.model not in PRICES:
        return None
    price_in, price_out = PRICES[reply.model]
    return (reply.input_tokens * price_in + reply.output_tokens * price_out) / 1_000_000


def make_client():
    try:
        import anthropic
    except ImportError as error:
        raise PromptGuardError('Live runs need the Anthropic SDK: pip install "promptguard[live]"') from error
    return anthropic.Anthropic()


def ask(client, request: dict) -> Reply:
    import anthropic

    options = {"output_config": {"effort": request["effort"]}} if request["effort"] else {}
    try:
        # No fallback model: a reply from another model would not be a test of this one.
        with client.messages.stream(
            model=request["model"],
            max_tokens=request["max_tokens"],
            system=request["prompt"],
            messages=[{"role": "user", "content": request["input"]}],
            **options,
        ) as stream:
            message = stream.get_final_message()
    except anthropic.AnthropicError as error:
        raise PromptGuardError(f"The API call failed: {error}") from error
    except TypeError as error:
        if "authentication method" not in str(error):
            raise
        raise PromptGuardError("No API sign-in was found. Run 'ant auth login' or set ANTHROPIC_API_KEY.") from error
    return Reply(
        text="".join(block.text for block in message.content if block.type == "text"),
        stop_reason=message.stop_reason or "unknown",
        model=message.model,
        input_tokens=message.usage.input_tokens,
        output_tokens=message.usage.output_tokens,
        source="live",
    )
