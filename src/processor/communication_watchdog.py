
"""Detect inverter communication loss and calculate device health metrics."""

from datetime import timedelta


EXPECTED_INVERTERS = {
    "SITE-101": ["INV-01", "INV-02", "INV-03"],
    "SITE-102": ["INV-01", "INV-02", "INV-03"],
    "SITE-103": ["INV-01", "INV-02", "INV-03"],
    "SITE-104": ["INV-01", "INV-02", "INV-03"],
}

DEFAULT_STALE_MINUTES = 10


def _validate_inputs(last_seen, now, stale_minutes):
    """Validate timestamps and watchdog configuration."""

    if stale_minutes <= 0:
        raise ValueError("stale_minutes must be greater than zero")

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    for timestamp in last_seen.values():
        if timestamp is not None:
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError(
                    "last_seen timestamps must be timezone-aware"
                )


def get_device_health_counts(
    last_seen,
    now,
    stale_minutes=DEFAULT_STALE_MINUTES,
):
    """
    Count all expected inverters by communication health.

    Returns counts for HEALTHY, STALE, and UNKNOWN devices.

    Devices without a stored telemetry timestamp are UNKNOWN,
    not automatically STALE.
    """

    _validate_inputs(last_seen, now, stale_minutes)

    stale_threshold = timedelta(minutes=stale_minutes)

    counts = {
        "devices_checked": 0,
        "healthy_devices": 0,
        "stale_devices": 0,
        "unknown_devices": 0,
    }

    for site_id, inverter_ids in EXPECTED_INVERTERS.items():
        for inverter_id in inverter_ids:
            counts["devices_checked"] += 1

            timestamp = last_seen.get((site_id, inverter_id))

            if timestamp is None:
                counts["unknown_devices"] += 1
                continue

            age = now - timestamp

            if age > stale_threshold:
                counts["stale_devices"] += 1
            else:
                counts["healthy_devices"] += 1

    return counts


def detect_communication_incidents(
    last_seen,
    now,
    stale_minutes=DEFAULT_STALE_MINUTES,
):
    """
    Detect inverter-level and site-level communication loss.

    A site-level incident is generated only when every expected
    inverter has a known timestamp and every inverter is stale.

    If some inverters are stale but others have unknown timestamps,
    individual inverter incidents are generated for known stale devices.
    """

    _validate_inputs(last_seen, now, stale_minutes)

    stale_threshold = timedelta(minutes=stale_minutes)
    incidents = []

    for site_id, inverter_ids in EXPECTED_INVERTERS.items():
        device_status = {}

        for inverter_id in inverter_ids:
            timestamp = last_seen.get((site_id, inverter_id))

            if timestamp is None:
                device_status[inverter_id] = "UNKNOWN"
                continue

            age = now - timestamp

            if age > stale_threshold:
                device_status[inverter_id] = "STALE"
            else:
                device_status[inverter_id] = "HEALTHY"

        stale_devices = [
            inverter_id
            for inverter_id, status in device_status.items()
            if status == "STALE"
        ]

        if not stale_devices:
            continue

        all_devices_known = "UNKNOWN" not in device_status.values()

        if all_devices_known and len(stale_devices) == len(inverter_ids):
            incidents.append(
                {
                    "incident_type": "SITE_COMMUNICATION_LOSS",
                    "site_id": site_id,
                    "inverter_id": None,
                    "affected_inverters": stale_devices,
                    "severity": "HIGH",
                }
            )

        else:
            for inverter_id in stale_devices:
                incidents.append(
                    {
                        "incident_type": "INVERTER_COMMUNICATION_LOSS",
                        "site_id": site_id,
                        "inverter_id": inverter_id,
                        "affected_inverters": [inverter_id],
                        "severity": "MEDIUM",
                    }
                )

    return incidents
