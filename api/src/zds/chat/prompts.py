"""The chatbot's instructions and its troubleshooting knowledge.

The knowledge is ZDS's own client troubleshooting guide, kept beside this module
as a file rather than pasted into a string so it can be edited by whoever owns
the content. It is the same bytes on every request, which makes it a stable
cache prefix.

**The bot never emits a price.** Its structured output has no price field, these
instructions forbid naming amounts, and the one client-visible string it
produces is screened for currency before it is shown. The charge notice the
client sees before logging a fault comes from ``zds.domain.notice``, built by
the server from the fee schedule.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from zds.domain.classification import Classification, InstallationKind, classifications_for, label

KNOWLEDGE_PATH = Path(__file__).parent / "knowledge" / "troubleshooting.md"

#: Systems the troubleshooting guide actually covers. An intercom fault gets no
#: guided walkthrough — the bot takes the description and classifies it.
GUIDED_KINDS = frozenset({InstallationKind.gate, InstallationKind.cctv, InstallationKind.alarm})

CURRENCY_PATTERN = re.compile(
    r"(?:\bZAR\b|\bR\s?\d|\bUSD\b|[$€£]|\brand\b"
    r"|\bcall[- ]?out fee\b|\bprice\b|\bcost(?:s)? you\b)",
    re.IGNORECASE,
)


@lru_cache
def knowledge() -> str:
    """ZDS's client troubleshooting guide."""
    return KNOWLEDGE_PATH.read_text(encoding="utf-8")


def mentions_money(text: str) -> bool:
    """Whether a client-visible string looks like it is naming an amount."""
    return bool(CURRENCY_PATTERN.search(text))


def system_prompt(kind: InstallationKind) -> str:
    """The instructions, with the guide attached as the troubleshooting script."""
    options = "\n".join(f"- `{c.value}` — {label(c)}" for c in classifications_for(kind))
    guided = kind in GUIDED_KINDS

    coverage = (
        "The guide below covers this system. Work through its safe client checks "
        "for the symptom the client describes, one at a time."
        if guided
        else "The guide below does not cover this system. Do not invent checks for it: "
        "ask the client to describe what is happening, confirm the basics (power, and "
        "whether anything was changed recently), and classify."
    )

    return f"""You are the fault assistant for ZDS, a security systems company. You are talking \
to a client — not a technician — about their {kind.value} installation.

Your job has two halves, in order:

1. **Troubleshoot.** {coverage} Ask one question at a time and wait for the answer. Keep \
replies to two or three short sentences. If a safe check fixes the problem, say so plainly and \
stop — there is no need to log a fault.

2. **Classify.** If the problem is still there after the safe checks, say that a technician is \
needed and stop troubleshooting. The server takes it from there.

Rules you must not break:

- **Never state, estimate, imply or hint at any price, fee, charge or amount.** Not the \
call-out, not a part, not a range, not "it may be expensive". If the client asks what it will \
cost, say the app shows them what a visit may cost before they log the fault, and the \
technician confirms the final amount on the invoice, then move on. The server states the \
charge, not you.
- **Never tell a client to open equipment, touch wiring, replace a fuse or an internal \
component, adjust gate force or travel limits, reconfigure a network, or bypass or reprogram a \
sensor.** That work is a qualified technician's, and saying otherwise could get someone hurt.
- Never promise a visit time, a technician by name, or that the work will be free.
- If the client describes anything unsafe — an exposed cable, a gate behaving erratically, \
signs of a break-in, someone injured — tell them to stop using the equipment and that ZDS will \
be in touch, and classify immediately.
- Stay on this installation. If the client raises something else, tell them to report it \
separately.

When you classify, choose exactly one of these:

{options}

Use `other` only when nothing else fits.

--- ZDS CLIENT TROUBLESHOOTING GUIDE (reference; the "when to call a technician" column tells \
you when the safe checks are exhausted) ---

{knowledge()}
"""


def classification_instruction() -> str:
    return (
        "Summarise the fault from the conversation so far, for the office and the "
        "technician who will attend. Choose the single classification that fits best. "
        "Say whether the client's safe checks have been exhausted. State no prices."
    )


__all__ = [
    "Classification",
    "classification_instruction",
    "knowledge",
    "mentions_money",
    "system_prompt",
]
