
"""DynamoDB repository for communication-loss incidents."""

import uuid
from datetime import datetime, timezone

from botocore.exceptions import ClientError


def _utc_timestamp(timestamp=None):
    """Return a timezone-aware UTC timestamp string."""

    if timestamp is None:
        timestamp = datetime.now(timezone.utc)

    if not isinstance(timestamp, datetime):
        raise TypeError("timestamp must be a datetime object")

    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    else:
        timestamp = timestamp.astimezone(timezone.utc)

    return timestamp.isoformat(timespec="seconds")


def build_communication_incident_item(incident, detected_at=None):
    """Build a DynamoDB item for a communication incident."""

    site_id = incident.get("site_id")
    incident_type = incident.get("incident_type")
    inverter_id = incident.get("inverter_id")

    if not site_id or not incident_type:
        raise ValueError("site_id and incident_type are required")

    if incident_type == "SITE_COMMUNICATION_LOSS":
        sk = "ACTIVE#SITE_COMMUNICATION_LOSS"

    elif incident_type == "INVERTER_COMMUNICATION_LOSS":
        if not inverter_id:
            raise ValueError(
                "inverter_id is required for inverter communication loss"
            )

        sk = f"ACTIVE#INVERTER_COMMUNICATION_LOSS#{inverter_id}"

    else:
        raise ValueError("Unsupported communication incident type")

    timestamp = _utc_timestamp(detected_at)

    return {
        "pk": f"COMM#SITE#{site_id}",
        "sk": sk,
        "record_type": "COMMUNICATION_INCIDENT",
        "incident_id": str(uuid.uuid4()),
        "incident_type": incident_type,
        "site_id": site_id,
        "inverter_id": inverter_id,
        "affected_inverters": incident.get("affected_inverters", []),
        "severity": incident.get("severity", "MEDIUM"),
        "status": "OPEN",
        "first_detected": timestamp,
        "last_detected": timestamp,
        "last_checked": timestamp,
        "check_count": 1,
    }


def persist_communication_incident(table, incident, detected_at=None):
    """
    Create, update, or reopen one communication incident.

    Only one active record is maintained for each site-level or
    inverter-level communication incident key.
    """

    new_item = build_communication_incident_item(
        incident,
        detected_at,
    )

    key = {
        "pk": new_item["pk"],
        "sk": new_item["sk"],
    }

    for _ in range(3):
        existing_response = table.get_item(
            Key=key,
            ConsistentRead=True,
        )

        existing = existing_response.get("Item")

        # No existing record: create a new incident.
        if existing is None:
            try:
                table.put_item(
                    Item=new_item,
                    ConditionExpression=(
                        "attribute_not_exists(pk)"
                    ),
                )
                return {
                    **new_item,
                    "action": "CREATED",
                }

            except ClientError as exc:
                if (
                    exc.response["Error"]["Code"]
                    == "ConditionalCheckFailedException"
                ):
                    continue
                raise

        # Existing incident is open: update the same incident.
        if existing.get("status") == "OPEN":
            try:
                response = table.update_item(
                    Key=key,
                    UpdateExpression=(
                        "SET #last_detected = :timestamp, "
                        "#last_checked = :timestamp, "
                        "#affected = :affected, "
                        "#severity = :severity "
                        "ADD #check_count :one"
                    ),
                    ConditionExpression="#status = :open",
                    ExpressionAttributeNames={
                        "#last_detected": "last_detected",
                        "#last_checked": "last_checked",
                        "#affected": "affected_inverters",
                        "#severity": "severity",
                        "#check_count": "check_count",
                        "#status": "status",
                    },
                    ExpressionAttributeValues={
                        ":timestamp": new_item["last_detected"],
                        ":affected": new_item["affected_inverters"],
                        ":severity": new_item["severity"],
                        ":one": 1,
                        ":open": "OPEN",
                    },
                    ReturnValues="ALL_NEW",
                )

                return {
                    **response["Attributes"],
                    "action": "UPDATED",
                }

            except ClientError as exc:
                if (
                    exc.response["Error"]["Code"]
                    == "ConditionalCheckFailedException"
                ):
                    continue
                raise

        # A previously closed incident has happened again.
        if existing.get("status") == "CLOSED":
            try:
                response = table.update_item(
                    Key=key,
                    UpdateExpression=(
                        "SET #incident_id = :incident_id, "
                        "#incident_type = :incident_type, "
                        "#inverter_id = :inverter_id, "
                        "#affected = :affected, "
                        "#severity = :severity, "
                        "#status = :open, "
                        "#first_detected = :timestamp, "
                        "#last_detected = :timestamp, "
                        "#last_checked = :timestamp, "
                        "#check_count = :one, "
                        "#record_type = :record_type"
                    ),
                    ConditionExpression="#status = :closed",
                    ExpressionAttributeNames={
                        "#incident_id": "incident_id",
                        "#incident_type": "incident_type",
                        "#inverter_id": "inverter_id",
                        "#affected": "affected_inverters",
                        "#severity": "severity",
                        "#status": "status",
                        "#first_detected": "first_detected",
                        "#last_detected": "last_detected",
                        "#last_checked": "last_checked",
                        "#check_count": "check_count",
                        "#record_type": "record_type",
                    },
                    ExpressionAttributeValues={
                        ":incident_id": new_item["incident_id"],
                        ":incident_type": new_item["incident_type"],
                        ":inverter_id": new_item["inverter_id"],
                        ":affected": new_item["affected_inverters"],
                        ":severity": new_item["severity"],
                        ":open": "OPEN",
                        ":closed": "CLOSED",
                        ":timestamp": new_item["first_detected"],
                        ":one": 1,
                        ":record_type": "COMMUNICATION_INCIDENT",
                    },
                    ReturnValues="ALL_NEW",
                )

                return {
                    **response["Attributes"],
                    "action": "REOPENED",
                }

            except ClientError as exc:
                if (
                    exc.response["Error"]["Code"]
                    == "ConditionalCheckFailedException"
                ):
                    continue
                raise

        raise ValueError(
            f"Unexpected communication incident status: "
            f"{existing.get('status')}"
        )

    raise RuntimeError(
        "Could not persist communication incident after retries"
    )


