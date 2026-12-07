
"""SQS-triggered Lambda for idempotent Jira incident ticket creation.

A conditional DynamoDB reservation prevents concurrent executions from
normally creating the same Jira ticket at the same time.
"""

import base64
import json
import logging
import os
import time
import urllib.request
import uuid

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

_dynamodb = None
_ssm = None

TICKET_RESERVATION_SECONDS = 60


def _table():
    global _dynamodb

    name = os.environ.get("INCIDENTS_TABLE")
    if not name:
        return None

    if _dynamodb is None:
        _dynamodb = boto3.resource("dynamodb")

    return _dynamodb.Table(name)


def _get_jira_config():
    """Fetch Jira connection details from SSM Parameter Store."""
    global _ssm

    if _ssm is None:
        _ssm = boto3.client("ssm")

    base_url = os.environ["JIRA_BASE_URL"].rstrip("/")
    project_key = os.environ.get("JIRA_PROJECT_KEY", "SOLAR")
    email_param = os.environ["JIRA_EMAIL_PARAM"]
    token_param = os.environ["JIRA_TOKEN_PARAM"]

    email = _ssm.get_parameter(
        Name=email_param,
        WithDecryption=True,
    )["Parameter"]["Value"]

    token = _ssm.get_parameter(
        Name=token_param,
        WithDecryption=True,
    )["Parameter"]["Value"]

    return base_url, project_key, email, token


def _jira_request(method, url, email, token, payload=None):
    auth = base64.b64encode(
        f"{email}:{token}".encode("utf-8")
    ).decode("ascii")

    headers = {
        "Authorization": f"Basic {auth}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    data = (
        json.dumps(payload).encode("utf-8")
        if payload is not None
        else None
    )

    req = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method,
    )

    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def create_jira_issue(incident):
    base_url, project_key, email, token = _get_jira_config()

    summary = (
        f"{incident['incident_type']} - "
        f"{incident['site_id']} - "
        f"{incident['inverter_id']}"
    )

    description = (
        f"Automated Solar Asset Monitoring Incident\n"
        f"Incident ID: {incident['incident_id']}\n"
        f"Site: {incident['site_id']} | "
        f"Inverter: {incident['inverter_id']}\n"
        f"Severity: {incident['severity']}\n"
        f"First Detected: {incident['first_detected']}\n"
        f"Last Detected: {incident['last_detected']}\n"
        f"Occurrences: {incident.get('occurrence_count', 1)}\n"
        f"Status: {incident['status']}"
    )

    payload = {
        "fields": {
            "project": {"key": project_key},
            "summary": summary,
            "description": description,
            "issuetype": {"name": "Task"},
        }
    }

    response = _jira_request(
        "POST",
        f"{base_url}/rest/api/2/issue",
        email,
        token,
        payload,
    )

    return response["key"]


def comment_jira_issue(ticket_key, incident):
    base_url, _, email, token = _get_jira_config()

    payload = {
        "body": (
            f"Incident lifecycle update: status is now "
            f"{incident['status']} "
            f"(occurrences: {incident.get('occurrence_count', 1)}, "
            f"last_detected: {incident.get('last_detected')})."
        )
    }

    _jira_request(
        "POST",
        f"{base_url}/rest/api/2/issue/{ticket_key}/comment",
        email,
        token,
        payload,
    )


def _handle_existing_ticket(ticket_id, incident):
    """Skip an existing ticket or add a comment when the incident closes."""
    if incident.get("status") == "CLOSED":
        comment_jira_issue(ticket_id, incident)
        action = "updated_closed"
    else:
        action = "duplicate_skipped"

    logger.info(
        json.dumps(
            {
                "event": "ticket_skipped_or_updated",
                "action": action,
                "incident_id": incident["incident_id"],
                "jira_ticket_id": ticket_id,
            }
        )
    )

    return {
        "action": action,
        "jira_ticket_id": ticket_id,
    }


