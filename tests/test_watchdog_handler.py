
import os
from datetime import datetime, timedelta, timezone

import boto3
from moto import mock_aws

from telemetry_repository import update_last_seen
from watchdog_handler import run_watchdog


os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")


def create_test_table():
    """Create a mocked DynamoDB table."""

    dynamodb = boto3.resource(
        "dynamodb",
        region_name="ap-south-1",
    )

    return dynamodb.create_table(
        TableName="solar-watchdog-test",
        KeySchema=[
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )


def add_site_telemetry(table, now, stale_minutes):
    """Add three inverter timestamps for SITE-101."""

    for inverter_id in ["INV-01", "INV-02", "INV-03"]:
        update_last_seen(
            table,
            "SITE-101",
            inverter_id,
            now - timedelta(minutes=stale_minutes),
        )


@mock_aws
def test_watchdog_detects_no_incident_when_all_inverters_are_healthy():
    table = create_test_table()

    now = datetime(2026, 12, 6, 10, 20, tzinfo=timezone.utc)

    update_last_seen(
        table, "SITE-101", "INV-01",
        now - timedelta(minutes=2),
    )
    update_last_seen(
        table, "SITE-101", "INV-02",
        now - timedelta(minutes=3),
    )
    update_last_seen(
        table, "SITE-101", "INV-03",
        now - timedelta(minutes=4),
    )

    result = run_watchdog(table, now)

    assert result["devices_checked"] == 12
    assert result["healthy_devices"] == 3
    assert result["stale_devices"] == 0
    assert result["unknown_devices"] == 9

    assert result["incidents_detected"] == 0
    assert result["incidents_created"] == 0
    assert result["incidents"] == []
    assert result["persisted_incidents"] == []


@mock_aws
def test_watchdog_detects_one_stale_inverter():
    table = create_test_table()

    now = datetime(2026, 12, 6, 10, 20, tzinfo=timezone.utc)

    update_last_seen(
        table, "SITE-101", "INV-01",
        now - timedelta(minutes=2),
    )
    update_last_seen(
        table, "SITE-101", "INV-02",
        now - timedelta(minutes=15),
    )
    update_last_seen(
        table, "SITE-101", "INV-03",
        now - timedelta(minutes=3),
    )

    result = run_watchdog(table, now)

    assert result["devices_checked"] == 12
    assert result["healthy_devices"] == 2
    assert result["stale_devices"] == 1
    assert result["unknown_devices"] == 9

    assert result["incidents_detected"] == 1
    assert result["incidents_created"] == 1

    incident = result["incidents"][0]

    assert incident["incident_type"] == "INVERTER_COMMUNICATION_LOSS"
    assert incident["site_id"] == "SITE-101"
    assert incident["inverter_id"] == "INV-02"

    stored = table.get_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#INVERTER_COMMUNICATION_LOSS#INV-02",
        }
    )["Item"]

    assert stored["status"] == "OPEN"
    assert stored["record_type"] == "COMMUNICATION_INCIDENT"


@mock_aws
def test_watchdog_detects_and_persists_site_level_incident():
    table = create_test_table()

    now = datetime(2026, 12, 6, 10, 20, tzinfo=timezone.utc)

    update_last_seen(
        table, "SITE-101", "INV-01",
        now - timedelta(minutes=15),
    )
    update_last_seen(
        table, "SITE-101", "INV-02",
        now - timedelta(minutes=16),
    )
    update_last_seen(
        table, "SITE-101", "INV-03",
        now - timedelta(minutes=18),
    )

    result = run_watchdog(table, now)

    assert result["devices_checked"] == 12
    assert result["healthy_devices"] == 0
    assert result["stale_devices"] == 3
    assert result["unknown_devices"] == 9

    assert result["incidents_detected"] == 1
    assert result["incidents_created"] == 1

    incident = result["incidents"][0]

    assert incident["incident_type"] == "SITE_COMMUNICATION_LOSS"
    assert incident["site_id"] == "SITE-101"
    assert incident["inverter_id"] is None
    assert len(incident["affected_inverters"]) == 3

    stored = table.get_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#SITE_COMMUNICATION_LOSS",
        }
    )["Item"]

    assert stored["status"] == "OPEN"
    assert stored["check_count"] == 1


@mock_aws
def test_repeated_watchdog_run_updates_same_incident():
    table = create_test_table()

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    second_check = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )

    add_site_telemetry(table, first_check, stale_minutes=15)

    first_result = run_watchdog(table, first_check)

    first_incident_id = first_result["persisted_incidents"][0][
        "incident_id"
    ]

    second_result = run_watchdog(table, second_check)

    assert second_result["incidents_detected"] == 1
    assert second_result["incidents_created"] == 0
    assert second_result["incidents_updated"] == 1

    updated = second_result["persisted_incidents"][0]

    assert updated["action"] == "UPDATED"
    assert updated["incident_id"] == first_incident_id
    assert updated["check_count"] == 2

    assert second_result["devices_checked"] == 12
    assert second_result["stale_devices"] == 3
    assert second_result["unknown_devices"] == 9


