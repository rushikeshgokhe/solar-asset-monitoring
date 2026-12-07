# Cloud-Native Solar Asset Monitoring & O&M Incident Automation Platform

![AWS](https://img.shields.io/badge/AWS-Cloud%20Services-orange)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![Terraform](https://img.shields.io/badge/Terraform-IaC-purple)
![Tests](https://img.shields.io/badge/Tests-134%20Passing-brightgreen)
![CI](https://img.shields.io/badge/CI-GitHub%20Actions-blue)
![Region](https://img.shields.io/badge/AWS%20Region-ap--south--1-orange)

An AWS serverless platform that automates solar asset telemetry processing, detects operational anomalies, monitors inverter communication health, manages incident lifecycles, and creates Jira tickets for operational follow-up.

> **Portfolio project:** Telemetry is generated using synthetic data. This project demonstrates a cloud-based monitoring and incident automation workflow; it is not connected to live solar plant equipment or production OEM APIs.

---

## Table of contents

1. [Project overview](#project-overview)
2. [Problem statement](#problem-statement)
3. [Architecture](#architecture)
4. [Key features](#key-features)
5. [Telemetry processing and detection rules](#telemetry-processing-and-detection-rules)
6. [Communication watchdog](#communication-watchdog)
7. [Incident lifecycle and recovery](#incident-lifecycle-and-recovery)
8. [Jira ticket automation](#jira-ticket-automation)
9. [AWS services used](#aws-services-used)
10. [Repository structure](#repository-structure)
11. [Local setup and testing](#local-setup-and-testing)
12. [Terraform infrastructure](#terraform-infrastructure)
13. [Security and reliability](#security-and-reliability)
14. [Screenshots and evidence](#screenshots-and-evidence)
15. [Project limitations](#project-limitations)
16. [Future improvements](#future-improvements)
17. [Skills demonstrated](#skills-demonstrated)
18. [Author](#author)

---

## Project overview

Solar asset monitoring requires continuous visibility into equipment telemetry, inverter performance, and communication availability.

This project demonstrates how AWS serverless services can be combined to automate the monitoring workflow.

The platform:

- Generates synthetic solar telemetry.
- Stores telemetry files in Amazon S3.
- Processes uploaded CSV files through AWS Lambda.
- Detects rule-based operational anomalies.
- Tracks the latest communication timestamp for expected inverters.
- Identifies stale or missing device communication.
- Stores events and incidents in Amazon DynamoDB.
- Sends operational notifications through Amazon SNS.
- Uses Amazon SQS to process Jira ticket requests asynchronously.
- Creates Jira issues through the Jira Cloud REST API.
- Publishes operational metrics to Amazon CloudWatch.
- Provisions infrastructure using Terraform.

The infrastructure is designed for deployment in the AWS Mumbai region (`ap-south-1`).

## Problem statement

Solar operations teams need to identify equipment problems and communication failures before they become prolonged operational issues.

Manual monitoring can involve:

- Repeatedly checking equipment monitoring platforms.
- Identifying abnormal generation or temperature readings.
- Tracking missing telemetry.
- Following up on communication failures.
- Maintaining incident records.
- Creating and updating operational tickets.

This project demonstrates an automated workflow that connects telemetry processing, incident management, notifications, and ticket creation.

## Architecture

### High-level workflow

```mermaid
flowchart TD
    A[EventBridge Schedule] --> B[Telemetry Generator Lambda]
    B --> C[S3 Telemetry Bucket]
    C --> D[S3 Object Created Event]
    D --> E[Telemetry Processor Lambda]
    E --> F[Validation and Detection Rules]
    F --> G[DynamoDB Events and Incidents]
    E --> H[S3 Processed Output]
    E --> I[SNS Notifications]
    E --> J[SQS Ticket Queue]
    J --> K[Ticket Processor Lambda]
    K --> L[SSM Parameter Store]
    K --> M[Jira Cloud REST API]

    N[EventBridge Watchdog Schedule] --> O[Communication Watchdog Lambda]
    O --> P[DynamoDB Last-Seen Records]
    O --> Q[DynamoDB Communication Incidents]
    O --> R[SNS Notifications]
    O --> S[CloudWatch Metrics and Alarms]
```

### Workflow explanation

1. EventBridge can periodically invoke the telemetry generator.
2. The generator creates synthetic telemetry records and uploads a CSV file to S3.
3. An S3 object-created event invokes the telemetry processor.
4. The processor validates the data and evaluates configured detection rules.
5. Detected events and incidents are stored in DynamoDB.
6. Processed telemetry is written to the processed S3 prefix.
7. Notifications can be published through SNS.
8. Ticket requests are placed in SQS.
9. The ticket processor retrieves Jira credentials from SSM Parameter Store and communicates with Jira Cloud.
10. A separate scheduled watchdog checks inverter communication health using stored last-seen timestamps.
11. CloudWatch receives watchdog metrics and monitors configured operational alarms.

## Key features

### Automated telemetry ingestion

- Synthetic solar telemetry generation.
- CSV file ingestion through Amazon S3.
- Event-driven processing using AWS Lambda.
- Input validation and processing.
- Processed output storage in S3.

### Rule-based anomaly detection

- Zero-power detection.
- High-temperature detection.
- Missing telemetry detection.
- Configurable detection thresholds.
- Incident creation and persistence.

### Communication monitoring

- Tracks the latest telemetry timestamp for expected inverters.
- Identifies stale communication.
- Detects site-wide communication loss.
- Separates healthy, stale, and unknown device states.
- Tracks communication incidents.

### Incident management

- DynamoDB-based incident persistence.
- Incident lifecycle management.
- Incident recovery handling.
- Conditional writes to reduce duplicate incident records.
- Communication incident reopening.

### Automated notifications

- SNS-based communication alerts.
- Notification retries for selected transient failures.
- Separate reporting of notification failures.
- Recovery notifications when communication is restored.

### Jira ticket integration

- Asynchronous ticket processing using SQS.
- Jira Cloud REST API integration.
- Secure credential retrieval from SSM Parameter Store.
- Conditional DynamoDB reservation before ticket creation.
- Protection against normal concurrent duplicate ticket creation.
- Ticket creation and incident reference persistence.

### CloudWatch observability

- Custom communication watchdog metrics.
- Lambda error monitoring.
- Stale-device monitoring.
- Notification failure monitoring.
- Metrics publishing failure monitoring.
- CloudWatch alarms with SNS notification targets.

---

## Telemetry processing and detection rules

The telemetry processor evaluates synthetic inverter readings using configured rules.

| Detection rule | Condition | Severity |
|---|---|---|
| ZERO_POWER | GHI Ã¢â€°Â¥ 200 W/mÃ‚Â² and AC power Ã¢â€°Â¤ 1.0 kW | HIGH |
| HIGH_TEMPERATURE | Inverter temperature Ã¢â€°Â¥ 80Ã‚Â°C | HIGH |
| MISSING_TELEMETRY | Telemetry gap greater than 5 minutes | MEDIUM |

### Example monitored data

The demonstration dataset contains four sites and three inverters per site.

| Site | Inverter | Example condition |
|---|---|---|
| SITE-101 | INV-01 | Normal telemetry |
| SITE-102 | INV-01 | High temperature |
| SITE-103 | INV-01 | Missing telemetry interval |
| SITE-104 | INV-03 | Zero power under sufficient irradiance |

The rules are deterministic and threshold-based. They do not use machine learning or AI-based anomaly detection.

---

## Communication watchdog

A dedicated AWS Lambda function checks the communication status of expected inverters.

### How it works

1. The telemetry processor updates the latest-seen timestamp when it processes inverter telemetry.
2. The watchdog reads the stored timestamps.
3. Each expected inverter is evaluated against a configurable stale threshold.
4. Devices are classified as HEALTHY, STALE, or UNKNOWN.
5. Communication incidents are created or updated in DynamoDB.
6. SNS notifications are sent for newly detected communication incidents.
7. Recovery checks identify when communication becomes healthy again.

### Default monitoring configuration

| Setting | Value |
|---|---|
| Expected sites | SITE-101 to SITE-104 |
| Expected inverters | 3 per site |
| Total expected inverters | 12 |
| Default stale threshold | 10 minutes |
| Watchdog schedule | Every 5 minutes |
| Site-wide communication loss | HIGH |
| Individual inverter communication loss | MEDIUM |

A device without a known timestamp is classified as UNKNOWN rather than automatically being treated as offline.

A site-wide communication incident is generated when all expected inverters at that site are confirmed stale.

### Watchdog metrics

The watchdog publishes custom metrics under:

`SolarMonitoring/CommunicationWatchdog`

Metrics include:

- DevicesChecked
- HealthyDevices
- StaleDevices
- UnknownDevices
- IncidentsDetected
- IncidentsCreated
- IncidentsUpdated
- IncidentsReopened
- IncidentsClosed
- NotificationsSent
- NotificationsFailed

CloudWatch metric publishing is configurable. The Terraform watchdog configuration enables it for the deployed Lambda.

---

## Incident lifecycle and recovery

The platform maintains incident records and tracks changes in incident state.

### Telemetry incident lifecycle

```text
NEW Ã¢â€ â€™ OPEN Ã¢â€ â€™ RESOLVED
```

### Communication incident lifecycle

```text
OPEN Ã¢â€ â€™ CLOSED
```

Communication incidents can also be reopened if a previously recovered device becomes stale again.

### Recovery logic

- An inverter communication incident is recovered when that inverter has a fresh timestamp.
- A site-wide communication incident is recovered when all expected inverters at the site have fresh timestamps.
- Missing timestamps do not confirm recovery.
- DynamoDB conditional operations help protect incident records from conflicting updates.

---

## Jira ticket automation

The platform uses an asynchronous ticket-processing workflow.

### Ticket creation workflow

1. An incident is added to the SQS ticket queue.
2. The ticket processor receives the message.
3. It checks DynamoDB for an existing Jira issue ID.
4. It reserves ticket creation using a conditional DynamoDB update.
5. It retrieves Jira credentials from AWS Systems Manager Parameter Store.
6. It sends a request to the Jira Cloud REST API.
7. The created Jira issue ID is saved in DynamoDB.
8. Duplicate deliveries can be skipped when an issue ID already exists.

### Duplicate protection

A reservation mechanism helps prevent concurrent Lambda invocations from creating duplicate Jira issues for the same incident.

The reservation uses a time-limited lock and attempt identifier.

If a ticket creation attempt fails, the reservation is marked as failed so a later attempt can retry.

> This reduces normal concurrent duplicate creation but does not provide an exactly-once guarantee across Jira and DynamoDB. An uncertain API outcome or failure between Jira creation and DynamoDB persistence may still require reconciliation.

### Verified Jira evidence

The Jira ticket creation integration was tested, and the following issues were created:

| Jira issue | Evidence |
|---|---|
| KAN-5 | [View Jira ticket screenshot](reports/screenshots/06-jira-ticket-kan5.png) |
| KAN-6 | [View Jira ticket screenshot](reports/screenshots/07-jira-ticket-kan6.png) |
---

## AWS services used

| AWS service | Purpose |
|---|---|
| Amazon S3 | Telemetry input and processed output storage |
| AWS Lambda | Telemetry processing, generation, ticket processing, and watchdog |
| Amazon EventBridge | Scheduled generator and watchdog execution |
| Amazon DynamoDB | Events, incidents, and last-seen records |
| Amazon SQS | Asynchronous ticket processing and dead-letter queues |
| Amazon SNS | Operational notifications |
| AWS Systems Manager Parameter Store | Secure Jira credential storage |
| Amazon CloudWatch | Logs, metrics, and alarms |
| AWS IAM | Role-based access and least-privilege permissions |

### Infrastructure as Code

Terraform provisions the AWS infrastructure, including:

- Lambda functions and execution roles.
- S3 bucket and notification configuration.
- DynamoDB incident table.
- SQS queues and dead-letter queues.
- SNS topic and subscriptions.
- EventBridge schedules.
- CloudWatch log groups and alarms.
- IAM policies and permissions.
- SSM SecureString parameters.

---

## Repository structure

```text
solar-asset-monitoring/
Ã¢â€â€š
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ .github/
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ workflows/
Ã¢â€â€š       Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ ci.yml
Ã¢â€â€š
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ reports/
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ screenshots/
Ã¢â€â€š       Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ 01-github-actions.png
Ã¢â€â€š       Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ 02-aws-lambda-functions.png
Ã¢â€â€š       Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ 03-dynamodb-incidents.png
Ã¢â€â€š       Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ 04-sqs-queues.png
Ã¢â€â€š       Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ 05-cloudwatch-logs.png
Ã¢â€â€š       Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ 06-jira-ticket-kan5.png
Ã¢â€â€š       Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ 07-jira-ticket-kan6.png
Ã¢â€â€š
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ src/
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ processor/
Ã¢â€â€š   Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ handler.py
Ã¢â€â€š   Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ communication_watchdog.py
Ã¢â€â€š   Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ communication_incident_repository.py
Ã¢â€â€š   Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ communication_recovery.py
Ã¢â€â€š   Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ telemetry_repository.py
Ã¢â€â€š   Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ watchdog_handler.py
Ã¢â€â€š   Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ cloudwatch_metrics.py
Ã¢â€â€š   Ã¢â€â€š
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ ticket_processor/
Ã¢â€â€š       Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ handler.py
Ã¢â€â€š
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ terraform/
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ main.tf
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ automation.tf
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ reliability.tf
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ watchdog.tf
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ watchdog_alarms.tf
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ variables.tf
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ outputs.tf
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ versions.tf
Ã¢â€â€š
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ tests/
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_ticket_processor.py
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_cloudwatch_metrics.py
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_communication_watchdog.py
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_communication_incident_repository.py
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_communication_recovery.py
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_communication_recovery_integration.py
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_telemetry_repository.py
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ test_watchdog_handler.py
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ test_watchdog_notifications.py
Ã¢â€â€š
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ .gitignore
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ README.md
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ pytest.ini
Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ requirements-dev.txt
```

---

## Local setup and testing

### Prerequisites

- Python 3.12 for the configured AWS Lambda runtime.
- Git.
- Terraform 1.10 or later.
- AWS CLI for AWS operations.
- An AWS account for infrastructure deployment.
- Jira Cloud account and project for Jira integration testing.

Docker is not required for running the local unit tests.

### Clone the repository

```bash
git clone https://github.com/rushikeshgokhe/solar-asset-monitoring.git
cd solar-asset-monitoring
```

### Create a virtual environment

Windows PowerShell:

```powershell
python -m venv .venv
```

Activate it:

```powershell
..venvScriptsActivate.ps1
```

### Install development dependencies

```powershell
python -m pip install -r requirements-dev.txt
```

### Run the tests

```powershell
python -m pytest .tests -q
```

### Verified test result

The complete local test suite passed:

```text
134 passed
```

The tests cover telemetry processing, communication detection, incident persistence, recovery, notification handling, CloudWatch metrics, and Jira ticket processing.

---

## Terraform infrastructure

Terraform configuration is located in the `terraform/` directory.

### Format the configuration

```powershell
terraform -chdir=terraform fmt -check
```

### Validate the configuration

```powershell
terraform -chdir=terraform validate
```

### Review an infrastructure plan

```powershell
terraform -chdir=terraform plan
```

Review the plan carefully before any deployment.

### Deployment configuration

The scheduled telemetry generator and communication watchdog are disabled by default.

The relevant Terraform variables are:

- `enable_scheduled_generator`
- `enable_communication_watchdog`

Both default to `false`.

The expanded Terraform configuration has been formatted, validated, and planned locally. It has not been redeployed to AWS after the previous infrastructure teardown.

**Important:** Running Terraform deployment commands can create billable AWS resources. Review resource costs and configuration before applying any plan.

---

## Security and reliability

The project includes several security and reliability practices.

### Security

- IAM execution roles for Lambda functions.
- Scoped permissions for AWS service access.
- S3 public access blocked.
- S3 server-side encryption using AES-256.
- HTTPS-only S3 bucket policy.
- Jira credentials stored as SSM SecureString parameters.
- No static AWS access keys in the GitHub Actions workflow.
- GitHub Actions OIDC-based AWS authentication design.
- Terraform-generated files, state, local environments, and secret files excluded through `.gitignore`.

### Reliability

- DynamoDB conditional writes for incident persistence.
- Last-seen timestamp updates that avoid overwriting newer telemetry with older data.
- SQS ticket processing.
- Dead-letter queues for failed asynchronous processing.
- Ticket creation reservation and retry handling.
- SNS retries for selected transient failures.
- CloudWatch metrics and alarms.
- Separate handling of notification and metric publishing failures.

### CI/CD

GitHub Actions provides automated test execution for pull requests targeting the `main` branch.

The workflow includes:

- Python test execution.
- AWS OIDC permission configuration for the workflow's AWS authentication design.
- Repository content read permission.

---

## Screenshots and evidence

The repository includes selected screenshots documenting previous project testing and integration evidence.

| Screenshot | Description |
|---|---|
| `01-github-actions.png` | GitHub Actions workflow evidence |
| `02-aws-lambda-functions.png` | Lambda function evidence |
| `03-dynamodb-incidents.png` | DynamoDB incident records |
| `04-sqs-queues.png` | SQS queue evidence |
| `05-cloudwatch-logs.png` | CloudWatch log evidence |
| `06-jira-ticket-kan5.png` | Jira issue KAN-5 |
| `07-jira-ticket-kan6.png` | Jira issue KAN-6 |

Some screenshots document an earlier AWS deployment. They should not be interpreted as evidence that the expanded watchdog infrastructure is currently running.

---

## Project limitations

- Telemetry is synthetic and is not collected from live solar equipment.
- Real OEM, inverter, and data logger API integrations are not implemented.
- Anomaly detection uses deterministic rules rather than AI or machine learning.
- Notification retries do not provide a durable outbox or guaranteed eventual delivery.
- Jira and DynamoDB cannot participate in one atomic transaction; a failure between Jira creation and saving the issue ID may require reconciliation.
- Communication recovery is based on the latest stored timestamp and does not require multiple consecutive healthy readings.
- The expanded Terraform configuration has been planned and validated locally but has not been redeployed to AWS.
- The platform is a portfolio demonstration, not a production-ready solar O&M service.

---

## Future improvements

- Integrate real equipment telemetry APIs using securely managed credentials.
- Add durable notification delivery using an outbox or retry queue.
- Improve Jira reconciliation for uncertain API outcomes.
- Add configurable site- and inverter-specific thresholds.
- Introduce richer operational dashboards.
- Add more integration tests using isolated AWS test environments.
- Add deployment evidence for the expanded watchdog and ticket automation architecture.
- Evaluate additional observability and incident-management integrations.

---

## Skills demonstrated

- **Cloud:** AWS S3, Lambda, IAM, EventBridge, DynamoDB, SQS, SNS, SSM, CloudWatch.
- **Programming:** Python, CSV processing, automation, error handling.
- **Infrastructure as Code:** Terraform.
- **DevOps:** Git, GitHub Actions, CI/CD, OIDC concepts.
- **Monitoring:** Telemetry validation, anomaly detection, communication monitoring, metrics, and alarms.
- **Incident Management:** Incident lifecycle, recovery, notification handling, and Jira REST API integration.
- **Testing:** pytest, boto3, moto, unit testing, and integration testing.
- **Reliability:** Conditional writes, retry handling, dead-letter queues, and duplicate protection.

---

## Author

**Rushikesh Gokhe**

Cloud Engineering | AWS | Python Automation | Infrastructure as Code

- GitHub: https://github.com/rushikeshgokhe
- LinkedIn: https://linkedin.com/in/rushikeshgokhe
