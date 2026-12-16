"""Fault classification.

The chatbot picks one of these and nothing else — the value is constrained by the
structured-output schema, so the model cannot invent one. The classification is
operational rather than diagnostic: it tells the office and the technician what
they are walking into, and which skill the fault needs.

It does **not** set a price. ``fee_schedules`` carries a single call-out fee, and
the server states the charge from the pinned schedule version.
"""

from __future__ import annotations

from enum import StrEnum


class InstallationKind(StrEnum):
    cctv = "cctv"
    gate = "gate"
    intercom = "intercom"
    alarm = "alarm"


class Classification(StrEnum):
    # CCTV
    cctv_no_picture = "cctv_no_picture"
    cctv_offline = "cctv_offline"
    cctv_image_quality = "cctv_image_quality"
    cctv_recording = "cctv_recording"
    cctv_remote_view = "cctv_remote_view"

    # Gate automation
    gate_not_opening = "gate_not_opening"
    gate_not_closing = "gate_not_closing"
    gate_remote_or_keypad = "gate_remote_or_keypad"
    gate_mechanical = "gate_mechanical"

    # Intercom
    intercom_audio = "intercom_audio"
    intercom_video = "intercom_video"
    intercom_door_release = "intercom_door_release"

    # Alarm
    alarm_false_trigger = "alarm_false_trigger"
    alarm_will_not_arm = "alarm_will_not_arm"
    alarm_siren = "alarm_siren"
    alarm_keypad_or_fault = "alarm_keypad_or_fault"
    alarm_no_signal = "alarm_no_signal"
    alarm_detector = "alarm_detector"
    alarm_tamper = "alarm_tamper"

    # Any system
    mains_power = "mains_power"
    battery_backup = "battery_backup"
    network_connectivity = "network_connectivity"
    physical_damage = "physical_damage"
    other = "other"


_ANY: frozenset[InstallationKind] = frozenset(InstallationKind)

#: Which installation kinds each classification is offered for.
KINDS_FOR: dict[Classification, frozenset[InstallationKind]] = {
    Classification.cctv_no_picture: frozenset({InstallationKind.cctv}),
    Classification.cctv_offline: frozenset({InstallationKind.cctv}),
    Classification.cctv_image_quality: frozenset({InstallationKind.cctv}),
    Classification.cctv_recording: frozenset({InstallationKind.cctv}),
    Classification.cctv_remote_view: frozenset({InstallationKind.cctv}),
    Classification.gate_not_opening: frozenset({InstallationKind.gate}),
    Classification.gate_not_closing: frozenset({InstallationKind.gate}),
    Classification.gate_remote_or_keypad: frozenset({InstallationKind.gate}),
    Classification.gate_mechanical: frozenset({InstallationKind.gate}),
    Classification.intercom_audio: frozenset({InstallationKind.intercom}),
    Classification.intercom_video: frozenset({InstallationKind.intercom}),
    Classification.intercom_door_release: frozenset({InstallationKind.intercom}),
    Classification.alarm_false_trigger: frozenset({InstallationKind.alarm}),
    Classification.alarm_will_not_arm: frozenset({InstallationKind.alarm}),
    Classification.alarm_siren: frozenset({InstallationKind.alarm}),
    Classification.alarm_keypad_or_fault: frozenset({InstallationKind.alarm}),
    Classification.alarm_no_signal: frozenset({InstallationKind.alarm}),
    Classification.alarm_detector: frozenset({InstallationKind.alarm}),
    Classification.alarm_tamper: frozenset({InstallationKind.alarm}),
    Classification.mains_power: _ANY,
    Classification.battery_backup: _ANY,
    Classification.network_connectivity: frozenset(
        {InstallationKind.cctv, InstallationKind.intercom, InstallationKind.alarm}
    ),
    Classification.physical_damage: _ANY,
    Classification.other: _ANY,
}

LABELS: dict[Classification, str] = {
    Classification.cctv_no_picture: "No picture from one or more cameras",
    Classification.cctv_offline: "Camera offline or not connecting",
    Classification.cctv_image_quality: "Poor or unusable image quality",
    Classification.cctv_recording: "Not recording, or footage missing",
    Classification.cctv_remote_view: "Cannot view cameras remotely",
    Classification.gate_not_opening: "Gate will not open",
    Classification.gate_not_closing: "Gate will not close",
    Classification.gate_remote_or_keypad: "Remote or keypad not operating the gate",
    Classification.gate_mechanical: "Gate jamming, grinding, or off its track",
    Classification.intercom_audio: "No audio on the intercom",
    Classification.intercom_video: "No video on the intercom",
    Classification.intercom_door_release: "Intercom will not release the door or gate",
    Classification.alarm_false_trigger: "Alarm sounding with no identifiable cause",
    Classification.alarm_will_not_arm: "Alarm will not arm",
    Classification.alarm_siren: "Siren fault",
    Classification.alarm_keypad_or_fault: "Keypad off, or showing a fault warning",
    Classification.alarm_no_signal: "Not signalling to the monitoring centre",
    Classification.alarm_detector: "Detector not detecting movement",
    Classification.alarm_tamper: "Alarm reporting tampering",
    Classification.mains_power: "No power to the equipment",
    Classification.battery_backup: "Battery or backup power fault",
    Classification.network_connectivity: "Network or internet connectivity fault",
    Classification.physical_damage: "Physical, vandalism, or weather damage",
    Classification.other: "Something else",
}


def classifications_for(kind: InstallationKind) -> tuple[Classification, ...]:
    """The classifications offered for an installation of this kind."""
    return tuple(c for c in Classification if kind in KINDS_FOR[c])


def label(classification: Classification) -> str:
    return LABELS[classification]
