
"""CloudWatch custom metrics for the solar communication watchdog."""

import logging
import os
from datetime import datetime, timezone

import boto3


logger = logging.getLogger(__name__)

DEFAULT_NAMESPACE = "SolarMonitoring/CommunicationWatchdog"

METRIC_UNITS = {
    "DevicesChecked": "Count",
    "HealthyDevices": "Count",
    "StaleDevices": "Count",
    "UnknownDevices": "Count",
    "IncidentsDetected": "Count",
    "IncidentsCreated": "Count",
    "IncidentsUpdated": "Count",
    "IncidentsReopened": "Count",
    "IncidentsClosed": "Count",
    "NotificationsSent": "Count",
    "NotificationsFailed": "Count",
}


def publish_watchdog_metrics(metrics, timestamp=None):
    """
    Publish watchdog execution metrics to CloudWatch.

    Returns the number of metrics published.

    Returns zero when CloudWatch publishing is disabled.
    Raises an exception if the CloudWatch API call fails.
    """

    if os.environ.get("CLOUDWATCH_METRICS_ENABLED", "false").lower() != "true":
        logger.info("CloudWatch custom metrics publishing is disabled.")
        return 0

    if not isinstance(metrics, dict):
        raise TypeError("metrics must be a dictionary")

    namespace = os.environ.get(
        "CLOUDWATCH_NAMESPACE",
        DEFAULT_NAMESPACE,
    )

    if not namespace.strip():
        raise ValueError("CloudWatch namespace cannot be empty")

    if timestamp is None:
        timestamp = datetime.now(timezone.utc)

    if not isinstance(timestamp, datetime):
        raise TypeError("timestamp must be a datetime")

    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")

    metric_data = []

    for metric_name, unit in METRIC_UNITS.items():
        if metric_name not in metrics:
            continue

        value = metrics[metric_name]

        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(
                f"{metric_name} must be a numeric value"
            )

        if value < 0:
            raise ValueError(
                f"{metric_name} cannot be negative"
            )

        metric_data.append({
            "MetricName": metric_name,
            "Value": value,
            "Unit": unit,
            "Timestamp": timestamp,
        })

    if not metric_data:
        return 0

    cloudwatch = boto3.client(
        "cloudwatch",
        region_name=os.environ.get("AWS_REGION", "ap-south-1"),
    )

    # CloudWatch accepts up to 1000 metric data points per request.
    cloudwatch.put_metric_data(
        Namespace=namespace,
        MetricData=metric_data,
    )

    logger.info(
        "Published %s watchdog metrics to CloudWatch namespace %s",
        len(metric_data),
        namespace,
    )

    return len(metric_data)
