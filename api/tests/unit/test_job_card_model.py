"""The job card model call falls back to the template on anything unusual."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest

from zds.chat import job_card
from zds.config import Settings
from zds.domain.job_card import JobFacts, Part

FACTS = JobFacts(
    subject_kind="fault",
    technician="Farai",
    client="Bluestone Estate",
    site="Main gate house",
    systems=["gate"],
    work_date=date(2026, 12, 22),
    minutes_spent=50,
    what_was_wrong="Found: capacitor failed",
    work_done="Replaced the capacitor.",
    parts=[Part("Capacitor", 12_500)],
    total="USD 425.50",
)


def settings(key: str | None = "test-key") -> Settings:
    # _env_file=None: the developer's .env (a different JOB_CARD_MODEL, say) must not leak in.
    return Settings(_env_file=None, database_url="postgresql+asyncpg://x/y", anthropic_api_key=key)


class FakeClient:
    sent: dict[str, Any]

    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **kwargs: Any) -> Any:
        FakeClient.sent = kwargs
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def close(self) -> None:
        return None


def reply(text: str, stop_reason: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)]
    )


def use(monkeypatch: pytest.MonkeyPatch, outcome: Any) -> None:
    monkeypatch.setattr(job_card.anthropic, "AsyncAnthropic", lambda **_: FakeClient(outcome))


async def test_no_key_means_the_template() -> None:
    assert await job_card.summarise(FACTS, settings(key=None)) is None


async def test_a_good_reply_is_used_and_the_request_is_shaped_right(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, reply("Farai replaced the gate motor's failed capacitor."))
    text = await job_card.summarise(FACTS, settings())
    assert text == "Farai replaced the gate motor's failed capacitor."
    sent = FakeClient.sent
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["fallbacks"] == "default"
    assert sent["betas"] == [job_card.FALLBACK_BETA]
    assert "<work_done>\nReplaced the capacitor.\n</work_done>" in sent["messages"][0]["content"]
    assert "425.50" not in sent["messages"][0]["content"]


@pytest.mark.parametrize(
    "outcome",
    [
        reply("", "refusal"),
        reply("   "),
        reply("Farai charged USD 425.50 for the capacitor."),
        anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")),
        anthropic.APITimeoutError(request=httpx.Request("POST", "https://x")),
    ],
    ids=["refusal", "empty", "names-money", "unreachable", "timeout"],
)
async def test_anything_else_means_the_template(
    monkeypatch: pytest.MonkeyPatch, outcome: Any
) -> None:
    use(monkeypatch, outcome)
    assert await job_card.summarise(FACTS, settings()) is None


async def test_an_api_error_means_the_template(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(529, request=httpx.Request("POST", "https://x"))
    use(monkeypatch, anthropic.APIStatusError("overloaded", response=response, body=None))
    assert await job_card.summarise(FACTS, settings()) is None
