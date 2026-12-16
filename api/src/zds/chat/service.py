"""The fault-logging chatbot.

**The app must work without ``ANTHROPIC_API_KEY``.** With no key — or when the
API is slow, rate limited or down — faults route to the office for manual
quoting rather than dead-ending. That is both the degraded mode and the circuit
breaker, and it is a first-class path with its own tests, not an afterthought.

Conversation length is capped in code, by turns and by characters. This is the
only line in the cost model that scales with usage rather than uptime.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from zds.chat import prompts
from zds.config import Settings
from zds.domain.classification import Classification, InstallationKind

log = logging.getLogger(__name__)

APPROX_CHARS_PER_TOKEN = 4


@dataclass(frozen=True, slots=True)
class Turn:
    role: Literal["user", "assistant"]
    content: str


class FaultSummary(BaseModel):
    """The structured output the model must produce. Note: no price field."""

    classification: Classification = Field(
        description="The single classification that fits this fault best."
    )
    summary: str = Field(
        description=(
            "Two or three sentences for the office and the attending technician: the "
            "symptom, what the client has already checked, and anything they noticed. "
            "No prices."
        )
    )
    client_checks_exhausted: bool = Field(
        description="True if the safe client checks were tried and did not fix it."
    )
    urgent: bool = Field(
        description=(
            "True only if the client described something unsafe — exposed wiring, a gate "
            "behaving erratically, signs of a break-in, or an injury."
        )
    )


class ChatUnavailable(Exception):
    """The chatbot cannot answer. The caller routes the fault to the office."""


def available(settings: Settings) -> bool:
    return settings.chat_enabled


def _client(settings: Settings) -> anthropic.AsyncAnthropic:
    if not settings.anthropic_api_key:
        raise ChatUnavailable("no ANTHROPIC_API_KEY is configured")
    return anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, max_retries=1)


def cap_history(history: Sequence[Turn], settings: Settings) -> list[Turn]:
    """Trim the conversation to the configured turn and token caps.

    Keeps the most recent turns, and always starts on a user turn so the API
    accepts the thread.
    """
    turns = list(history)[-settings.chat_max_turns :]

    budget = settings.chat_conversation_token_cap * APPROX_CHARS_PER_TOKEN
    kept: list[Turn] = []
    used = 0
    for turn in reversed(turns):
        used += len(turn.content)
        if used > budget and kept:
            break
        kept.append(turn)
    kept.reverse()

    while kept and kept[0].role != "user":
        kept.pop(0)
    return kept


def _messages(history: Sequence[Turn]) -> list[anthropic.types.MessageParam]:
    return [{"role": turn.role, "content": turn.content} for turn in history]


def _system(kind: InstallationKind) -> list[anthropic.types.TextBlockParam]:
    """The system prompt as a cached prefix.

    The guide is identical on every request, so after the first call this is a
    cache read rather than a fresh read of several thousand tokens.
    """
    return [
        {
            "type": "text",
            "text": prompts.system_prompt(kind),
            "cache_control": {"type": "ephemeral"},
        }
    ]


async def stream_reply(
    history: Sequence[Turn], *, kind: InstallationKind, settings: Settings
) -> AsyncIterator[str]:
    """Stream the assistant's next reply, screened for prices as it goes.

    Raises:
        ChatUnavailable: No key, or the API could not be reached. The caller
            routes the fault to the office.
    """
    client = _client(settings)
    turns = cap_history(history, settings)
    if not turns:
        raise ChatUnavailable("nothing to reply to")

    buffered = ""
    try:
        async with client.messages.stream(
            model=settings.chat_model,
            max_tokens=settings.chat_max_tokens,
            output_config={"effort": "low"},
            system=_system(kind),
            messages=_messages(turns),
        ) as stream:
            async for text in stream.text_stream:
                buffered += text
                yield text
    except anthropic.RateLimitError as exc:
        log.warning("chat rate limited: %s", exc)
        raise ChatUnavailable("the assistant is busy") from exc
    except anthropic.APIStatusError as exc:
        log.warning("chat API error %s: %s", exc.status_code, exc)
        raise ChatUnavailable("the assistant is unavailable") from exc
    except anthropic.APIConnectionError as exc:
        log.warning("chat could not be reached: %s", exc)
        raise ChatUnavailable("the assistant could not be reached") from exc
    finally:
        await client.close()

    if prompts.mentions_money(buffered):
        # Belt and braces behind the system prompt. The client has already seen
        # the text, so this is a loud signal to fix the prompt, not a filter.
        log.error("the chatbot named an amount, which it must never do: %r", buffered)


async def classify(
    history: Sequence[Turn], *, kind: InstallationKind, settings: Settings
) -> FaultSummary:
    """Turn the conversation into a classification and a summary for the office.

    The classification is constrained by the output schema, so the model cannot
    invent a value outside ``Classification``.

    Raises:
        ChatUnavailable: No key, or the API could not be reached.
    """
    client = _client(settings)
    turns = [*cap_history(history, settings), Turn("user", prompts.classification_instruction())]

    try:
        response = await client.messages.parse(
            model=settings.chat_model,
            max_tokens=settings.chat_max_tokens,
            output_config={"effort": "low"},
            system=_system(kind),
            messages=_messages(turns),
            output_format=FaultSummary,
        )
    except anthropic.RateLimitError as exc:
        raise ChatUnavailable("the assistant is busy") from exc
    except anthropic.APIStatusError as exc:
        log.warning("classification failed with %s: %s", exc.status_code, exc)
        raise ChatUnavailable("the assistant is unavailable") from exc
    except anthropic.APIConnectionError as exc:
        raise ChatUnavailable("the assistant could not be reached") from exc
    finally:
        await client.close()

    summary = response.parsed_output
    if summary is None:
        raise ChatUnavailable("the assistant returned nothing usable")

    if prompts.mentions_money(summary.summary):
        log.error("the chatbot named an amount in its summary: %r", summary.summary)
        summary = summary.model_copy(
            update={"summary": "Summary withheld: the assistant named an amount."}
        )
    return summary
