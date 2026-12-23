"""The chatbot's troubleshooting guide covers every system ZDS installs."""

import pytest

from zds.chat.prompts import knowledge, system_prompt
from zds.domain.classification import InstallationKind


@pytest.mark.parametrize("kind", list(InstallationKind))
def test_every_system_is_walked_through_the_guide(kind: InstallationKind) -> None:
    prompt = system_prompt(kind)
    assert "The guide below covers this system" in prompt
    assert "does not cover" not in prompt


def test_the_guide_has_the_intercom_checks() -> None:
    guide = knowledge()
    assert "## 4. Intercom" in guide
    for symptom in ("Indoor monitor is not switching on", "Cannot unlock the door remotely"):
        assert symptom in guide


def test_the_bot_is_told_the_technician_sets_the_amount() -> None:
    assert "technician sets the amount on the invoice" in system_prompt(InstallationKind.gate)
