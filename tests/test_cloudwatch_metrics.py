
import os
from datetime import datetime, timezone

import boto3
import pytest
from moto import mock_aws

from cloudwatch_metrics import (
    DEFAULT_NAMESPACE,
    METRIC_UNITS,
    publish_watchdog_metrics,
)


@pytest.fixture
def cloudwatch_environment(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("CLOUDWATCH_METRICS_ENABLED", "true")
    monkeypatch.delenv("CLOUDWATCH_NAMESPACE", raising=False)


@mock_aws
def test_publishes_all_watchdog_metrics(cloudwatch_environment):
    metrics = {
        "DevicesChecked": 12,
        "HealthyDevices": 8,
        "StaleDevices": 2,
        "UnknownDevices": 2,
        "IncidentsDetected": 2,
        "IncidentsCreated": 1,
        "IncidentsUpdated": 1,
        "IncidentsReopened": 0,
        "IncidentsClosed": 1,
        "NotificationsSent": 1,
        "NotificationsFailed": 0,
    }

    timestamp = datetime(
        2026, 12, 7, 10, 0, tzinfo=timezone.utc
    )

    count = publish_watchdog_metrics(metrics, timestamp)

    assert count == len(METRIC_UNITS)

    client = boto3.client(
        "cloudwatch",
        region_name="ap-south-1",
    )

    response = client.list_metrics(
        Namespace=DEFAULT_NAMESPACE
    )

    published_names = {
        item["MetricName"]
        for item in response["Metrics"]
    }

    assert published_names == set(METRIC_UNITS)


@mock_aws
def test_publishes_only_supplied_metrics(cloudwatch_environment):
    metrics = {
        "DevicesChecked": 12,
        "StaleDevices": 2,
    }

    count = publish_watchdog_metrics(metrics)

    assert count == 2

    client = boto3.client(
        "cloudwatch",
        region_name="ap-south-1",
    )

    response = client.list_metrics(
        Namespace=DEFAULT_NAMESPACE
    )

    published_names = {
        item["MetricName"]
        for item in response["Metrics"]
    }

    assert published_names == {
        "DevicesChecked",
        "StaleDevices",
    }


def test_publishing_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv(
        "CLOUDWATCH_METRICS_ENABLED",
        raising=False,
    )

    assert publish_watchdog_metrics(
        {"DevicesChecked": 12}
    ) == 0


def test_rejects_non_dictionary_metrics(cloudwatch_environment):
    with pytest.raises(TypeError, match="metrics must be a dictionary"):
        publish_watchdog_metrics(["DevicesChecked", 12])


def test_rejects_non_numeric_metric_values(cloudwatch_environment):
    with pytest.raises(ValueError, match="must be a numeric value"):
        publish_watchdog_metrics(
            {"DevicesChecked": "twelve"}
        )


def test_rejects_boolean_metric_values(cloudwatch_environment):
    with pytest.raises(ValueError, match="must be a numeric value"):
        publish_watchdog_metrics(
            {"DevicesChecked": True}
        )


def test_rejects_negative_metric_values(cloudwatch_environment):
    with pytest.raises(ValueError, match="cannot be negative"):
        publish_watchdog_metrics(
            {"StaleDevices": -1}
        )


def test_rejects_unknown_metric_names(cloudwatch_environment):
    assert publish_watchdog_metrics(
        {"UnknownMetric": 10}
    ) == 0


def test_rejects_naive_timestamp(cloudwatch_environment):
    timestamp = datetime(2026, 12, 7, 10, 0)

    with pytest.raises(ValueError, match="timezone-aware"):
        publish_watchdog_metrics(
            {"DevicesChecked": 12},
            timestamp,
        )


def test_rejects_invalid_timestamp_type(cloudwatch_environment):
    with pytest.raises(TypeError, match="timestamp must be a datetime"):
        publish_watchdog_metrics(
            {"DevicesChecked": 12},
            "2026-12-07",
        )


def test_rejects_empty_namespace(cloudwatch_environment, monkeypatch):
    monkeypatch.setenv("CLOUDWATCH_NAMESPACE", "   ")

    with pytest.raises(ValueError, match="namespace cannot be empty"):
        publish_watchdog_metrics(
            {"DevicesChecked": 12}
        )