def _reserve_ticket_creation(table, key, attempt_id):
    """Atomically reserve ticket creation on the existing incident record."""
    now = int(time.time())
    lock_until = now + TICKET_RESERVATION_SECONDS

    try:
        table.update_item(
            Key=key,
            UpdateExpression=(
                "SET #status = :creating, "
                "#lock = :lock_until, "
                "#attempt = :attempt_id"
            ),
            ConditionExpression=(
                "attribute_exists(#pk) "
                "AND attribute_not_exists(#ticket) "
                "AND ("
                "attribute_not_exists(#lock) "
                "OR #lock < :now "
                "OR #status = :failed"
                ")"
            ),
            ExpressionAttributeNames={
                "#pk": "pk",
                "#status": "jira_ticket_status",
                "#lock": "jira_ticket_lock_until",
                "#attempt": "jira_ticket_attempt_id",
                "#ticket": "jira_ticket_id",
            },
            ExpressionAttributeValues={
                ":creating": "CREATING",
                ":lock_until": lock_until,
                ":attempt_id": attempt_id,
                ":now": now,
                ":failed": "FAILED",
            },
        )

        return True

    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")

        if code != "ConditionalCheckFailedException":
            raise

        # Another execution may already own the reservation or have
        # completed ticket creation. Read the latest record.
        latest = table.get_item(
            Key=key,
            ConsistentRead=True,
        ).get("Item", {})

        existing_ticket_id = latest.get("jira_ticket_id")

        if existing_ticket_id:
            return existing_ticket_id

        current_lock = latest.get("jira_ticket_lock_until", 0)
        current_status = latest.get("jira_ticket_status")

        if (
            current_status == "CREATING"
            and current_lock > int(time.time())
        ):
            return False

        # Unexpected condition failure: let SQS retry this message.
        raise RuntimeError(
            "Could not reserve Jira ticket creation; retry required"
        ) from error


def _mark_reservation_failed(table, key, attempt_id):
    """Release this execution's reservation after a Jira creation failure."""
    try:
        table.update_item(
            Key=key,
            UpdateExpression=(
                "SET #status = :failed "
                "REMOVE #lock, #attempt"
            ),
            ConditionExpression="#attempt = :attempt_id",
            ExpressionAttributeNames={
                "#status": "jira_ticket_status",
                "#lock": "jira_ticket_lock_until",
                "#attempt": "jira_ticket_attempt_id",
            },
            ExpressionAttributeValues={
                ":failed": "FAILED",
                ":attempt_id": attempt_id,
            },
        )

    except Exception:
        # The reservation will become available after its expiry.
        logger.exception(
            "Could not release failed Jira ticket reservation"
        )


def _save_created_ticket(table, key, attempt_id, ticket_id):
    """Save the Jira key only if this execution still owns the reservation."""
    table.update_item(
        Key=key,
        UpdateExpression=(
            "SET #ticket = :ticket_id, "
            "#status = :created "
            "REMOVE #lock, #attempt"
        ),
        ConditionExpression="#attempt = :attempt_id",
        ExpressionAttributeNames={
            "#ticket": "jira_ticket_id",
            "#status": "jira_ticket_status",
            "#lock": "jira_ticket_lock_until",
            "#attempt": "jira_ticket_attempt_id",
        },
        ExpressionAttributeValues={
            ":ticket_id": ticket_id,
            ":created": "CREATED",
            ":attempt_id": attempt_id,
        },
    )


def process_ticket_message(msg, table=None):
    if table is None:
        table = _table()

    key = {
        "pk": f"{msg['site_id']}#{msg['inverter_id']}",
        "sk": (
            f"INCIDENT#{msg['incident_type']}"
            f"#{msg['first_detected']}"
        ),
    }

    # Without DynamoDB, retain the original direct-creation behaviour.
    if table is None:
        ticket_id = create_jira_issue(msg)
        return {
            "action": "created",
            "jira_ticket_id": ticket_id,
        }

    existing_item = table.get_item(
        Key=key,
        ConsistentRead=True,
    ).get("Item", {})

    existing_ticket_id = (
        existing_item.get("jira_ticket_id")
        or msg.get("jira_ticket_id")
    )

    if existing_ticket_id:
        return _handle_existing_ticket(existing_ticket_id, msg)

    attempt_id = uuid.uuid4().hex

    reservation = _reserve_ticket_creation(
        table,
        key,
        attempt_id,
    )

    if isinstance(reservation, str):
        return _handle_existing_ticket(reservation, msg)

    if reservation is False:
        logger.info(
            json.dumps(
                {
                    "event": "jira_ticket_creation_in_progress",
                    "incident_id": msg["incident_id"],
                }
            )
        )
        return {"action": "in_progress"}

    try:
        ticket_id = create_jira_issue(msg)

    except Exception:
        _mark_reservation_failed(
            table,
            key,
            attempt_id,
        )
        logger.exception(
            "Jira ticket creation failed for incident %s",
            msg["incident_id"],
        )
        raise

    # If this database update fails after Jira has created the issue,
    # the reservation remains until expiry. This is an unavoidable
    # cross-system failure window without Jira-side idempotency.
    _save_created_ticket(
        table,
        key,
        attempt_id,
        ticket_id,
    )

    logger.info(
        json.dumps(
            {
                "event": "jira_ticket_created",
                "incident_id": msg["incident_id"],
                "jira_ticket_id": ticket_id,
            }
        )
    )

    return {
        "action": "created",
        "jira_ticket_id": ticket_id,
    }


def handler(event, context):
    results = []

    for record in event.get("Records", []):
        body = json.loads(record["body"])
        results.append(process_ticket_message(body))

    return {"processed": results}