def persist_communication_incidents(table, incidents, detected_at=None):
    """Persist a list of detected communication incidents."""

    results = []

    for incident in incidents:
        result = persist_communication_incident(
            table,
            incident,
            detected_at,
        )
        results.append(result)

    return results

from boto3.dynamodb.conditions import Attr


def list_open_communication_incidents(table):
    """Return all open communication incidents, handling pagination."""

    incidents = []

    scan_kwargs = {
        "FilterExpression": (
            Attr("record_type").eq("COMMUNICATION_INCIDENT")
            & Attr("status").eq("OPEN")
        )
    }

    while True:
        response = table.scan(**scan_kwargs)
        incidents.extend(response.get("Items", []))

        last_key = response.get("LastEvaluatedKey")

        if not last_key:
            break

        scan_kwargs["ExclusiveStartKey"] = last_key

    return incidents


def close_communication_incident(table, incident, closed_at=None):
    """Close an open communication incident after confirmed recovery."""

    timestamp = _utc_timestamp(closed_at)

    try:
        response = table.update_item(
            Key={
                "pk": incident["pk"],
                "sk": incident["sk"],
            },
            UpdateExpression=(
                "SET #status = :closed, "
                "#closed_at = :timestamp, "
                "#last_checked = :timestamp"
            ),
            ConditionExpression="#status = :open",
            ExpressionAttributeNames={
                "#status": "status",
                "#closed_at": "closed_at",
                "#last_checked": "last_checked",
            },
            ExpressionAttributeValues={
                ":closed": "CLOSED",
                ":open": "OPEN",
                ":timestamp": timestamp,
            },
            ReturnValues="ALL_NEW",
        )

        return {
            **response["Attributes"],
            "action": "CLOSED",
        }

    except ClientError as exc:
        if (
            exc.response["Error"]["Code"]
            == "ConditionalCheckFailedException"
        ):
            # Another process may already have closed this incident.
            return {
                "incident_id": incident.get("incident_id"),
                "action": "UNCHANGED",
            }

        raise
