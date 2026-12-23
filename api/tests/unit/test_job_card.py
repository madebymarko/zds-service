from __future__ import annotations

from datetime import date

from zds.domain.job_card import (
    MAX_SUMMARY_CHARS,
    JobFacts,
    Part,
    clip,
    duration_words,
    kind_words,
    template_summary,
)


def facts(**overrides: object) -> JobFacts:
    base: dict[str, object] = {
        "subject_kind": "fault",
        "technician": "Farai",
        "client": "Bluestone Estate",
        "site": "Main gate house",
        "systems": ["gate"],
        "work_date": date(2026, 12, 22),
        "minutes_spent": 95,
        "what_was_wrong": "Burnt-out limit switch.",
        "work_done": "Replaced the limit switch and reset the travel limits.",
        "parts": [Part("Limit switch", 12_550)],
        "total": "USD 425.50",
    }
    base.update(overrides)
    return JobFacts(**base)  # type: ignore[arg-type]


def test_a_fault_card_says_what_was_found_done_used_and_charged() -> None:
    text = template_summary(facts())
    assert text.startswith("Farai resolved a gate motor fault at Main gate house")
    assert "Found: Burnt-out limit switch." in text
    assert "Parts: Limit switch." in text
    assert "Time on the job: 1 h 35 min." in text
    assert "Invoiced: USD 425.50." in text


def test_a_return_visit_says_so() -> None:
    assert "(a return visit)" in template_summary(facts(return_visit=True))


def test_an_installation_card_mentions_enrolment() -> None:
    text = template_summary(
        facts(
            subject_kind="installation",
            systems=["cctv", "alarm"],
            what_was_wrong=None,
            work_done="Mounted 8 cameras.",
            parts=[],
            total=None,
            enrolled_client=True,
        )
    )
    assert "installed the CCTV and alarm" in text
    assert "enrolled them as a new client" in text
    assert "No spare parts were installed." in text
    assert "Invoiced" not in text


def test_words() -> None:
    assert kind_words(["cctv", "gate", "intercom"]) == "CCTV, gate motor and intercom"
    assert duration_words(45) == "45 min"
    assert duration_words(120) == "2 h"


def test_clip_caps_the_length() -> None:
    assert len(clip("x" * 5000)) == MAX_SUMMARY_CHARS
    assert template_summary(facts(work_done="y" * 5000)).endswith("…")
