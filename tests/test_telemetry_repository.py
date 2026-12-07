
import os
from datetime import datetime, timezone, timedelta

import boto3
import pytest
from moto import mock_aws

from telemetry_repository import (
    normalize_utc_timestamp,
    build_last_seen_item,
    update_last_seen,
    load_last_seen,
)


os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")


def create_test_table():
    """Create a mocked DynamoDB table for repository tests."""

    dynamodb = boto3.resource(
        "dynamodb",
        region_name="ap-south-1",
    )

    return dynamodb.create_table(
        TableName="solar-test",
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


def test_normalize_naive_timestamp_as_utc():
    timestamp = datetime(2026, 12, 4, 10, 20, 0)

    result = normalize_utc_timestamp(timestamp)

    assert result == datetime(
        2026, 12, 4, 10, 20, 0, tzinfo=timezone.utc
    )
    assert result.utcoffset() == timedelta(0)


def test_normalize_utc_aware_timestamp():
    timestamp = datetime(
        2026, 12, 4, 10, 20, 0, tzinfo=timezone.utc
    )

    result = normalize_utc_timestamp(timestamp)

    assert result == timestamp


def test_convert_other_timezone_to_utc():
    india_timezone = timezone(timedelta(hours=5, minutes=30))

    timestamp = datetime(
        2026, 12, 4, 15, 50, 0, tzinfo=india_timezone
    )

    result = normalize_utc_timestamp(timestamp)

    assert result == datetime(
        2026, 12, 4, 10, 20, 0, tzinfo=timezone.utc
    )


def test_build_last_seen_item():
    timestamp = datetime(2026, 12, 4, 10, 20, 0)

    item = build_last_seen_item(
        "SITE-101",
        "INV-01",
        timestamp,
    )

    assert item["pk"] == "SITE-101#INV-01"
    assert item["sk"] == "DEVICE#LAST_SEEN"
    assert item["record_type"] == "LAST_SEEN"
    assert item["site_id"] == "SITE-101"
    assert item["inverter_id"] == "INV-01"
    assert item["last_seen"] == "2026-12-04T10:20:00+00:00"


def test_missing_device_identity_is_rejected():
    timestamp = datetime(2026, 12, 4, 10, 20, 0)

    with pytest.raises(ValueError):
        build_last_seen_item("", "INV-01", timestamp)


def test_invalid_timestamp_type_is_rejected():
    with pytest.raises(TypeError):
        normalize_utc_timestamp("2026-12-04 10:20:00")


@mock_aws
def test_update_last_seen_creates_first_record():
    table = create_test_table()

    timestamp = datetime(2026, 12, 4, 10, 20)

    result = update_last_seen(
        table, "SITE-101", "INV-01", timestamp
    )

    assert result == "UPDATED"

    item = table.get_item(
        Key={
            "pk": "SITE-101#INV-01",
            "sk": "DEVICE#LAST_SEEN",
        }
    )["Item"]

    assert item["last_seen"] == "2026-12-04T10:20:00+00:00"


@mock_aws
def test_update_last_seen_accepts_newer_timestamp():
    table = create_test_table()

    first = datetime(2026, 12, 4, 10, 20)
    newer = datetime(2026, 12, 4, 10, 25)

    update_last_seen(table, "SITE-101", "INV-01", first)

    result = update_last_seen(
        table, "SITE-101", "INV-01", newer
    )

    assert result == "UPDATED"


@mock_aws
def test_old_timestamp_cannot_overwrite_newer_timestamp():
    table = create_test_table()

    newer = datetime(2026, 12, 4, 10, 25)
    older = datetime(2026, 12, 4, 10, 15)

    update_last_seen(table, "SITE-101", "INV-01", newer)

    result = update_last_seen(
        table, "SITE-101", "INV-01", older
    )

    item = table.get_item(
        Key={
            "pk": "SITE-101#INV-01",
            "sk": "DEVICE#LAST_SEEN",
        }
    )["Item"]

    assert result == "UNCHANGED"
    assert item["last_seen"] == "2026-12-04T10:25:00+00:00"


@mock_aws
def test_duplicate_timestamp_does_not_create_an_update():
    table = create_test_table()

    timestamp = datetime(2026, 12, 4, 10, 20)

    update_last_seen(table, "SITE-101", "INV-01", timestamp)

    result = update_last_seen(
        table, "SITE-101", "INV-01", timestamp
    )

    assert result == "UNCHANGED"


@mock_aws
def test_load_last_seen_reads_only_last_seen_records():
    table = create_test_table()

    timestamp1 = datetime(2026, 12, 4, 10, 20)
    timestamp2 = datetime(2026, 12, 4, 10, 25)

    update_last_seen(table, "SITE-101", "INV-01", timestamp1)
    update_last_seen(table, "SITE-101", "INV-02", timestamp2)

    # Add an unrelated incident record.
    table.put_item(
        Item={
            "pk": "SITE-101#INV-01",
            "sk": "INCIDENT#ZERO_POWER#2026-12-04T10:00:00",
            "record_type": "INCIDENT",
            "site_id": "SITE-101",
        }
    )

    # Add an unrelated event record.
    table.put_item(
        Item={
            "pk": "SITE-101#INV-01",
            "sk": "2026-12-04T10:20:00#ZERO_POWER",
            "record_type": "EVENT",
            "site_id": "SITE-101",
        }
    )

    result = load_last_seen(table)

    assert len(result) == 2

    assert result[("SITE-101", "INV-01")] == datetime(
        2026, 12, 4, 10, 20, tzinfo=timezone.utc
    )

    assert result[("SITE-101", "INV-02")] == datetime(
        2026, 12, 4, 10, 25, tzinfo=timezone.utc
    )


def test_load_last_seen_handles_multiple_pages():
    """Verify that load_last_seen continues after a partial scan result."""

    first_timestamp = datetime(
        2026, 12, 4, 10, 20, tzinfo=timezone.utc
    )
    second_timestamp = datetime(
        2026, 12, 4, 10, 25, tzinfo=timezone.utc
    )

    class FakeTable:
        def __init__(self):
            self.calls = 0

        def scan(self, **kwargs):
            self.calls += 1

            if self.calls == 1:
                return {
                    "Items": [
                        {
                            "record_type": "LAST_SEEN",
                            "site_id": "SITE-101",
                            "inverter_id": "INV-01",
                            "last_seen": first_timestamp.isoformat(),
                        }
                    ],
                    "LastEvaluatedKey": {
                        "pk": "SITE-101#INV-01",
                        "sk": "DEVICE#LAST_SEEN",
                    },
                }

            if self.calls == 2:
                assert "ExclusiveStartKey" in kwargs

                return {
                    "Items": [
                        {
                            "record_type": "LAST_SEEN",
                            "site_id": "SITE-101",
                            "inverter_id": "INV-02",
                            "last_seen": second_timestamp.isoformat(),
                        }
                    ]
                }

            raise AssertionError("Unexpected extra scan request")

    table = FakeTable()

    result = load_last_seen(table)

    assert table.calls == 2
    assert len(result) == 2

    assert result[("SITE-101", "INV-01")] == first_timestamp
    assert result[("SITE-101", "INV-02")] == second_timestamp
