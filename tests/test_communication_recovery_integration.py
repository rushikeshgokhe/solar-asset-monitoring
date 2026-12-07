
from datetime import datetime, timedelta, timezone

import boto3
from moto import mock_aws

from telemetry_repository import update_last_seen
from watchdog_handler import run_watchdog


def create_test_table():
    dynamodb = boto3.resource(
        "dynamodb",
        region_name="ap-south-1",
    )

    return dynamodb.create_table(
        TableName="solar-recovery-integration-test",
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


def add_site_telemetry(table, now, age_minutes):
    for inverter_id in ["INV-01", "INV-02", "INV-03"]:
        update_last_seen(
            table,
            "SITE-101",
            inverter_id,
            now - timedelta(minutes=age_minutes),
        )


@mock_aws
def test_inverter_incident_closes_after_recovery():
    table = create_test_table()

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    recovery_check = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )

    # Two inverters are healthy; INV-02 is stale.
    update_last_seen(
        table, "SITE-101", "INV-01",
        first_check - timedelta(minutes=2),
    )
    update_last_seen(
        table, "SITE-101", "INV-02",
        first_check - timedelta(minutes=15),
    )
    update_last_seen(
        table, "SITE-101", "INV-03",
        first_check - timedelta(minutes=3),
    )

    first_result = run_watchdog(table, first_check)

    assert first_result["incidents_created"] == 1
    assert first_result["incidents_closed"] == 0

    # INV-02 starts reporting again.
    update_last_seen(
        table, "SITE-101", "INV-02",
        recovery_check - timedelta(minutes=2),
    )

    recovery_result = run_watchdog(table, recovery_check)

    assert recovery_result["incidents_detected"] == 0
    assert recovery_result["incidents_closed"] == 1

    stored = table.get_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#INVERTER_COMMUNICATION_LOSS#INV-02",
        }
    )["Item"]

    assert stored["status"] == "CLOSED"
    assert stored["closed_at"] == recovery_check.isoformat()


@mock_aws
def test_site_incident_closes_after_all_inverters_recover():
    table = create_test_table()

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    recovery_check = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )

    # All three inverters are stale.
    add_site_telemetry(table, first_check, age_minutes=15)

    first_result = run_watchdog(table, first_check)

    assert first_result["incidents_created"] == 1

    # All three inverters report again.
    add_site_telemetry(table, recovery_check, age_minutes=2)

    recovery_result = run_watchdog(table, recovery_check)

    assert recovery_result["incidents_detected"] == 0
    assert recovery_result["incidents_closed"] == 1

    stored = table.get_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#SITE_COMMUNICATION_LOSS",
        }
    )["Item"]

    assert stored["status"] == "CLOSED"



@mock_aws
def test_already_closed_incident_is_not_closed_again():
    table = create_test_table()

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    recovery_check = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )
    next_check = datetime(
        2026, 12, 6, 10, 30, tzinfo=timezone.utc
    )

    # Initially, INV-02 is stale.
    update_last_seen(
        table, "SITE-101", "INV-01",
        first_check - timedelta(minutes=2),
    )
    update_last_seen(
        table, "SITE-101", "INV-02",
        first_check - timedelta(minutes=15),
    )
    update_last_seen(
        table, "SITE-101", "INV-03",
        first_check - timedelta(minutes=3),
    )

    run_watchdog(table, first_check)

    # All three inverters report fresh telemetry.
    for inverter_id in ["INV-01", "INV-02", "INV-03"]:
        update_last_seen(
            table,
            "SITE-101",
            inverter_id,
            recovery_check - timedelta(minutes=2),
        )

    first_recovery = run_watchdog(table, recovery_check)

    assert first_recovery["incidents_closed"] == 1

    # Check again five minutes later. All devices remain healthy.
    second_recovery = run_watchdog(table, next_check)

    assert second_recovery["incidents_closed"] == 0
    assert second_recovery["incidents_detected"] == 0

    stored = table.get_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#INVERTER_COMMUNICATION_LOSS#INV-02",
        }
    )["Item"]

    assert stored["status"] == "CLOSED"
