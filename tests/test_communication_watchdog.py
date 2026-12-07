
from datetime import datetime, timedelta, timezone

import pytest

from communication_watchdog import (
    detect_communication_incidents,
    get_device_health_counts,
)


def test_no_incident_when_all_inverters_are_reporting():
    now = datetime(2026, 12, 4, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): now - timedelta(minutes=2),
        ("SITE-101", "INV-02"): now - timedelta(minutes=3),
        ("SITE-101", "INV-03"): now - timedelta(minutes=4),
    }

    result = detect_communication_incidents(last_seen, now)
    assert result == []


def test_detects_one_offline_inverter():
    now = datetime(2026, 12, 4, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): now - timedelta(minutes=2),
        ("SITE-101", "INV-02"): now - timedelta(minutes=15),
        ("SITE-101", "INV-03"): now - timedelta(minutes=3),
    }

    result = detect_communication_incidents(last_seen, now)

    assert len(result) == 1
    assert result[0]["incident_type"] == "INVERTER_COMMUNICATION_LOSS"
    assert result[0]["inverter_id"] == "INV-02"


def test_detects_one_site_level_incident_when_all_inverters_are_stale():
    now = datetime(2026, 12, 4, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): now - timedelta(minutes=15),
        ("SITE-101", "INV-02"): now - timedelta(minutes=16),
        ("SITE-101", "INV-03"): now - timedelta(minutes=18),
    }

    result = detect_communication_incidents(last_seen, now)

    assert len(result) == 1
    assert result[0]["incident_type"] == "SITE_COMMUNICATION_LOSS"
    assert result[0]["site_id"] == "SITE-101"


def test_unknown_device_is_not_automatically_declared_offline():
    now = datetime(2026, 12, 4, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): now - timedelta(minutes=2),
        ("SITE-101", "INV-02"): now - timedelta(minutes=3),
    }

    result = detect_communication_incidents(last_seen, now)
    assert result == []


def test_detects_known_stale_inverter_when_another_device_is_unknown():
    now = datetime(2026, 12, 4, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): now - timedelta(minutes=15),
        ("SITE-101", "INV-03"): now - timedelta(minutes=2),
    }

    result = detect_communication_incidents(last_seen, now)

    assert len(result) == 1
    assert result[0]["incident_type"] == "INVERTER_COMMUNICATION_LOSS"
    assert result[0]["inverter_id"] == "INV-01"


def test_health_metrics_count_all_expected_devices():
    now = datetime(2026, 12, 7, 10, 20, tzinfo=timezone.utc)

    last_seen = {}

    result = get_device_health_counts(last_seen, now)

    assert result == {
        "devices_checked": 12,
        "healthy_devices": 0,
        "stale_devices": 0,
        "unknown_devices": 12,
    }


def test_health_metrics_count_healthy_stale_and_unknown_devices():
    now = datetime(2026, 12, 7, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): now - timedelta(minutes=2),
        ("SITE-101", "INV-02"): now - timedelta(minutes=15),
        ("SITE-101", "INV-03"): now - timedelta(minutes=3),
        ("SITE-102", "INV-01"): now - timedelta(minutes=12),
        ("SITE-102", "INV-02"): now - timedelta(minutes=4),
    }

    result = get_device_health_counts(last_seen, now)

    assert result == {
        "devices_checked": 12,
        "healthy_devices": 3,
        "stale_devices": 2,
        "unknown_devices": 7,
    }


def test_exactly_ten_minutes_old_device_is_healthy():
    now = datetime(2026, 12, 7, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): now - timedelta(minutes=10),
    }

    result = get_device_health_counts(last_seen, now)

    assert result["healthy_devices"] == 1
    assert result["stale_devices"] == 0


def test_health_metrics_reject_naive_current_time():
    now = datetime(2026, 12, 7, 10, 20)

    with pytest.raises(ValueError, match="timezone-aware"):
        get_device_health_counts({}, now)


def test_health_metrics_reject_naive_telemetry_timestamp():
    now = datetime(2026, 12, 7, 10, 20, tzinfo=timezone.utc)

    last_seen = {
        ("SITE-101", "INV-01"): datetime(2026, 12, 7, 10, 0),
    }

    with pytest.raises(ValueError, match="timezone-aware"):
        get_device_health_counts(last_seen, now)
