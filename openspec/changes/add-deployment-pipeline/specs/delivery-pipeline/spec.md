# Spec Delta

## Purpose

Defines how a commit becomes a running release: the gated CI/CD stages, how images are tagged and promoted, how CI authenticates to AWS, and how deploys are delivered, reported and rolled back.

## ADDED Requirements

### Requirement: Four gated stages
On every push to `main` the pipeline SHALL run test, build & push, scan and deploy in that order, each starting only if the previous one succeeded.

#### Scenario: Tests fail
- **WHEN** any test or lint check fails
- **THEN** no image is built or pushed and nothing is deployed

#### Scenario: Full success
- **WHEN** all four stages pass
- **THEN** the commit's image is running on the instance

### Requirement: Develop branch runs tests only
For pushes to `develop` and for pull requests targeting `main`, the pipeline SHALL run only the test stage and SHALL NOT build, push, scan or deploy.

#### Scenario: Push to develop
- **WHEN** a commit is pushed to `develop`
- **THEN** only the test stage runs, and no image is pushed to the registry

#### Scenario: PR from develop to main
- **WHEN** a pull request from `develop` to `main` is opened or updated
- **THEN** only the test stage runs and its result is reported on the PR

### Requirement: Deployments only from main
Build, scan and deploy SHALL run only for commits on `main`. The `production` environment SHALL allow deployments from `main` only, so jobs on any other branch cannot obtain AWS credentials.

#### Scenario: Deploy attempted from another branch
- **WHEN** a workflow run on a branch other than `main` reaches a job using the `production` environment
- **THEN** GitHub blocks the job and no AWS credentials are issued

### Requirement: Test stage coverage
The test stage SHALL run linting, Django system checks, a check that no migrations are missing, the test suite against PostgreSQL, and validation of the deployment bundle (compose file, deploy script and nginx site configuration).

#### Scenario: Model change without migration
- **WHEN** a commit changes a model without adding a migration
- **THEN** the test stage fails

#### Scenario: Broken compose file
- **WHEN** `deploy/docker-compose.yml` is invalid
- **THEN** the test stage fails

#### Scenario: Broken nginx config
- **WHEN** `deploy/nginx/ims.conf` fails `nginx -t`
- **THEN** the test stage fails

### Requirement: Commit-addressed images
The build stage SHALL push the image to the private GHCR package tagged with the full commit SHA.

#### Scenario: Build completes
- **WHEN** the build stage succeeds for commit `<sha>`
- **THEN** `ghcr.io/<owner>/ims:<sha>` exists in the registry

### Requirement: Vulnerability gate and promotion
The scan stage SHALL scan the image built for `<sha>` and fail on any fixable HIGH or CRITICAL vulnerability. On pass it SHALL add the tags `scanned-<sha>` and `scanned` to that same image without rebuilding it.

#### Scenario: Critical vulnerability found
- **WHEN** the scan finds a fixable CRITICAL vulnerability
- **THEN** the stage fails, no scanned tag is added and the deploy stage does not run

#### Scenario: Clean scan
- **WHEN** the scan finds no fixable HIGH or CRITICAL vulnerabilities
- **THEN** `scanned-<sha>` points at the same digest as `<sha>`

### Requirement: Only scanned images deploy
The deploy stage SHALL refuse to deploy a SHA whose `scanned-<sha>` tag does not exist.

#### Scenario: Unscanned SHA requested
- **WHEN** a manual deploy is requested for a SHA without a `scanned-<sha>` tag
- **THEN** the deploy stage fails before contacting the instance

### Requirement: Keyless AWS authentication
The deploy stage SHALL obtain AWS credentials only through GitHub OIDC within the `production` environment. No AWS access keys SHALL be stored in GitHub.

#### Scenario: Repository secrets audit
- **WHEN** the repository's secrets and variables are listed
- **THEN** none contains an AWS access key

### Requirement: Immutable bundle delivery
The deploy stage SHALL package the `deploy/` directory of the deployed commit and upload it to `releases/<sha>/` in the artifacts bucket before triggering the deploy.

#### Scenario: Bundle uploaded
- **WHEN** commit `<sha>` is deployed
- **THEN** `s3://<bucket>/releases/<sha>/bundle.tar.gz` contains that commit's `deploy/` directory

### Requirement: Deploy through SSM with bounded wait
The deploy stage SHALL trigger the host deploy with SSM Run Command, wait for completion with a deadline of 15 minutes, print the command output, and fail unless the command status is Success.

#### Scenario: Host deploy fails
- **WHEN** the deploy script exits non-zero on the instance
- **THEN** the job fails and prints the command's output and the S3 location of the full log

#### Scenario: Instance unreachable
- **WHEN** the SSM command does not complete within 15 minutes
- **THEN** the job fails with a timeout error instead of waiting indefinitely

### Requirement: Serialised deploys
At most one deploy SHALL run at a time; a newer deploy SHALL wait for a running one instead of cancelling it.

#### Scenario: Two quick pushes
- **WHEN** a second push reaches the deploy stage while the first is deploying
- **THEN** the second deploy starts only after the first finishes

### Requirement: Manual rollback
The pipeline SHALL offer a manual trigger, run from `main`, that takes a commit SHA and runs only the deploy stage for that SHA.

#### Scenario: Roll back to an earlier release
- **WHEN** an operator triggers the manual deploy with an earlier scanned SHA
- **THEN** that release is deployed without rerunning test, build or scan
