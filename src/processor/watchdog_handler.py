
"""Entry point for checking inverter communication health."""

import json
import logging
import os
import time
from datetime import datetime, timezone

import boto3

from botocore.exceptions import (
    ClientError,
    EndpointConnectionError,
    ConnectTimeoutError,
    ReadTimeoutError,
    ConnectionClosedError,
    HTTPClientError,
)

from telemetry_repository import load_last_seen

from communication_watchdog import (
    detect_communication_incidents,
    get_device_health_counts,
)

from communication_recovery import (
    is_communication_incident_recovered,
)

from communication_incident_repository import (
    persist_communication_incidents,
    list_open_communication_incidents,
    close_communication_incident,
)

from cloudwatch_metrics import publish_watchdog_metrics


logger = logging.getLogger()
logger.setLevel(logging.INFO)

_dynamodb = None

# SNS retry configuration.
SNS_MAX_ATTEMPTS = 3
SNS_BASE_DELAY_SECONDS = 1

RETRYABLE_SNS_ERROR_CODES = {
    "Throttling",
    "ThrottlingException",
    "TooManyRequestsException",
    "RequestTimeout",
    "RequestTimeoutException",
    "InternalError",
    "InternalFailure",
    "ServiceUnavailable",
    "ServiceUnavailableException",
}


def get_table():
    """Return the DynamoDB table containing telemetry and incidents."""

    global _dynamodb

    table_name = os.environ.get("INCIDENTS_TABLE")

    if not table_name:
        raise ValueError(
            "INCIDENTS_TABLE environment variable is required"
        )

    if _dynamodb is None:
        _dynamodb = boto3.resource("dynamodb")

    return _dynamodb.Table(table_name)


def is_retryable_sns_error(error):
    """Determine whether an SNS error is temporary and retryable."""

    if isinstance(
        error,
        (
            EndpointConnectionError,
            ConnectTimeoutError,
            ReadTimeoutError,
            ConnectionClosedError,
            HTTPClientError,
        ),
    ):
        return True

    if isinstance(error, ClientError):
        response = error.response

        error_code = response.get(
            "Error", {}
        ).get("Code", "")

        status_code = response.get(
            "ResponseMetadata", {}
        ).get("HTTPStatusCode")

        if error_code in RETRYABLE_SNS_ERROR_CODES:
            return True

        if status_code in (429, 500, 502, 503, 504):
            return True

    return False


