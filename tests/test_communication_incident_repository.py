
import os
from datetime import datetime, timezone

import boto3
import pytest
from moto import mock_aws

from communication_incident_repository import (
    build_communication_incident_item,
    persist_communication_incident,
    persist_communication_incidents,
)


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
        TableName="solar-communication-test",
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


def site_incident():
    return {
        "incident_type": "SITE_COMMUNICATION_LOSS",
        "site_id": "SITE-101",
        "inverter_id": None,
        "affected_inverters": ["INV-01", "INV-02", "INV-03"],
        "severity": "HIGH",
    }


def inverter_incident():
    return {
        "incident_type": "INVERTER_COMMUNICATION_LOSS",
        "site_id": "SITE-101",
        "inverter_id": "INV-02",
        "affected_inverters": ["INV-02"],
        "severity": "MEDIUM",
    }


def test_build_site_communication_incident_item():
    detected_at = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    item = build_communication_incident_item(
        site_incident(),
        detected_at,
    )

    assert item["pk"] == "COMM#SITE#SITE-101"
    assert item["sk"] == "ACTIVE#SITE_COMMUNICATION_LOSS"
    assert item["record_type"] == "COMMUNICATION_INCIDENT"
    assert item["incident_type"] == "SITE_COMMUNICATION_LOSS"
    assert item["status"] == "OPEN"
    assert item["severity"] == "HIGH"
    assert item["check_count"] == 1


def test_build_inverter_communication_incident_item():
    item = build_communication_incident_item(
        inverter_incident()
    )

    assert item["pk"] == "COMM#SITE#SITE-101"
    assert item["sk"] == "ACTIVE#INVERTER_COMMUNICATION_LOSS#INV-02"
    assert item["inverter_id"] == "INV-02"


def test_missing_site_id_is_rejected():
    incident = site_incident()
    incident["site_id"] = ""

    with pytest.raises(ValueError):
        build_communication_incident_item(incident)


def test_inverter_incident_requires_inverter_id():
    incident = inverter_incident()
    incident["inverter_id"] = None

    with pytest.raises(ValueError):
        build_communication_incident_item(incident)


def test_unsupported_incident_type_is_rejected():
    incident = site_incident()
    incident["incident_type"] = "UNKNOWN_TYPE"

    with pytest.raises(ValueError):
        build_communication_incident_item(incident)


@mock_aws
def test_first_detection_creates_incident():
    table = create_test_table()

    detected_at = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    result = persist_communication_incident(
        table,
        site_incident(),
        detected_at,
    )

    assert result["action"] == "CREATED"
    assert result["status"] == "OPEN"
    assert result["check_count"] == 1

    stored = table.get_item(
        Key={
            "pk": "COMM#SITE#SITE-101",
            "sk": "ACTIVE#SITE_COMMUNICATION_LOSS",
        }
    )["Item"]

    assert stored["incident_id"] == result["incident_id"]
    assert stored["status"] == "OPEN"


@mock_aws
def test_repeated_detection_updates_same_incident():
    table = create_test_table()

    first_time = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    second_time = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )

    first = persist_communication_incident(
        table,
        site_incident(),
        first_time,
    )

    second = persist_communication_incident(
        table,
        site_incident(),
        second_time,
    )

    assert first["action"] == "CREATED"
    assert second["action"] == "UPDATED"
    assert second["incident_id"] == first["incident_id"]
    assert second["check_count"] == 2
    assert second["first_detected"] == first["first_detected"]
    assert second["last_detected"] == second_time.isoformat()


@mock_aws
def test_closed_incident_is_reopened_with_new_incident_id():
    table = create_test_table()

    first_time = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    reopened_time = datetime(
        2026, 12, 6, 11, 0, tzinfo=timezone.utc
    )

    first = persist_communication_incident(
        table,
        site_incident(),
        first_time,
    )

    # Simulate the incident being recovered and closed.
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

    reopened = persist_communication_incident(
        table,
        site_incident(),
        reopened_time,
    )

    assert reopened["action"] == "REOPENED"
    assert reopened["status"] == "OPEN"
    assert reopened["incident_id"] != first["incident_id"]
    assert reopened["check_count"] == 1
    assert reopened["first_detected"] == reopened_time.isoformat()


@mock_aws
def test_site_and_inverter_incidents_are_stored_separately():
    table = create_test_table()

    site_result = persist_communication_incident(
        table,
        site_incident(),
    )

    inverter_result = persist_communication_incident(
        table,
        inverter_incident(),
    )

    assert site_result["action"] == "CREATED"
    assert inverter_result["action"] == "CREATED"

    items = table.scan()["Items"]

    communication_items = [
        item
        for item in items
        if item.get("record_type") == "COMMUNICATION_INCIDENT"
    ]

    assert len(communication_items) == 2


@mock_aws
def test_persist_multiple_communication_incidents():
    table = create_test_table()

    results = persist_communication_incidents(
        table,
        [
            site_incident(),
            inverter_incident(),
        ],
    )

    assert len(results) == 2
    assert all(result["action"] == "CREATED" for result in results)
