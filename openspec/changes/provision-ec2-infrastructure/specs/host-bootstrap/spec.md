# Spec Delta

## Purpose

Defines what a freshly booted instance guarantees, with no manual login, before any deployment arrives: installed runtime, web server and tools, SSH access, memory safety, persistent data mount, log hygiene and the release directory layout.

## ADDED Requirements

### Requirement: Runtime installed at boot
On first boot the instance SHALL have Docker Engine, the Docker Compose plugin, AWS CLI v2, `jq` and a running SSM agent, without manual steps.

#### Scenario: First boot completes
- **WHEN** cloud-init finishes on a new instance
- **THEN** `docker compose version` and `aws --version` succeed and the instance shows as online in SSM Fleet Manager

### Requirement: Host web server installed at boot
On first boot the instance SHALL have nginx installed from the OS packages, enabled at boot and listening on port 80, with the distribution's default site removed and `server_tokens` off.

#### Scenario: After reboot
- **WHEN** the instance reboots
- **THEN** nginx is running and listening on port 80

#### Scenario: Default site removed
- **WHEN** a client requests `http://<host>/` before any deploy
- **THEN** the nginx default welcome page is not served

### Requirement: Placeholder site before first deploy
Until the first deployment installs the application's site configuration, nginx SHALL answer requests with HTTP 503 and a short "not yet deployed" message, using the same site file name the deployment later replaces.

#### Scenario: Fresh instance
- **WHEN** a client requests any path on a freshly booted instance
- **THEN** the response is 503 with a "not yet deployed" message

### Requirement: SSH access configured at boot
cloud-init SHALL authorise the admin's public key for the default `ubuntu` user and SHALL configure sshd to allow key authentication only, deny root login and allow only the `ubuntu` user, so the admin can log in over SSH as soon as boot completes.

#### Scenario: Admin connects after boot
- **WHEN** boot completes and the admin connects from the allowed CIDR with their key
- **THEN** the login succeeds as `ubuntu`

#### Scenario: Password attempt
- **WHEN** anyone attempts password authentication
- **THEN** sshd refuses it

#### Scenario: Root login attempt
- **WHEN** anyone attempts to log in as `root`
- **THEN** sshd refuses it

### Requirement: Swap safety net
The instance SHALL have a persistent 2 GB swap file with swappiness set to 10.

#### Scenario: After reboot
- **WHEN** the instance reboots
- **THEN** 2 GB of swap is active and `vm.swappiness` is 10

### Requirement: Safe data volume mount
The data volume SHALL be mounted at `/data` by filesystem UUID with `nofail`. It SHALL be formatted only when it has no filesystem, and boot SHALL wait for the volume to be attached.

#### Scenario: New empty volume
- **WHEN** the instance boots with a data volume that has no filesystem
- **THEN** the volume is formatted and mounted at `/data`

#### Scenario: Volume with existing data
- **WHEN** a replacement instance boots with a data volume that already holds data
- **THEN** the volume is mounted without formatting and the data is intact

#### Scenario: Late attachment
- **WHEN** the volume attaches after cloud-init starts
- **THEN** bootstrap waits for the device (up to 5 minutes) before mounting

### Requirement: Container log rotation
Docker SHALL rotate container logs so that each container keeps at most 3 files of 10 MB.

#### Scenario: Chatty container
- **WHEN** a container writes more than 30 MB of logs
- **THEN** older logs are discarded and disk usage for that container stays below about 30 MB

### Requirement: Release directory layout
The instance SHALL provide `/opt/ims/releases/` for deployment bundles and `/data/postgres`, `/data/prometheus` and `/data/grafana` for persistent service data.

#### Scenario: Ready for first deploy
- **WHEN** bootstrap completes
- **THEN** `/opt/ims/releases/` and the `/data` subdirectories exist
