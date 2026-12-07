
from datetime import datetime, timedelta, timezone

import pytest

from communication_recovery import (
    is_communication_incident_recovered,
)


NOW = datetime(2026, 12, 6, 10, 30, tzinfo=timezone.utc)


def inverter_incident():
    return {
        "incident_type": "INVERTER_COMMUNICATION_LOSS",
        "site_id": "SITE-101",
        "inverter_id": "INV-02",
    }


def site_incident():
    return {
        "incident_type": "SITE_COMMUNICATION_LOSS",
        "site_id": "SITE-101",
        "inverter_id": None,
    }


def test_inverter_recovery_when_telemetry_is_recent():
    last_seen = {
        ("SITE-101", "INV-02"): NOW - timedelta(minutes=2),
    }

    assert is_communication_incident_recovered(
        inverter_incident(), last_seen, NOW
    ) is True


def test_inverter_not_recovered_when_telemetry_is_stale():
    last_seen = {
        ("SITE-101", "INV-02"): NOW - timedelta(minutes=15),
    }

    assert is_communication_incident_recovered(
        inverter_incident(), last_seen, NOW
    ) is False


def test_inverter_not_recovered_when_last_seen_is_missing():
    assert is_communication_incident_recovered(
        inverter_incident(), {}, NOW
    ) is False


def test_site_recovery_requires_all_three_inverters_healthy():
    last_seen = {
        ("SITE-101", "INV-01"): NOW - timedelta(minutes=2),
        ("SITE-101", "INV-02"): NOW - timedelta(minutes=3),
        ("SITE-101", "INV-03"): NOW - timedelta(minutes=4),
    }

    assert is_communication_incident_recovered(
        site_incident(), last_seen, NOW
    ) is True


def test_site_not_recovered_if_one_inverter_is_still_stale():
    last_seen = {
        ("SITE-101", "INV-01"): NOW - timedelta(minutes=2),
        ("SITE-101", "INV-02"): NOW - timedelta(minutes=15),
        ("SITE-101", "INV-03"): NOW - timedelta(minutes=4),
    }

    assert is_communication_incident_recovered(
        site_incident(), last_seen, NOW
    ) is False


def test_site_not_recovered_if_one_inverter_is_unknown():
    last_seen = {
        ("SITE-101", "INV-01"): NOW - timedelta(minutes=2),
        ("SITE-101", "INV-02"): NOW - timedelta(minutes=3),
    }

    assert is_communication_incident_recovered(
        site_incident(), last_seen, NOW
    ) is False


def test_invalid_stale_threshold_is_rejected():
    with pytest.raises(ValueError):
        is_communication_incident_recovered(
            inverter_incident(), {}, NOW, stale_minutes=0
        )


def test_naive_current_time_is_rejected():
    with pytest.raises(ValueError):
        is_communication_incident_recovered(
            inverter_incident(),
            {},
            datetime(2026, 12, 6, 10, 30),
        )


def test_unknown_incident_type_is_rejected():
    incident = inverter_incident()
    incident["incident_type"] = "UNKNOWN"

    with pytest.raises(ValueError):
        is_communication_incident_recovered(
            incident, {}, NOW
        )
