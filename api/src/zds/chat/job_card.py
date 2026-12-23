"""Claude writes the narrative of a job card. Called only from the worker.

The model writes the words; it is told not to state money or time, because the
card shows those from the database beside its text. Anything that goes wrong —
no key, an API error, a timeout, a refusal, an empty or money-naming reply —
returns None and the worker uses the template instead. A job card is never
lost to the model being unavailable.
"""

from __future__ import annotations

import logging

import anthropic

from zds.chat.prompts import mentions_money
from zds.config import Settings
from zds.domain.job_card import JobFacts, clip, duration_words, kind_words

log = logging.getLogger("zds.job_card")

FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = """\
You write job cards for ZDS, a company that installs and repairs CCTV, gate \
motors, intercoms and alarm systems. The admin reads them to see what each \
technician did.

Write three to five short, plain sentences: what the job was, what was wrong \
(for a fault), what the technician did, and which spare parts went in. If the \
report suggests something the admin should follow up, say so in the last \
sentence. Use the technician's own facts; do not add any.

Do not state amounts of money or how long the job took: the card shows those \
beside your text. No headings, lists or markdown.\
"""


def facts_text(facts: JobFacts) -> str:
    """The report, as the model sees it. Technician-written text is quoted as data."""
    lines = [
        f"Job type: {'installation' if facts.subject_kind == 'installation' else 'fault repair'}",
        f"Technician: {facts.technician}",
        f"Client: {facts.client}",
        f"Site: {facts.site}",
        f"System(s): {kind_words(facts.systems)}",
        f"Date: {facts.work_date:%d %B %Y}",
        f"Time on the job: {duration_words(facts.minutes_spent)}",
    ]
    if facts.return_visit:
        lines.append("This was a return visit: the first repair did not fix it.")
    if facts.enrolled_client:
        lines.append("The technician enrolled this client as new.")
    if facts.what_was_wrong:
        lines.append(f"<what_was_wrong>\n{facts.what_was_wrong}\n</what_was_wrong>")
    lines.append(f"<work_done>\n{facts.work_done}\n</work_done>")
    parts = ", ".join(p.description for p in facts.parts) or "none"
    lines.append(f"Spare parts installed: {parts}")
    return "\n".join(lines)


async def summarise(facts: JobFacts, settings: Settings) -> str | None:
    """The model's card text, or None to use the template."""
    if not settings.anthropic_api_key:
        return None
    client = anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key,
        timeout=settings.job_card_timeout_seconds,
        max_retries=2,
    )
    try:
        response = await client.beta.messages.create(
            model=settings.job_card_model,
            max_tokens=2000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={"effort": "low"},
            system=SYSTEM,
            messages=[{"role": "user", "content": facts_text(facts)}],
        )
    except anthropic.RateLimitError:
        log.warning("job card: rate limited; using the template")
        return None
    except anthropic.APIStatusError as exc:
        log.warning("job card: API error %s; using the template", exc.status_code)
        return None
    except anthropic.APIConnectionError as exc:
        # Includes APITimeoutError.
        log.warning("job card: could not reach the API (%s); using the template", exc)
        return None
    finally:
        await client.close()

    if response.stop_reason == "refusal":
        log.warning("job card: the model declined; using the template")
        return None
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if not text:
        return None
    if mentions_money(text):
        log.warning("job card: the model named an amount; using the template")
        return None
    return clip(text)