@mock_aws
def test_watchdog_reopens_previously_closed_incident():
    table = create_test_table()

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    second_check = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )

    add_site_telemetry(table, first_check, stale_minutes=15)

    first_result = run_watchdog(table, first_check)

    first_incident_id = first_result["persisted_incidents"][0][
        "incident_id"
    ]

    table.update_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#SITE_COMMUNICATION_LOSS",
        },
        UpdateExpression="SET #status = :closed",
        ExpressionAttributeNames={
            "#status": "status",
        },
        ExpressionAttributeValues={
            ":closed": "CLOSED",
        },
    )

    reopened_result = run_watchdog(table, second_check)

    assert reopened_result["incidents_detected"] == 1
    assert reopened_result["incidents_reopened"] == 1

    reopened = reopened_result["persisted_incidents"][0]

    assert reopened["action"] == "REOPENED"
    assert reopened["status"] == "OPEN"
    assert reopened["incident_id"] != first_incident_id
    assert reopened["check_count"] == 1

    assert reopened_result["devices_checked"] == 12
    assert reopened_result["stale_devices"] == 3
    assert reopened_result["unknown_devices"] == 9


# ---------------------------------------------------------
# Chapter 20.5: CloudWatch custom metrics integration tests
# ---------------------------------------------------------


@mock_aws
def test_watchdog_publishes_cloudwatch_metrics(monkeypatch):
    """Verify watchdog passes the correct metrics and timestamp."""

    import watchdog_handler

    table = create_test_table()

    now = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    captured = {}

    def fake_publish(metrics, timestamp=None):
        captured["metrics"] = metrics
        captured["timestamp"] = timestamp
        return len(metrics)

    monkeypatch.setattr(
        watchdog_handler,
        "publish_watchdog_metrics",
        fake_publish,
    )

    result = run_watchdog(table, now)

    assert result["devices_checked"] == 12
    assert result["healthy_devices"] == 0
    assert result["stale_devices"] == 0
    assert result["unknown_devices"] == 12

    assert result["cloudwatch_metrics_published"] == 11
    assert result["cloudwatch_metrics_failed"] == 0

    assert captured["timestamp"] == now

    assert captured["metrics"] == {
        "DevicesChecked": 12,
        "HealthyDevices": 0,
        "StaleDevices": 0,
        "UnknownDevices": 12,
        "IncidentsDetected": 0,
        "IncidentsCreated": 0,
        "IncidentsUpdated": 0,
        "IncidentsReopened": 0,
        "IncidentsClosed": 0,
        "NotificationsSent": 0,
        "NotificationsFailed": 0,
    }


@mock_aws
def test_cloudwatch_failure_does_not_interrupt_watchdog(monkeypatch):
    """Verify watchdog completes even when CloudWatch publishing fails."""

    import watchdog_handler

    table = create_test_table()

    now = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    add_site_telemetry(
        table,
        now,
        stale_minutes=15,
    )

    def fake_publish(metrics, timestamp=None):
        raise RuntimeError("Simulated CloudWatch failure")

    monkeypatch.setattr(
        watchdog_handler,
        "publish_watchdog_metrics",
        fake_publish,
    )

    result = run_watchdog(table, now)

    # The watchdog must still complete incident processing.
    assert result["devices_checked"] == 12
    assert result["stale_devices"] == 3
    assert result["unknown_devices"] == 9

    assert result["incidents_detected"] == 1
    assert result["incidents_created"] == 1

    # CloudWatch failure is recorded separately.
    assert result["cloudwatch_metrics_published"] == 0
    assert result["cloudwatch_metrics_failed"] == 1

    # The incident must still be stored in DynamoDB.
    stored = table.get_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#SITE_COMMUNICATION_LOSS",
        }
    )["Item"]

    assert stored["status"] == "OPEN"


@mock_aws
def test_watchdog_cloudwatch_metrics_disabled_by_default(monkeypatch):
    """Verify custom metrics are not published when disabled."""

    import watchdog_handler

    table = create_test_table()

    monkeypatch.setenv(
        "CLOUDWATCH_METRICS_ENABLED",
        "false",
    )

    result = run_watchdog(
        table,
        datetime(
            2026, 12, 6, 10, 20, tzinfo=timezone.utc
        ),
    )

    assert result["devices_checked"] == 12
    assert result["incidents_detected"] == 0

    assert result["cloudwatch_metrics_published"] == 0
    assert result["cloudwatch_metrics_failed"] == 0
