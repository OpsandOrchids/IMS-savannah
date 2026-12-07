# Spec Delta

## Purpose

Gives operators visibility into the host, containers, database, application and end-to-end availability through collected metrics and dashboards that are reachable only by authorised operators.

## ADDED Requirements

### Requirement: Metric coverage
Prometheus SHALL scrape host metrics, per-container metrics, PostgreSQL metrics, the app's `/metrics` endpoint and an end-to-end HTTP probe of `/healthz` through the host web server on port 80.

#### Scenario: All targets up
- **WHEN** the stack is healthy and Prometheus's targets page is opened
- **THEN** every configured target shows as up

#### Scenario: Host web server stopped
- **WHEN** host nginx is stopped while the app container keeps running
- **THEN** the end-to-end probe reports failure

### Requirement: Scrape interval and retention
Prometheus SHALL scrape every 30 seconds and retain at most 7 days of data.

#### Scenario: Old data
- **WHEN** samples are older than 7 days
- **THEN** they are no longer stored

### Requirement: Metrics survive redeploys
Prometheus and Grafana data SHALL persist on the data volume so that deploys and container recreation do not erase history or dashboards.

#### Scenario: After a deploy
- **WHEN** a new release is deployed
- **THEN** metrics recorded before the deploy are still queryable

### Requirement: Provisioned dashboards
Grafana SHALL be provisioned from files in the bundle with the Prometheus datasource and dashboards for host, containers, PostgreSQL and the app, with no manual setup.

#### Scenario: Fresh instance
- **WHEN** the stack starts on a new instance
- **THEN** Grafana opens with the datasource and all four dashboards present

### Requirement: Private monitoring UIs
Grafana and Prometheus SHALL be reachable only from the instance's loopback interface, and SHALL be accessible to operators through SSM port forwarding. Grafana SHALL require login with an admin password supplied from Parameter Store.

#### Scenario: Operator access
- **WHEN** an operator runs the SSM port-forwarding command from the Terraform output and opens `localhost:3000`
- **THEN** the Grafana login page loads and accepts the admin password

#### Scenario: Direct internet access
- **WHEN** a client on the internet connects to the instance on port 3000 or 9090
- **THEN** the connection fails

#### Scenario: Anonymous Grafana
- **WHEN** a forwarded session opens Grafana without logging in
- **THEN** no dashboard is shown until the user logs in
