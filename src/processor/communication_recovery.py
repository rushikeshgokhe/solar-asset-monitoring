
"""Recovery evaluation for inverter and site communication incidents."""

from datetime import timedelta

from communication_watchdog import (
    EXPECTED_INVERTERS,
    DEFAULT_STALE_MINUTES,
)


def is_communication_incident_recovered(
    incident,
    last_seen,
    now,
    stale_minutes=DEFAULT_STALE_MINUTES,
):
    """
    Return True only when communication recovery is confirmed.

    Site-level recovery requires every expected inverter to be healthy.
    Inverter-level recovery requires the affected inverter to be healthy.
    """

    if stale_minutes <= 0:
        raise ValueError("stale_minutes must be greater than zero")

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    incident_type = incident.get("incident_type")
    site_id = incident.get("site_id")

    if site_id not in EXPECTED_INVERTERS:
        raise ValueError("Unknown site_id")

    if incident_type == "SITE_COMMUNICATION_LOSS":
        inverter_ids = EXPECTED_INVERTERS[site_id]

    elif incident_type == "INVERTER_COMMUNICATION_LOSS":
        inverter_id = incident.get("inverter_id")

        if inverter_id not in EXPECTED_INVERTERS[site_id]:
            raise ValueError("Unknown inverter_id for site")

        inverter_ids = [inverter_id]

    else:
        raise ValueError("Unsupported communication incident type")

    threshold = timedelta(minutes=stale_minutes)

    for inverter_id in inverter_ids:
        timestamp = last_seen.get((site_id, inverter_id))

        # Missing last-seen information cannot confirm recovery.
        if timestamp is None:
            return False

        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError(
                "last_seen timestamps must be timezone-aware"
            )

        age = now - timestamp

        # Any stale inverter means recovery is not yet confirmed.
        if age > threshold:
            return False

    return True
