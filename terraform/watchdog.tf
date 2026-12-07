# ============================================================
# Communication Watchdog - Dedicated Lambda Infrastructure
# ============================================================

locals {
  watchdog_name = "${var.project}-communication-watchdog"
}

# ---------- Optional watchdog schedule ----------

variable "enable_communication_watchdog" {
  type        = bool
  description = "Enable the scheduled communication watchdog"
  default     = false
}

# ---------- CloudWatch Log Group ----------

resource "aws_cloudwatch_log_group" "watchdog" {
  name              = "/aws/lambda/${local.watchdog_name}"
  retention_in_days = 7
}

# ---------- Dedicated IAM Role ----------

resource "aws_iam_role" "watchdog" {
  name               = "${local.watchdog_name}-role"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

# ---------- Watchdog IAM Permissions ----------

data "aws_iam_policy_document" "watchdog" {
  # Read telemetry and existing communication incidents.
  statement {
    sid = "ReadTelemetryAndIncidents"

    actions = [
      "dynamodb:Scan",
      "dynamodb:GetItem",
    ]

    resources = [
      aws_dynamodb_table.incidents.arn
    ]
  }

  # Create, update, reopen, and close communication incidents.
  statement {
    sid = "ManageCommunicationIncidents"

    actions = [
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
    ]

    resources = [
      aws_dynamodb_table.incidents.arn
    ]
  }

  # Publish communication alerts.
  statement {
    sid = "PublishCommunicationAlerts"

    actions = [
      "sns:Publish"
    ]

    resources = [
      aws_sns_topic.alerts.arn
    ]
  }

  # Publish custom CloudWatch metrics.
  statement {
    sid = "PublishCloudWatchMetrics"

    actions = [
      "cloudwatch:PutMetricData"
    ]

    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"

      values = [
        "SolarMonitoring/CommunicationWatchdog"
      ]
    }
  }

  # Write watchdog execution logs.
  statement {
    sid = "WriteWatchdogLogs"

    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]

    resources = [
      "${aws_cloudwatch_log_group.watchdog.arn}:*"
    ]
  }
}

resource "aws_iam_role_policy" "watchdog" {
  name   = "${local.watchdog_name}-policy"
  role   = aws_iam_role.watchdog.id
  policy = data.aws_iam_policy_document.watchdog.json
}

# ---------- Package Watchdog Lambda ----------

data "archive_file" "watchdog" {
  type        = "zip"
  source_dir  = "${path.module}/../src/processor"
  output_path = "${path.module}/watchdog.zip"
  excludes    = ["__pycache__"]
}

# ---------- Watchdog Lambda ----------

resource "aws_lambda_function" "watchdog" {
  function_name    = local.watchdog_name
  role             = aws_iam_role.watchdog.arn
  handler          = "watchdog_handler.handler"
  runtime          = "python3.12"
  timeout          = 60
  memory_size      = 256
  filename         = data.archive_file.watchdog.output_path
  source_code_hash = data.archive_file.watchdog.output_base64sha256

  environment {
    variables = {
      INCIDENTS_TABLE            = aws_dynamodb_table.incidents.name
      SNS_TOPIC_ARN              = aws_sns_topic.alerts.arn
      CLOUDWATCH_METRICS_ENABLED = "true"
      CLOUDWATCH_NAMESPACE       = "SolarMonitoring/CommunicationWatchdog"
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.watchdog,
    aws_iam_role_policy.watchdog,
  ]
}

# ---------- EventBridge Schedule ----------

resource "aws_cloudwatch_event_rule" "watchdog_schedule" {
  name                = "${var.project}-communication-watchdog-schedule"
  description         = "Periodically check solar inverter communication health"
  schedule_expression = "rate(5 minutes)"

  state = var.enable_communication_watchdog ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "watchdog" {
  rule      = aws_cloudwatch_event_rule.watchdog_schedule.name
  target_id = "CommunicationWatchdogLambda"
  arn       = aws_lambda_function.watchdog.arn
}

# ---------- Allow EventBridge to Invoke Watchdog ----------

resource "aws_lambda_permission" "allow_watchdog_eventbridge" {
  statement_id  = "AllowWatchdogEventBridgeInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.watchdog.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.watchdog_schedule.arn
}

# ---------- Outputs ----------

output "watchdog_lambda_name" {
  value = aws_lambda_function.watchdog.function_name
}

output "watchdog_schedule_state" {
  value = aws_cloudwatch_event_rule.watchdog_schedule.state
}
