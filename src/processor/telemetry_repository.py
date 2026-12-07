
"""DynamoDB repository for tracking the latest telemetry from each inverter."""

from datetime import datetime, timezone

from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError


def normalize_utc_timestamp(timestamp):
    """Convert a telemetry timestamp into a timezone-aware UTC datetime."""

    if not isinstance(timestamp, datetime):
        raise TypeError("timestamp must be a datetime object")

    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        # Existing generator timestamps are UTC without timezone information.
        return timestamp.replace(tzinfo=timezone.utc)

    return timestamp.astimezone(timezone.utc)


def build_last_seen_item(site_id, inverter_id, timestamp):
    """Build a DynamoDB item representing an inverter's latest telemetry."""

    if not site_id or not inverter_id:
        raise ValueError("site_id and inverter_id are required")

    timestamp_utc = normalize_utc_timestamp(timestamp)

    return {
        "pk": f"{site_id}#{inverter_id}",
        "sk": "DEVICE#LAST_SEEN",
        "record_type": "LAST_SEEN",
        "site_id": site_id,
        "inverter_id": inverter_id,
        "last_seen": timestamp_utc.isoformat(timespec="seconds"),
    }


def update_last_seen(table, site_id, inverter_id, timestamp):
    """
    Store the latest telemetry timestamp for an inverter.

    Older or duplicate timestamps cannot overwrite the existing value.
    """

    item = build_last_seen_item(site_id, inverter_id, timestamp)

    try:
        table.update_item(
            Key={
                "pk": item["pk"],
                "sk": item["sk"],
            },
            UpdateExpression=(
                "SET #record_type = :record_type, "
                "#site_id = :site_id, "
                "#inverter_id = :inverter_id, "
                "#last_seen = :last_seen"
            ),
            ConditionExpression=(
                "attribute_not_exists(#last_seen) "
                "OR #last_seen < :last_seen"
            ),
            ExpressionAttributeNames={
                "#record_type": "record_type",
                "#site_id": "site_id",
                "#inverter_id": "inverter_id",
                "#last_seen": "last_seen",
            },
            ExpressionAttributeValues={
                ":record_type": "LAST_SEEN",
                ":site_id": site_id,
                ":inverter_id": inverter_id,
                ":last_seen": item["last_seen"],
            },
        )

        return "UPDATED"

    except ClientError as exc:
        error_code = exc.response["Error"]["Code"]

        if error_code == "ConditionalCheckFailedException":
            return "UNCHANGED"

        raise


def load_last_seen(table):
    """
    Read all LAST_SEEN records from DynamoDB.

    Returns:
        Dictionary mapping (site_id, inverter_id) to UTC datetime.
    """

    last_seen = {}
    scan_kwargs = {
        "FilterExpression": Attr("record_type").eq("LAST_SEEN")
    }

    while True:
        response = table.scan(**scan_kwargs)

        for item in response.get("Items", []):
            site_id = item.get("site_id")
            inverter_id = item.get("inverter_id")
            timestamp_string = item.get("last_seen")

            if not site_id or not inverter_id or not timestamp_string:
                continue

            timestamp = datetime.fromisoformat(timestamp_string)

            last_seen[(site_id, inverter_id)] = normalize_utc_timestamp(
                timestamp
            )

        last_key = response.get("LastEvaluatedKey")

        if not last_key:
            break

        scan_kwargs["ExclusiveStartKey"] = last_key

    return last_seen
