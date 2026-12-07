
# ============================================================
# Communication Watchdog - CloudWatch Alarms
# ============================================================

locals {
  watchdog_metric_namespace = "SolarMonitoring/CommunicationWatchdog"
  watchdog_error_namespace  = "SolarMonitoring/CommunicationWatchdog/Errors"
}

# ---------- Stale inverter devices ----------

resource "aws_cloudwatch_metric_alarm" "watchdog_stale_devices" {
  alarm_name        = "${var.project}-watchdog-stale-devices"
  alarm_description = "One or more known inverter devices have stopped reporting telemetry"

  namespace   = local.watchdog_metric_namespace
  metric_name = "StaleDevices"

  statistic           = "Maximum"
  unit                = "Count"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
}

# ---------- Failed SNS notifications ----------

resource "aws_cloudwatch_metric_alarm" "watchdog_notifications_failed" {
  alarm_name        = "${var.project}-watchdog-notifications-failed"
  alarm_description = "The communication watchdog failed to send one or more SNS notifications"

  namespace   = local.watchdog_metric_namespace
  metric_name = "NotificationsFailed"

  statistic           = "Sum"
  unit                = "Count"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
}

# ---------- Watchdog Lambda execution errors ----------

resource "aws_cloudwatch_metric_alarm" "watchdog_lambda_errors" {
  alarm_name        = "${var.project}-watchdog-lambda-errors"
  alarm_description = "The communication watchdog Lambda reported one or more execution errors"

  namespace   = "AWS/Lambda"
  metric_name = "Errors"

  dimensions = {
    FunctionName = aws_lambda_function.watchdog.function_name
  }

  statistic           = "Sum"
  unit                = "Count"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
}

# ---------- Detect custom metric publishing failures ----------

resource "aws_cloudwatch_log_metric_filter" "watchdog_metrics_failed" {
  name           = "${var.project}-watchdog-metrics-failed"
  log_group_name = aws_cloudwatch_log_group.watchdog.name
  pattern        = "\"communication_watchdog_metrics_failed\""

  metric_transformation {
    name      = "MetricsPublishingFailures"
    namespace = local.watchdog_error_namespace
    value     = "1"
    unit      = "Count"
  }
}

# ---------- Alarm on custom metric publishing failures ----------

resource "aws_cloudwatch_metric_alarm" "watchdog_metrics_failed" {
  alarm_name        = "${var.project}-watchdog-metrics-publishing-failed"
  alarm_description = "The watchdog failed to publish custom CloudWatch metrics"

  namespace   = local.watchdog_error_namespace
  metric_name = "MetricsPublishingFailures"

  statistic           = "Sum"
  unit                = "Count"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
}