def publish_communication_notification(incident, event_type):
    """
    Publish a communication notification to SNS.

    Retries temporary SNS errors up to SNS_MAX_ATTEMPTS.

    Returns False when SNS is not configured.
    Raises an exception if all attempts fail or a permanent
    error occurs.
    """

    topic_arn = os.environ.get("SNS_TOPIC_ARN")

    if not topic_arn:
        return False

    sns = boto3.client(
        "sns",
        region_name=os.environ.get(
            "AWS_REGION",
            "ap-south-1",
        ),
    )

    site_id = incident.get("site_id", "Unknown")
    inverter_id = incident.get("inverter_id") or "All inverters"
    incident_type = incident.get("incident_type", "Unknown")
    incident_id = incident.get("incident_id", "Unknown")
    severity = incident.get("severity", "UNKNOWN")

    if event_type == "CLOSED":
        subject = "Solar monitoring: communication restored"
        heading = "COMMUNICATION RESTORED"
        status_message = "Communication has recovered."
    else:
        subject = "Solar monitoring: communication loss detected"
        heading = "COMMUNICATION LOSS"
        status_message = "Communication loss has been detected."

    lines = [
        heading,
        "",
        status_message,
        "",
        f"Event: {event_type}",
        f"Site: {site_id}",
        f"Inverter: {inverter_id}",
        f"Incident type: {incident_type}",
        f"Severity: {severity}",
        f"Incident ID: {incident_id}",
        f"Status: {incident.get('status', 'UNKNOWN')}",
        f"First detected: {incident.get('first_detected', 'Unknown')}",
        f"Last checked: {incident.get('last_checked', 'Unknown')}",
    ]

    affected_inverters = incident.get(
        "affected_inverters",
        [],
    )

    if affected_inverters:
        lines.extend([
            "",
            "Affected inverters:",
            ", ".join(affected_inverters),
        ])

    if event_type == "CLOSED":
        lines.append(
            f"Closed at: {incident.get('closed_at', 'Unknown')}"
        )

    message = "\n".join(lines)

    for attempt in range(1, SNS_MAX_ATTEMPTS + 1):
        try:
            response = sns.publish(
                TopicArn=topic_arn,
                Subject=subject,
                Message=message,
            )

            logger.info(
                json.dumps({
                    "event": "communication_sns_notification_sent",
                    "notification_type": event_type,
                    "incident_id": incident_id,
                    "site_id": site_id,
                    "attempt": attempt,
                    "message_id": response.get("MessageId"),
                })
            )

            return True

        except Exception as exc:
            retryable = is_retryable_sns_error(exc)

            if not retryable:
                logger.exception(
                    json.dumps({
                        "event": "communication_sns_permanent_failure",
                        "incident_id": incident_id,
                        "notification_type": event_type,
                        "attempt": attempt,
                        "error": str(exc),
                    })
                )
                raise

            if attempt >= SNS_MAX_ATTEMPTS:
                logger.exception(
                    json.dumps({
                        "event": "communication_sns_retry_exhausted",
                        "incident_id": incident_id,
                        "notification_type": event_type,
                        "attempt": attempt,
                        "error": str(exc),
                    })
                )
                raise

            delay = SNS_BASE_DELAY_SECONDS * (
                2 ** (attempt - 1)
            )

            logger.warning(
                json.dumps({
                    "event": "communication_sns_retry",
                    "incident_id": incident_id,
                    "notification_type": event_type,
                    "attempt": attempt,
                    "next_attempt": attempt + 1,
                    "delay_seconds": delay,
                    "error": str(exc),
                })
            )

            time.sleep(delay)

    return False


