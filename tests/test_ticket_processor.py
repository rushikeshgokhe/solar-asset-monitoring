
import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")

import boto3
from moto import mock_aws

spec = importlib.util.spec_from_file_location(
    "ticket_handler",
    Path(__file__).resolve().parents[1]
    / "src"
    / "ticket_processor"
    / "handler.py",
)
ticket_handler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ticket_handler)


SAMPLE_MSG = {
    "incident_id": "inc-999",
    "site_id": "SITE-101",
    "inverter_id": "INV-01",
    "incident_type": "ZERO_POWER",
    "severity": "HIGH",
    "first_detected": "2026-10-01 10:00:00",
    "last_detected": "2026-10-01 10:15:00",
    "occurrence_count": 4,
    "status": "OPEN",
}


def create_incident_table():
    dynamodb = boto3.resource(
        "dynamodb",
        region_name="ap-south-1",
    )

    table = dynamodb.create_table(
        TableName="incidents-jira-test",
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

    table.put_item(
        Item={
            "pk": "SITE-101#INV-01",
            "sk": "INCIDENT#ZERO_POWER#2026-10-01 10:00:00",
            "record_type": "INCIDENT",
            "incident_id": "inc-999",
            "status": "OPEN",
        }
    )

    return dynamodb, table


def make_sqs_event(message=SAMPLE_MSG):
    return {
        "Records": [
            {"body": json.dumps(message)}
        ]
    }


@mock_aws
def test_creates_jira_ticket_once_and_skips_duplicate_sqs_delivery(
    monkeypatch,
):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("INCIDENTS_TABLE", "incidents-jira-test")

    dynamodb, table = create_incident_table()
    monkeypatch.setattr(ticket_handler, "_dynamodb", dynamodb)

    created_calls = []
    comment_calls = []

    def fake_create(incident):
        created_calls.append(incident["incident_id"])
        return "SOLAR-101"

    def fake_comment(ticket_key, incident):
        comment_calls.append((ticket_key, incident["status"]))

    monkeypatch.setattr(
        ticket_handler,
        "create_jira_issue",
        fake_create,
    )
    monkeypatch.setattr(
        ticket_handler,
        "comment_jira_issue",
        fake_comment,
    )

    # First delivery creates the Jira ticket.
    result1 = ticket_handler.handler(
        make_sqs_event(),
        None,
    )["processed"][0]

    assert result1 == {
        "action": "created",
        "jira_ticket_id": "SOLAR-101",
    }
    assert len(created_calls) == 1

    saved = table.get_item(
        Key={
            "pk": "SITE-101#INV-01",
            "sk": "INCIDENT#ZERO_POWER#2026-10-01 10:00:00",
        }
    )["Item"]

    assert saved["jira_ticket_id"] == "SOLAR-101"
    assert saved["jira_ticket_status"] == "CREATED"
    assert "jira_ticket_lock_until" not in saved
    assert "jira_ticket_attempt_id" not in saved

    # Duplicate delivery skips creating another Jira ticket.
    result2 = ticket_handler.handler(
        make_sqs_event(),
        None,
    )["processed"][0]

    assert result2 == {
        "action": "duplicate_skipped",
        "jira_ticket_id": "SOLAR-101",
    }
    assert len(created_calls) == 1

    # Closing the incident adds a recovery comment.
    closed_message = {
        **SAMPLE_MSG,
        "status": "CLOSED",
    }

    result3 = ticket_handler.handler(
        make_sqs_event(closed_message),
        None,
    )["processed"][0]

    assert result3 == {
        "action": "updated_closed",
        "jira_ticket_id": "SOLAR-101",
    }
    assert comment_calls == [("SOLAR-101", "CLOSED")]


@mock_aws
def test_active_reservation_prevents_another_ticket_creation(
    monkeypatch,
):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("INCIDENTS_TABLE", "incidents-jira-test")

    dynamodb, table = create_incident_table()
    monkeypatch.setattr(ticket_handler, "_dynamodb", dynamodb)

    table.update_item(
        Key={
            "pk": "SITE-101#INV-01",
            "sk": "INCIDENT#ZERO_POWER#2026-10-01 10:00:00",
        },
        UpdateExpression=(
            "SET jira_ticket_status = :status, "
            "jira_ticket_lock_until = :lock, "
            "jira_ticket_attempt_id = :attempt"
        ),
        ExpressionAttributeValues={
            ":status": "CREATING",
            ":lock": int(time.time()) + 60,
            ":attempt": "another-execution",
        },
    )

    created_calls = []

    def fake_create(incident):
        created_calls.append(incident["incident_id"])
        return "SOLAR-102"

    monkeypatch.setattr(
        ticket_handler,
        "create_jira_issue",
        fake_create,
    )

    result = ticket_handler.handler(
        make_sqs_event(),
        None,
    )["processed"][0]

    assert result == {"action": "in_progress"}
    assert created_calls == []


@mock_aws
def test_failed_creation_releases_reservation_and_allows_retry(
    monkeypatch,
):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("INCIDENTS_TABLE", "incidents-jira-test")

    dynamodb, table = create_incident_table()
    monkeypatch.setattr(ticket_handler, "_dynamodb", dynamodb)

    create_attempts = []

    def fake_create(incident):
        create_attempts.append(incident["incident_id"])

        if len(create_attempts) == 1:
            raise RuntimeError("Simulated Jira connection failure")

        return "SOLAR-103"

    monkeypatch.setattr(
        ticket_handler,
        "create_jira_issue",
        fake_create,
    )

    # First attempt fails. The reservation should be released.
    with pytest.raises(
        RuntimeError,
        match="Simulated Jira connection failure",
    ):
        ticket_handler.handler(
            make_sqs_event(),
            None,
        )

    saved_after_failure = table.get_item(
        Key={
            "pk": "SITE-101#INV-01",
            "sk": "INCIDENT#ZERO_POWER#2026-10-01 10:00:00",
        }
    )["Item"]

    assert saved_after_failure["jira_ticket_status"] == "FAILED"
    assert "jira_ticket_lock_until" not in saved_after_failure
    assert "jira_ticket_attempt_id" not in saved_after_failure

    # A retry can reserve the incident and create the ticket.
    result = ticket_handler.handler(
        make_sqs_event(),
        None,
    )["processed"][0]

    assert result == {
        "action": "created",
        "jira_ticket_id": "SOLAR-103",
    }
    assert len(create_attempts) == 2

    saved_after_retry = table.get_item(
        Key={
            "pk": "SITE-101#INV-01",
            "sk": "INCIDENT#ZERO_POWER#2026-10-01 10:00:00",
        }
    )["Item"]

    assert saved_after_retry["jira_ticket_id"] == "SOLAR-103"
    assert saved_after_retry["jira_ticket_status"] == "CREATED"
    assert "jira_ticket_lock_until" not in saved_after_retry
    assert "jira_ticket_attempt_id" not in saved_after_retry
