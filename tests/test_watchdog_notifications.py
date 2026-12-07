
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import boto3
from botocore.exceptions import ClientError
from moto import mock_aws

from telemetry_repository import update_last_seen
from watchdog_handler import run_watchdog

from communication_incident_repository import (
    list_open_communication_incidents,
    close_communication_incident,
)


os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")

SNS_TOPIC_ARN = (
    "arn:aws:sns:ap-south-1:123456789012:"
    "solar-communication-alerts"
)


def create_test_table(table_name):
    """Create a mocked DynamoDB table."""

    dynamodb = boto3.resource(
        "dynamodb",
        region_name="ap-south-1",
    )

    return dynamodb.create_table(
        TableName=table_name,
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


def add_inverter_telemetry(table, now, ages):
    """Add last-seen timestamps for SITE-101."""

    for inverter_id, age in ages.items():
        update_last_seen(
            table,
            "SITE-101",
            inverter_id,
            now - timedelta(minutes=age),
        )


@mock_aws
def test_new_inverter_incident_sends_sns_notification():
    table = create_test_table("notification-test-inverter")

    now = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        now,
        {
            "INV-01": 2,
            "INV-02": 15,
            "INV-03": 3,
        },
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": SNS_TOPIC_ARN}),
        patch("watchdog_handler.boto3.client") as client_factory,
    ):
        mock_sns = client_factory.return_value
        mock_sns.publish.return_value = {
            "MessageId": "test-message-id"
        }

        result = run_watchdog(table, now)

    assert result["incidents_created"] == 1
    assert result["notifications_sent"] == 1

    client_factory.assert_called_once_with(
        "sns",
        region_name="ap-south-1",
    )

    mock_sns.publish.assert_called_once()

    message = mock_sns.publish.call_args.kwargs["Message"]

    assert "COMMUNICATION LOSS" in message
    assert "SITE-101" in message
    assert "INV-02" in message
    assert "INVERTER_COMMUNICATION_LOSS" in message

    assert (
        mock_sns.publish.call_args.kwargs["TopicArn"]
        == SNS_TOPIC_ARN
    )


@mock_aws
def test_repeated_detection_does_not_send_duplicate_notification():
    table = create_test_table("notification-test-duplicate")

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    second_check = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        first_check,
        {
            "INV-01": 15,
            "INV-02": 15,
            "INV-03": 15,
        },
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": SNS_TOPIC_ARN}),
        patch("watchdog_handler.boto3.client") as client_factory,
    ):
        mock_sns = client_factory.return_value
        mock_sns.publish.return_value = {
            "MessageId": "test-message-id"
        }

        first_result = run_watchdog(table, first_check)
        second_result = run_watchdog(table, second_check)

    assert first_result["notifications_sent"] == 1
    assert second_result["incidents_updated"] == 1
    assert second_result["notifications_sent"] == 0

    assert mock_sns.publish.call_count == 1


@mock_aws
def test_recovery_sends_sns_notification():
    table = create_test_table("notification-test-recovery")

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    recovery_check = datetime(
        2026, 12, 6, 10, 25, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        first_check,
        {
            "INV-01": 2,
            "INV-02": 15,
            "INV-03": 3,
        },
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": SNS_TOPIC_ARN}),
        patch("watchdog_handler.boto3.client") as client_factory,
    ):
        mock_sns = client_factory.return_value
        mock_sns.publish.return_value = {
            "MessageId": "test-message-id"
        }

        first_result = run_watchdog(table, first_check)

        update_last_seen(
            table,
            "SITE-101",
            "INV-02",
            recovery_check - timedelta(minutes=2),
        )

        recovery_result = run_watchdog(table, recovery_check)

    assert first_result["notifications_sent"] == 1
    assert recovery_result["incidents_closed"] == 1
    assert recovery_result["notifications_sent"] == 1

    assert mock_sns.publish.call_count == 2

    first_message = (
        mock_sns.publish.call_args_list[0].kwargs["Message"]
    )
    recovery_message = (
        mock_sns.publish.call_args_list[1].kwargs["Message"]
    )

    assert "COMMUNICATION LOSS" in first_message
    assert "COMMUNICATION RESTORED" in recovery_message
    assert "SITE-101" in recovery_message
    assert "INV-02" in recovery_message


@mock_aws
def test_reopened_incident_sends_sns_notification():
    table = create_test_table("notification-test-reopened")

    first_check = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )
    reopen_check = datetime(
        2026, 12, 6, 10, 30, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        first_check,
        {
            "INV-01": 2,
            "INV-02": 15,
            "INV-03": 3,
        },
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": SNS_TOPIC_ARN}),
        patch("watchdog_handler.boto3.client") as client_factory,
    ):
        mock_sns = client_factory.return_value
        mock_sns.publish.return_value = {
            "MessageId": "test-message-id"
        }

        first_result = run_watchdog(table, first_check)

        assert first_result["incidents_created"] == 1

        open_incidents = list_open_communication_incidents(table)

        assert len(open_incidents) == 1

        original_incident = open_incidents[0]

        assert (
            original_incident["incident_type"]
            == "INVERTER_COMMUNICATION_LOSS"
        )

        close_result = close_communication_incident(
            table,
            original_incident,
            closed_at=first_check + timedelta(minutes=1),
        )

        assert close_result["action"] == "CLOSED"

        # Keep INV-01 and INV-03 healthy.
        # Only INV-02 should remain stale.
        update_last_seen(
            table,
            "SITE-101",
            "INV-01",
            reopen_check - timedelta(minutes=2),
        )

        update_last_seen(
            table,
            "SITE-101",
            "INV-03",
            reopen_check - timedelta(minutes=2),
        )

        mock_sns.publish.reset_mock()

        reopened_result = run_watchdog(table, reopen_check)

    assert reopened_result["incidents_reopened"] == 1
    assert reopened_result["incidents_created"] == 0
    assert reopened_result["notifications_sent"] == 1

    mock_sns.publish.assert_called_once()

    message = mock_sns.publish.call_args.kwargs["Message"]

    assert "COMMUNICATION LOSS" in message
    assert "SITE-101" in message
    assert "INV-02" in message