def run_watchdog(table, now=None):
    """
    Detect communication loss, calculate health metrics,
    persist incidents, close recovered incidents, and notify SNS.
    """

    if now is None:
        now = datetime.now(timezone.utc)

    # Step 1: Load latest telemetry timestamps.
    last_seen = load_last_seen(table)

    # Step 2: Calculate health metrics for all expected inverters.
    health_metrics = get_device_health_counts(
        last_seen=last_seen,
        now=now,
    )

    # Step 3: Detect communication problems.
    incidents = detect_communication_incidents(
        last_seen=last_seen,
        now=now,
    )

    # Step 4: Persist detected incidents.
    persisted_incidents = persist_communication_incidents(
        table=table,
        incidents=incidents,
        detected_at=now,
    )

    # Step 5: Find open communication incidents.
    open_incidents = list_open_communication_incidents(table)

    # Step 6: Check recovery.
    closed_incidents = []
    unchanged_incidents = []

    for incident in open_incidents:
        recovered = is_communication_incident_recovered(
            incident=incident,
            last_seen=last_seen,
            now=now,
        )

        if recovered:
            result = close_communication_incident(
                table=table,
                incident=incident,
                closed_at=now,
            )

            if result["action"] == "CLOSED":
                closed_incidents.append(result)
            else:
                unchanged_incidents.append(result)

    # Step 7: Prepare meaningful notification events.
    notification_events = [
        item
        for item in persisted_incidents
        if item["action"] in ("CREATED", "REOPENED")
    ]

    notification_events.extend(closed_incidents)

    notifications_sent = 0
    notifications_failed = 0
    notifications_attempted = 0
    failed_notifications = []

    # Step 8: Publish SNS notifications independently.
    for incident in notification_events:
        notifications_attempted += 1

        try:
            sent = publish_communication_notification(
                incident,
                incident["action"],
            )

            if sent:
                notifications_sent += 1

        except Exception as exc:
            notifications_failed += 1

            failure = {
                "incident_id": incident.get(
                    "incident_id",
                    "Unknown",
                ),
                "event_type": incident.get(
                    "action",
                    "Unknown",
                ),
                "error": str(exc),
            }

            failed_notifications.append(failure)

            logger.exception(
                json.dumps({
                    "event": "communication_sns_notification_failed",
                    "incident_id": failure["incident_id"],
                    "notification_type": failure["event_type"],
                    "error": failure["error"],
                })
            )

    # Step 9: Prepare execution summary.
    result = {
        # Device health metrics.
        "devices_checked": health_metrics["devices_checked"],
        "healthy_devices": health_metrics["healthy_devices"],
        "stale_devices": health_metrics["stale_devices"],
        "unknown_devices": health_metrics["unknown_devices"],

        # Incident metrics.
        "incidents_detected": len(incidents),

        "incidents_created": sum(
            1 for item in persisted_incidents
            if item["action"] == "CREATED"
        ),

        "incidents_updated": sum(
            1 for item in persisted_incidents
            if item["action"] == "UPDATED"
        ),

        "incidents_reopened": sum(
            1 for item in persisted_incidents
            if item["action"] == "REOPENED"
        ),

        "incidents_closed": len(closed_incidents),
        "incidents_unchanged": len(unchanged_incidents),

        # Notification metrics.
        "notifications_attempted": notifications_attempted,
        "notifications_sent": notifications_sent,
        "notifications_failed": notifications_failed,
        "failed_notifications": failed_notifications,

        # Detailed records.
        "incidents": incidents,
        "persisted_incidents": persisted_incidents,
        "closed_incidents": closed_incidents,
    }

    # Step 10: Prepare CloudWatch custom metric values.
    cloudwatch_metric_values = {
        "DevicesChecked": result["devices_checked"],
        "HealthyDevices": result["healthy_devices"],
        "StaleDevices": result["stale_devices"],
        "UnknownDevices": result["unknown_devices"],
        "IncidentsDetected": result["incidents_detected"],
        "IncidentsCreated": result["incidents_created"],
        "IncidentsUpdated": result["incidents_updated"],
        "IncidentsReopened": result["incidents_reopened"],
        "IncidentsClosed": result["incidents_closed"],
        "NotificationsSent": result["notifications_sent"],
        "NotificationsFailed": result["notifications_failed"],
    }

    cloudwatch_metrics_published = 0
    cloudwatch_metrics_failed = 0

    # Step 11: Publish custom metrics independently.
    try:
        cloudwatch_metrics_published = publish_watchdog_metrics(
            cloudwatch_metric_values,
            timestamp=now,
        )

    except Exception as exc:
        cloudwatch_metrics_failed = 1

        logger.exception(
            json.dumps({
                "event": "communication_watchdog_metrics_failed",
                "error": str(exc),
            })
        )

    result["cloudwatch_metrics_published"] = (
        cloudwatch_metrics_published
    )

    result["cloudwatch_metrics_failed"] = (
        cloudwatch_metrics_failed
    )

    # Step 12: Emit structured CloudWatch execution log.
    logger.info(
        json.dumps({
            "event": "communication_watchdog_completed",

            "devices_checked": result["devices_checked"],
            "healthy_devices": result["healthy_devices"],
            "stale_devices": result["stale_devices"],
            "unknown_devices": result["unknown_devices"],

            "incidents_detected": result["incidents_detected"],
            "incidents_created": result["incidents_created"],
            "incidents_updated": result["incidents_updated"],
            "incidents_reopened": result["incidents_reopened"],
            "incidents_closed": result["incidents_closed"],
            "incidents_unchanged": result["incidents_unchanged"],

            "notifications_attempted": result["notifications_attempted"],
            "notifications_sent": result["notifications_sent"],
            "notifications_failed": result["notifications_failed"],

            "cloudwatch_metrics_published": (
                result["cloudwatch_metrics_published"]
            ),

            "cloudwatch_metrics_failed": (
                result["cloudwatch_metrics_failed"]
            ),
        })
    )

    return result


def handler(event, context):
    """Lambda entry point for the communication watchdog."""

    table = get_table()

    return run_watchdog(table)
