# Cloud-Native Solar Asset Monitoring & O&M Incident Automation Platform

![AWS](https://img.shields.io/badge/AWS-S3%20%7C%20Lambda%20%7C%20DynamoDB%20%7C%20SQS%20%7C%20SNS-FF9900?logo=amazonaws&logoColor=white)
![Terraform](https://img.shields.io/badge/IaC-Terraform-7B42BC?logo=terraform&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Tests](https://img.shields.io/badge/tests-134%20passing-brightgreen)
![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![Region](https://img.shields.io/badge/region-ap--south--1-informational)

An event-driven, serverless platform that automates solar asset telemetry processing, incident detection, communication-health monitoring, and Jira ticket creation using AWS, Python, and Terraform.

The project demonstrates cloud monitoring and operational automation patterns using synthetic solar telemetry. It combines automated data ingestion, rule-based detection, incident lifecycle management, device communication watchdogs, notifications, and ticket automation.

> **Data notice:** The project uses synthetic telemetry. It does not contain employer, client, or real operational data. The telemetry generator simulates readings; it does not connect to actual inverter or OEM APIs.

---

## Table of contents

1. [Project overview](#project-overview)
2. [Architecture](#architecture)
3. [Telemetry processing workflow](#telemetry-processing-workflow)
4. [Communication watchdog](#communication-watchdog)
5. [Incident detection rules](#incident-detection-rules)
6. [Jira ticket automation](#jira-ticket-automation)
7. [Reliability and observability](#reliability-and-observability)
8. [Technology stack](#technology-stack)
9. [Infrastructure as Code](#infrastructure-as-code)
10. [Security design](#security-design)
11. [Testing and validation](#testing-and-validation)
12. [Repository structure](#repository-structure)
13. [Run locally](#run-locally)
14. [Terraform workflow](#terraform-workflow)
15. [Cost awareness and cleanup](#cost-awareness-and-cleanup)
16. [Design decisions](#design-decisions)
17. [Known limitations](#known-limitations)
18. [Future improvements](#future-improvements)
19. [Skills demonstrated](#skills-demonstrated)
20. [Author](#author)

---

## Project overview

Solar asset operations involve monitoring multiple sites, inverters, and telemetry streams. Missing readings, abnormal output, overheating, and communication failures can require investigation and maintenance action.

This project demonstrates how to automate parts of that workflow using AWS serverless services.

### Key capabilities

- **Automated telemetry generation:** A scheduled Lambda can generate synthetic inverter readings and upload CSV files to Amazon S3.
- **Event-driven ingestion:** S3 object creation triggers a processing Lambda.
- **Rule-based incident detection:** Python evaluates telemetry against configurable demonstration thresholds.
- **Incident persistence:** DynamoDB stores incident records and supports lifecycle tracking.
- **Communication watchdog:** A scheduled process checks whether expected devices are reporting telemetry.
- **Recovery handling:** Communication incidents can be closed when devices report fresh telemetry again.
- **Notifications:** Amazon SNS sends incident and recovery notifications, with retry handling.
- **Jira integration:** SQS-driven ticket processing creates or comments on Jira issues.
- **Observability:** CloudWatch Logs, custom metrics, and alarms provide operational visibility.
- **Infrastructure as Code:** Terraform defines the AWS infrastructure.
- **CI checks:** GitHub Actions validates code and infrastructure changes.

---

## Architecture

### Main telemetry and ticket automation flow

```mermaid
flowchart TD
    EB["EventBridge schedule"] --> GEN["Telemetry Generator Lambda"]
    GEN --> S3["Amazon S3 - telemetry/"]
    UP["Manual CSV upload"] --> S3

    S3 -->|"ObjectCreated"| PROC["Telemetry Processor Lambda"]
    PROC --> RULES["Validation and detection rules"]

    RULES --> OUT["S3 - processed/"]
    RULES --> DDB["DynamoDB - incident records"]
    RULES --> SNS["Amazon SNS"]
    RULES --> QUEUE["Amazon SQS - ticket queue"]

    SNS --> EMAIL["Email notifications"]
    QUEUE --> TICKET["Ticket Processor Lambda"]
    TICKET --> SSM["SSM Parameter Store"]
    TICKET --> JIRA["Jira Cloud REST API"]

    PROC --> CW["CloudWatch Logs and alarms"]
    TICKET --> CW
```

### Communication watchdog flow

```mermaid
flowchart TD
    SCHEDULE["EventBridge watchdog schedule"]
    SCHEDULE --> WATCH["Communication Watchdog Lambda"]

    WATCH --> LAST["DynamoDB last-seen telemetry"]
    WATCH --> CHECK["Device health evaluation"]

    CHECK --> INCIDENT["Communication incident repository"]
    CHECK --> RECOVERY["Recovery evaluation"]

    INCIDENT --> SNS["SNS notifications"]
    RECOVERY --> SNS

    WATCH --> METRICS["CloudWatch custom metrics"]
    METRICS --> ALARMS["CloudWatch alarms"]
```

The generator and watchdog schedules are configurable and disabled by default in the Terraform configuration.

---

## Telemetry processing workflow

1. **Generate or upload telemetry.** A scheduled generator can create synthetic CSV readings. A CSV can also be uploaded manually to the S3 `telemetry/` prefix.
2. **Trigger processing.** S3 sends an ObjectCreated event for matching telemetry files.
3. **Read and validate.** The processor reads the object, parses the CSV, and validates its records.
4. **Evaluate rules.** The processing logic checks readings for configured abnormal conditions.
5. **Normalize incidents.** Related detections are grouped using the configured incident window.
6. **Persist results.** Incident records are stored in DynamoDB, and processed output is written to S3.
7. **Notify operations.** SNS publishes incident notifications.
8. **Queue ticket work.** Eligible incidents are sent to SQS for Jira ticket processing.
9. **Record device activity.** The processor updates the last-seen record for each recognized site and inverter.

The telemetry generator produces simulated readings. It is not an integration with a real solar monitoring platform or equipment API.

---

## Communication watchdog

The communication watchdog is a separate scheduled monitoring process.

It checks the last-seen telemetry timestamp for the expected devices across four synthetic sites, with three inverters per site.

### Device health states

| State | Meaning |
|---|---|
| HEALTHY | A recent telemetry timestamp is available |
| STALE | The latest known timestamp is older than the configured threshold |
| UNKNOWN | No usable last-seen timestamp is available |

The default stale threshold is 10 minutes.

### Communication incident handling

- If all expected inverters at a site are confirmed stale, the watchdog creates a site-level communication-loss incident.
- If only individual inverters are stale, it creates inverter-level communication incidents.
- Unknown devices are not automatically treated as confirmed offline devices.
- When fresh telemetry is received, the watchdog evaluates whether the communication incident can be closed.
- Incident records track their status and timestamps.

Communication notifications are sent for newly created, reopened, and recovered incidents. Repeated updates do not intentionally generate duplicate notifications.

---

## Incident detection rules

The platform uses demonstration rules rather than machine learning.

| Incident | Detection condition | Severity |
|---|---|---|
| `ZERO_POWER` | GHI >= 200 W/m² and AC power <= 1 kW | HIGH |
| `HIGH_TEMPERATURE` | Inverter temperature >= 80 °C | HIGH |
| `MISSING_TELEMETRY` | Gap greater than 5 minutes between consecutive readings for a device | MEDIUM |
| `INVERTER_COMMUNICATION_LOSS` | Individual inverter exceeds the 10-minute stale threshold | MEDIUM |
| `SITE_COMMUNICATION_LOSS` | All expected inverters at a site are confirmed stale | HIGH |

These thresholds are illustrative. Production use would require equipment-specific limits, appropriate time windows, and operational review.

### Incident lifecycle

The telemetry incident normalizer supports a lifecycle such as:

`NEW → OPEN → RESOLVED`

Communication incidents separately track OPEN and CLOSED states.

The repository uses deterministic keys and conditional DynamoDB operations to reduce duplicate records and handle repeated processing.

---

## Jira ticket automation

The ticket workflow separates incident detection from external ticket creation.

1. The telemetry processor sends ticket work to an SQS queue.
2. The ticket processor receives a message.
3. It retrieves the required Jira configuration and credentials from AWS Systems Manager Parameter Store.
4. It checks the DynamoDB incident record.
5. It reserves ticket creation using a conditional update.
6. It creates a Jira issue through the Jira Cloud REST API.
7. It saves the Jira issue identifier against the incident record.
8. Repeated messages can detect an existing ticket and avoid normal duplicate creation.
9. Closed incidents can use the existing Jira issue for a comment rather than creating another issue.

### Ticket creation protection

The ticket processor uses a temporary reservation/lease to reduce the chance that concurrent SQS deliveries create duplicate Jira issues.

This is a duplicate-protection mechanism, not a guarantee of exactly-once processing across Jira and DynamoDB. A failure between Jira issue creation and saving the Jira identifier can still require reconciliation.

### Credential handling

Jira credentials are stored as SecureString parameters in AWS Systems Manager Parameter Store. They are not intended to be committed to source control.

---

## Reliability and observability

The project includes several operational safeguards.

| Area | Implementation |
|---|---|
| Failed processor invocations | Lambda asynchronous failure destination to SQS |
| Failed ticket processing | Ticket queue dead-letter queue |
| SQS processing | Single-message batch configuration for ticket processing |
| Ticket visibility | Queue visibility timeout configured longer than the ticket Lambda timeout |
| Incident persistence | DynamoDB conditional operations and stable record keys |
| Notification failures | Per-notification error isolation and retry handling |
| SNS retry policy | Up to three attempts with increasing delay for retryable errors |
| Watchdog logging | Structured JSON logs |
| Device health | HEALTHY, STALE, and UNKNOWN counts |
| Custom metrics | CloudWatch metrics for device health, incidents, notifications, and publishing failures |
| Alarms | Processor errors and watchdog operational metrics |

SNS notifications are retried for selected transient errors. The current implementation does not include a durable notification outbox, so a notification that exhausts retries is reported but is not guaranteed to be delivered later.

### CloudWatch watchdog metrics

The watchdog publishes metrics under the configurable namespace:

`SolarMonitoring/CommunicationWatchdog`

Metrics include:

- `DevicesChecked`
- `HealthyDevices`
- `StaleDevices`
- `UnknownDevices`
- `IncidentsDetected`
- `IncidentsCreated`
- `IncidentsUpdated`
- `IncidentsReopened`
- `IncidentsClosed`
- `NotificationsSent`
- `NotificationsFailed`

Metric publishing is configurable in the application. The watchdog Terraform configuration enables it for the Lambda environment.

---

## Technology stack

| Area | Technologies |
|---|---|
| Cloud platform | AWS |
| Storage | Amazon S3 |
| Compute | AWS Lambda |
| Event scheduling | Amazon EventBridge |
| Messaging | Amazon SQS |
| Notifications | Amazon SNS |
| Database | Amazon DynamoDB |
| Secrets and configuration | AWS Systems Manager Parameter Store |
| Monitoring | Amazon CloudWatch Logs, Metrics, and Alarms |
| Infrastructure as Code | Terraform |
| Programming | Python |
| Testing | pytest, boto3, moto |
| CI | GitHub Actions |
| Authentication for CI | AWS IAM and GitHub OIDC |
| Version control | Git and GitHub |
| External ticketing | Jira Cloud REST API |

AWS region configured in Terraform: `ap-south-1` (Mumbai).

---

## Infrastructure as Code

Terraform defines the infrastructure for the telemetry processor, generator, watchdog, ticket processor, messaging, storage, permissions, and monitoring.

The configuration includes resources such as:

- S3 bucket, public-access controls, encryption, HTTPS-only bucket policy, and lifecycle rules.
- SNS topic and email subscription.
- Lambda functions and CloudWatch log groups.
- IAM roles and narrowly scoped policies.
- DynamoDB incident table.
- SQS ticket queue and dead-letter queues.
- Lambda failure destination configuration.
- EventBridge schedules and targets.
- Systems Manager SecureString parameters.
- CloudWatch metric alarms and log metric filters.

### Configuration safety

- Scheduled telemetry generation is disabled by default.
- The communication watchdog schedule is disabled by default.
- S3 data is configured for server-side encryption.
- Public access is blocked.
- Insecure transport is denied by the bucket policy.
- Log retention is configured to limit long-term storage.
- Jira parameter values use Terraform write-only configuration where supported.

### Current infrastructure status

The original core telemetry pipeline was deployed and tested previously. AWS resources were subsequently destroyed to avoid ongoing charges.

The expanded watchdog and Jira reliability implementation has been tested locally. Its latest Terraform plan showed:

`Plan: 47 to add, 0 to change, 0 to destroy.`

This was a Terraform plan only. The expanded configuration has **not** been applied to AWS.

---

## Security design

| Control | Implementation |
|---|---|
| S3 public access | All public-access block settings enabled |
| Data encryption | S3 server-side encryption |
| Transport security | HTTPS-only bucket policy |
| IAM | Dedicated roles and scoped resource permissions |
| AWS CI authentication | GitHub Actions OIDC rather than long-lived AWS access keys |
| Jira credentials | SSM Parameter Store SecureString |
| Sensitive Terraform values | Write-only parameter configuration where supported |
| Logging | CloudWatch log groups with configured retention |
| Git hygiene | Keep `.tfvars`, state files, credentials, and local environment files out of Git |

Never commit AWS credentials, Jira API tokens, Terraform state, or personal account information.

---

## Testing and validation

The latest recorded full local test run completed with:

**134 tests passed.**

The test suite covers areas including:

- Telemetry parsing and processing.
- Detection rule boundaries.
- Incident persistence and idempotency.
- Device last-seen updates.
- Communication health evaluation.
- Communication incident creation, updates, and recovery.
- Watchdog notification behavior.
- SNS retry and error handling.
- CloudWatch metric validation and publishing.
- Jira ticket creation and duplicate-delivery protection.

The expanded implementation's latest recorded test result is a local test result. It does not mean the expanded infrastructure has been deployed to AWS.

### Run the full test suite

From the repository root on Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pytest .\tests -v
```

### Terraform formatting and validation

```powershell
terraform -chdir=terraform fmt -check
terraform -chdir=terraform validate
```

### Terraform plan

```powershell
terraform -chdir=terraform plan
```

A plan previews infrastructure changes. It does not create AWS resources.

---

## Repository structure

```text
solar-asset-monitoring/
│
├── .github/
│   └── workflows/
│       └── ci.yml
│
├── src/
│   ├── processor/
│   │   ├── handler.py
│   │   ├── cloudwatch_metrics.py
│   │   ├── communication_incident_repository.py
│   │   ├── communication_recovery.py
│   │   ├── communication_watchdog.py
│   │   ├── telemetry_repository.py
│   │   └── watchdog_handler.py
│   │
│   └── ticket_processor/
│       └── handler.py
│
├── tests/
│   ├── test_cloudwatch_metrics.py
│   ├── test_communication_incident_repository.py
│   ├── test_communication_recovery.py
│   ├── test_communication_recovery_integration.py
│   ├── test_communication_watchdog.py
│   ├── test_telemetry_repository.py
│   ├── test_ticket_processor.py
│   ├── test_watchdog_handler.py
│   └── test_watchdog_notifications.py
│
├── terraform/
│   ├── main.tf
│   ├── automation.tf
│   ├── reliability.tf
│   ├── watchdog.tf
│   ├── watchdog_alarms.tf
│   ├── variables.tf
│   ├── outputs.tf
│   └── versions.tf
│
├── reports/
│   └── screenshots/
│
├── linux-practice/
│
├── requirements-dev.txt
├── pytest.ini
└── README.md
```

The repository may contain additional supporting files and test modules. This overview highlights the main application and infrastructure components.

---

## Run locally

### Prerequisites

- Windows PowerShell, macOS, or Linux.
- Python 3.12 or compatible Python environment.
- Git.
- Terraform for infrastructure validation and planning.
- AWS credentials only when interacting with AWS.
- A Jira Cloud project and appropriately scoped credentials for live Jira integration tests.

Docker is not required for the local Python test workflow.

### 1. Clone the repository

```powershell
git clone https://github.com/rushikeshgokhe/solar-asset-monitoring.git
cd solar-asset-monitoring
```

### 2. Create a virtual environment

```powershell
python -m venv .venv
```

### 3. Activate it

```powershell
.\.venv\Scripts\Activate.ps1
```

### 4. Install development dependencies

```powershell
python -m pip install -r requirements-dev.txt
```

### 5. Run tests

```powershell
python -m pytest .\tests -v
```

The test suite uses mocks and local test data for its automated checks. AWS deployment is not required to run the local unit tests.

---

## Terraform workflow

Terraform configuration is located in the `terraform/` directory.

Before planning, make sure the backend and required variables are configured for your own AWS account.

### Format and validate

```powershell
terraform -chdir=terraform fmt
terraform -chdir=terraform validate
```

### Preview changes

```powershell
terraform -chdir=terraform plan
```

Review the plan carefully before any deployment.

**Do not run `terraform apply` unless you intentionally want to create the AWS resources and have reviewed the expected charges and configuration.**

The EventBridge schedules are disabled by default in the current configuration.

---

## Cost awareness and cleanup

The project uses serverless and managed AWS services, but AWS services are not automatically free. Actual charges depend on account eligibility, region, service usage, retention, and current AWS pricing.

Cost-conscious design choices include:

- Lambda instead of continuously running compute.
- DynamoDB on-demand billing.
- No NAT gateway or always-on EC2 instance.
- Configurable EventBridge schedules.
- CloudWatch log retention.
- S3 lifecycle expiration for configured object prefixes.
- Destroying demonstration infrastructure when it is no longer required.

Before deploying, review the AWS pricing for every resource in the Terraform plan.

When you intentionally deploy a test environment, clean it up using the appropriate Terraform destroy workflow and verify that no billable resources remain. Review remote state storage separately; do not delete a state bucket while it is still needed.

---

## Design decisions

| Decision | Reason |
|---|---|
| Serverless processing | Avoids maintaining continuously running servers |
| S3 event-driven ingestion | Starts processing when telemetry arrives |
| Separate generator and processor | Keeps synthetic data generation independent from ingestion |
| Pure Python processing logic | Easier to test without AWS |
| DynamoDB incident records | Supports incident persistence and lifecycle operations |
| Separate last-seen records | Supports device communication-health evaluation |
| Dedicated watchdog Lambda | Separates communication monitoring from file processing |
| SQS ticket queue | Decouples incident detection from Jira API calls |
| Ticket reservation | Reduces concurrent duplicate ticket creation |
| SSM SecureString | Keeps Jira credentials out of application source code |
| SNS retry handling | Handles selected transient notification failures |
| CloudWatch custom metrics | Makes device health and watchdog behavior measurable |
| Terraform | Makes infrastructure repeatable and reviewable |
| GitHub OIDC | Avoids storing long-lived AWS access keys in CI |

---

## Known limitations

- Telemetry is synthetic; there is no live OEM, inverter, or data logger API integration.
- Incident thresholds are demonstration rules, not production-approved engineering limits.
- Missing telemetry detection in the CSV processor is based on gaps between records in the input data.
- The communication watchdog uses stored last-seen timestamps and a configured stale threshold.
- Notification retries do not provide a durable outbox or guaranteed eventual delivery.
- Jira and DynamoDB cannot participate in one atomic transaction; a failure between Jira creation and saving the issue ID may require reconciliation.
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

AWS cloud services, serverless architecture, Python automation, Terraform, Infrastructure as Code, AWS IAM, S3 event notifications, Lambda, EventBridge, DynamoDB, SQS, SNS, Systems Manager Parameter Store, CloudWatch Logs and Metrics, incident lifecycle management, monitoring and alerting, Jira REST API integration, pytest, moto, Git, GitHub Actions, OIDC, reliability engineering, and cost-aware cloud design.

---

## Author

**Rushikesh Gokhe**

Cloud Engineering | AWS | Python Automation | Infrastructure as Code

- GitHub: https://github.com/rushikeshgokhe
- LinkedIn: https://linkedin.com/in/rushikeshgokhe