@mock_aws
def test_watchdog_works_without_sns_configuration():
    table = create_test_table("notification-test-no-sns")

    now = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        now,
        {
            "INV-01": 2,
            "INV-02": 15,
            "INV-03": 3,
        },
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": ""}),
        patch("watchdog_handler.boto3.client") as client_factory,
    ):
        result = run_watchdog(table, now)

    assert result["incidents_created"] == 1
    assert result["notifications_sent"] == 0

    client_factory.assert_not_called()


@mock_aws
def test_sns_failure_does_not_interrupt_watchdog():
    table = create_test_table("notification-test-sns-failure")

    now = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        now,
        {
            "INV-01": 2,
            "INV-02": 15,
            "INV-03": 3,
        },
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": SNS_TOPIC_ARN}),
        patch("watchdog_handler.boto3.client") as client_factory,
    ):
        mock_sns = client_factory.return_value

        mock_sns.publish.side_effect = RuntimeError(
            "Simulated SNS service failure"
        )

        result = run_watchdog(table, now)

    assert result["incidents_created"] == 1

    assert result["notifications_attempted"] == 1
    assert result["notifications_sent"] == 0
    assert result["notifications_failed"] == 1

    assert len(result["failed_notifications"]) == 1

    assert (
        result["failed_notifications"][0]["error"]
        == "Simulated SNS service failure"
    )

    open_incidents = list_open_communication_incidents(table)

    assert len(open_incidents) == 1
    assert open_incidents[0]["status"] == "OPEN"


@mock_aws
def test_sns_retries_temporary_failure_then_succeeds():
    table = create_test_table("notification-test-retry-success")

    now = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        now,
        {
            "INV-01": 2,
            "INV-02": 15,
            "INV-03": 3,
        },
    )

    throttling_error = ClientError(
        {
            "Error": {
                "Code": "ThrottlingException",
                "Message": "Temporary SNS throttling",
            },
            "ResponseMetadata": {
                "HTTPStatusCode": 400,
            },
        },
        "Publish",
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": SNS_TOPIC_ARN}),
        patch("watchdog_handler.boto3.client") as client_factory,
        patch("watchdog_handler.time.sleep") as mock_sleep,
    ):
        mock_sns = client_factory.return_value

        mock_sns.publish.side_effect = [
            throttling_error,
            throttling_error,
            {"MessageId": "test-message-123"},
        ]

        result = run_watchdog(table, now)

    assert result["incidents_created"] == 1
    assert result["notifications_attempted"] == 1
    assert result["notifications_sent"] == 1
    assert result["notifications_failed"] == 0

    assert mock_sns.publish.call_count == 3

    assert [
        call.args for call in mock_sleep.call_args_list
    ] == [(1,), (2,)]


@mock_aws
def test_sns_retry_stops_after_maximum_attempts():
    table = create_test_table("notification-test-retry-exhausted")

    now = datetime(
        2026, 12, 6, 10, 20, tzinfo=timezone.utc
    )

    add_inverter_telemetry(
        table,
        now,
        {
            "INV-01": 2,
            "INV-02": 15,
            "INV-03": 3,
        },
    )

    throttling_error = ClientError(
        {
            "Error": {
                "Code": "ThrottlingException",
                "Message": "Temporary SNS throttling",
            },
            "ResponseMetadata": {
                "HTTPStatusCode": 400,
            },
        },
        "Publish",
    )

    with (
        patch.dict(os.environ, {"SNS_TOPIC_ARN": SNS_TOPIC_ARN}),
        patch("watchdog_handler.boto3.client") as client_factory,
        patch("watchdog_handler.time.sleep") as mock_sleep,
    ):
        mock_sns = client_factory.return_value
        mock_sns.publish.side_effect = throttling_error

        result = run_watchdog(table, now)

    assert result["incidents_created"] == 1
    assert result["notifications_attempted"] == 1
    assert result["notifications_sent"] == 0
    assert result["notifications_failed"] == 1

    assert mock_sns.publish.call_count == 3

    assert [
        call.args for call in mock_sleep.call_args_list
    ] == [(1,), (2,)]

    assert len(result["failed_notifications"]) == 1

    # The incident remains saved even when all SNS attempts fail.
    open_incidents = list_open_communication_incidents(table)

    assert len(open_incidents) == 1
    assert open_incidents[0]["status"] == "OPEN"
