# Spec Delta

## Purpose

Makes sure an operator is told by email, promptly and without noise, when the system is unhealthy, and keeps alert rules versioned, validated and testable.

## ADDED Requirements

### Requirement: Alert conditions
The system SHALL alert on: health probe failing for 2 minutes, any scrape target down for 5 minutes, PostgreSQL down for 1 minute, 5xx responses above 5% for 5 minutes, CPU above 85% for 10 minutes, available memory below 10% for 5 minutes, swap above 50% for 10 minutes, root or data disk above 80% for 10 minutes, and a container restarting more than twice in 15 minutes.

#### Scenario: App stops answering
- **WHEN** `/healthz` through host nginx fails continuously for 2 minutes
- **THEN** a critical alert fires

#### Scenario: Data disk filling
- **WHEN** `/data` usage exceeds 80% for 10 minutes
- **THEN** a warning alert fires naming the mount point

### Requirement: Severity labels
Every alert rule SHALL carry a `severity` of `critical` or `warning` and a human-readable summary and description.

#### Scenario: Rule review
- **WHEN** the rule files are validated in CI
- **THEN** every rule has a severity label and summary annotation

### Requirement: Email delivery through SES
Alertmanager SHALL deliver alerts by email through Amazon SES SMTP on port 587 with authentication, from and to the verified alert address, and SHALL send a resolved notification when an alert clears.

#### Scenario: Alert fires
- **WHEN** a critical alert fires
- **THEN** an email with the alert name, severity, summary and affected target arrives at the alert address

#### Scenario: Alert resolves
- **WHEN** the condition clears
- **THEN** a resolved email is sent

### Requirement: Noise control
Alertmanager SHALL group alerts by alert name, repeat unresolved critical alerts at most every 4 hours and warnings at most every 12 hours, and suppress warnings for a target while a critical alert for the same target is firing.

#### Scenario: Health and 5xx both firing
- **WHEN** a critical health alert and a warning 5xx alert fire for the app
- **THEN** only the critical alert is emailed

### Requirement: Validated alert configuration
Prometheus configuration, alert rules and Alertmanager configuration SHALL be validated in the pipeline's test stage, and invalid configuration SHALL fail the pipeline.

#### Scenario: Broken rule expression
- **WHEN** a commit introduces an invalid PromQL expression in a rule
- **THEN** the test stage fails and nothing is deployed

### Requirement: SMTP credentials kept secret
SMTP credentials SHALL come from Parameter Store at deploy time, be stored on the host only in root-readable files, and never be committed or included in the bundle.

#### Scenario: Bundle inspection
- **WHEN** the deployment bundle in S3 is inspected
- **THEN** it contains no SMTP username or password

### Requirement: End-to-end alert test
Operators SHALL be able to trigger a test alert on demand that is delivered by email.

#### Scenario: Test alert
- **WHEN** an operator runs the documented test-alert command
- **THEN** an email for that test alert arrives within 5 minutes
