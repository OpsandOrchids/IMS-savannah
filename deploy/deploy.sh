#!/usr/bin/env bash
#
# Host-side deploy of one release. Runs as root, started through SSM by the bootstrap
# commands in scripts/ssm-deploy.sh (or with sudo over SSH):
#
#   deploy.sh <release-tag> <image-repository>
#     release-tag       the full 40-character git SHA of the release; also the image
#                       tag and the release directory name
#     image-repository  e.g. ghcr.io/<owner>/ims
#
# Flow (docs/deployment.md):
#   1 remember the current release        6 migrate with the new image
#   2 render .env, secret files and the   7 start the new containers, reload nginx
#     Alertmanager config from SSM
#   3 install + validate the nginx site   8 health check through nginx on port 80
#   4 log in to GHCR                       9 healthy: point `current` at it and prune
#   5 pull the images                        unhealthy: restore the previous release
#
# Failure handling (the EXIT trap):
#   before step 3      nothing changed yet
#   steps 3-6          restore the previous nginx site file; containers untouched
#   steps 7-8          restore the previous nginx config and containers, then re-check
# Every failure exits non-zero, including a successful automatic rollback.

set -Eeuo pipefail
umask 077

readonly RELEASES_DIR=/opt/ims/releases
readonly CURRENT_LINK=/opt/ims/current
readonly SITE=/etc/nginx/sites-available/ims.conf
readonly SITE_LINK=/etc/nginx/sites-enabled/ims.conf
readonly PARAM_PATH=/ims/prod/
readonly KEEP_RELEASES=5
readonly HEALTH_URL=http://127.0.0.1/healthz # through host nginx, like a real client
readonly HEALTH_ATTEMPTS=12                  # 12 x 5 s = 60 s
readonly HEALTH_INTERVAL=5

# Parameters every release needs (names under /ims/prod/).
readonly REQUIRED_PARAMS=(django_secret_key db_password ghcr_username ghcr_token
  alert_email smtp_username)
# Parameters written as files under <release>/secrets/ for services that read secrets
# from files, each readable only by the UID its container runs as (secret_owner).
readonly SECRET_FILES=(grafana_admin_password smtp_password)

# Container UIDs: Prometheus and Alertmanager run as nobody, Grafana as grafana.
readonly UID_NOBODY=65534
readonly UID_GRAFANA=472
secret_owner() {
  case "$1" in
    grafana_admin_password) echo "$UID_GRAFANA" ;;
    smtp_password) echo "$UID_NOBODY" ;;
    *) return 1 ;;
  esac
}

# --------------------------------------------------------------------------------------
# Arguments
# --------------------------------------------------------------------------------------
if [ "$#" -ne 2 ]; then
  echo "usage: $0 <release-tag> <image-repository>" >&2
  exit 2
fi
readonly TAG=$1
readonly IMAGE_REPO=$2

if ! [[ $TAG =~ ^[0-9a-f]{40}$ ]]; then
  echo "invalid release tag: $TAG" >&2
  exit 2
fi
if ! [[ $IMAGE_REPO =~ ^[a-z0-9.-]+(/[a-z0-9._-]+)+$ ]]; then
  echo "invalid image repository: $IMAGE_REPO" >&2
  exit 2
fi
if [ "$(id -u)" -ne 0 ]; then
  echo "deploy.sh must run as root (SSM runs it as root; over SSH use sudo)" >&2
  exit 2
fi

readonly RELEASE_DIR=$RELEASES_DIR/$TAG
if [ ! -f "$RELEASE_DIR/docker-compose.yml" ]; then
  echo "release bundle not found in $RELEASE_DIR" >&2
  exit 2
fi

log() { printf '[deploy %s] %s %s\n' "$TAG" "$(date -u +%H:%M:%S)" "$*"; }

# The compose project name is pinned, so every release directory manages the same
# containers. Run from inside a release directory (its compose file and .env).
compose() { docker compose --project-name ims "$@"; }

wait_healthy() {
  local attempt
  for attempt in $(seq 1 "$HEALTH_ATTEMPTS"); do
    if curl -fsS -o /dev/null --max-time 5 "$HEALTH_URL"; then
      log "health check passed (attempt $attempt)"
      return 0
    fi
    sleep "$HEALTH_INTERVAL"
  done
  return 1
}

# --------------------------------------------------------------------------------------
# Failure handling
# --------------------------------------------------------------------------------------
PHASE=prepare # prepare -> site-staged -> switching -> complete
PREV=""

restore_site() {
  if [ -f "$SITE.bak" ]; then
    mv -f "$SITE.bak" "$SITE"
    log "restored the previous nginx site configuration"
  else
    rm -f "$SITE" "$SITE_LINK"
    log "removed the new nginx site configuration (there was none before)"
  fi
}

rollback() {
  # Back to the nginx config that was active before this deploy (the previous
  # release's ims.conf, or the cloud-init placeholder on a first deploy).
  restore_site

  if [ -z "$PREV" ] || [ ! -d "$PREV" ]; then
    systemctl reload nginx || true
    log "no previous release exists to roll back to; the failed release's containers are left running for inspection"
    return
  fi
  if [ "$PREV" = "$RELEASE_DIR" ]; then
    systemctl reload nginx || true
    log "the failed release was already the current one; nothing older to roll back to"
    return
  fi

  local prev_tag
  prev_tag=$(basename "$PREV")
  log "ROLLING BACK to $prev_tag"
  if ! (cd "$PREV" && compose pull --quiet && compose up -d --no-build --remove-orphans); then
    log "ERROR: could not start the previous release's containers"
  fi
  if nginx -t; then
    systemctl reload nginx
  else
    log "ERROR: the previous nginx configuration no longer validates"
  fi
  if wait_healthy; then
    log "rollback complete: $prev_tag is serving again and $CURRENT_LINK still points at it"
  else
    log "ERROR: $prev_tag is also unhealthy after the rollback; manual action needed"
  fi
}

on_exit() {
  local rc=$?
  set +e
  if [ "$rc" -ne 0 ]; then
    case "$PHASE" in
      site-staged) restore_site ;;
      switching) rollback ;;
    esac
    log "DEPLOY FAILED (exit $rc)"
  fi
  docker logout ghcr.io >/dev/null 2>&1
  exit "$rc"
}
trap on_exit EXIT

# --------------------------------------------------------------------------------------
# 1. Current release
# --------------------------------------------------------------------------------------
if [ -L "$CURRENT_LINK" ]; then
  PREV=$(readlink -f "$CURRENT_LINK")
  log "current release: $(basename "$PREV")"
else
  log "no current release (first deploy)"
fi

# --------------------------------------------------------------------------------------
# 2. Secrets: Parameter Store -> <release>/.env (0600). Values are never printed.
# --------------------------------------------------------------------------------------
log "reading parameters under $PARAM_PATH"
PARAMS_JSON=$(aws ssm get-parameters-by-path --path "$PARAM_PATH" --with-decryption --output json)

param() {
  jq -r --arg name "$PARAM_PATH$1" \
    'first(.Parameters[] | select(.Name == $name) | .Value) // empty' <<<"$PARAMS_JSON"
}

missing=()
for name in "${REQUIRED_PARAMS[@]}" "${SECRET_FILES[@]}"; do
  [ -n "$(param "$name")" ] || missing+=("$PARAM_PATH$name")
done
if [ "${#missing[@]}" -gt 0 ]; then
  log "ERROR: missing parameters: ${missing[*]} (nothing has been changed)"
  exit 1
fi

# Compose reads single-quoted .env values literally, so no character in a secret is
# interpreted. Values that would break that quoting are rejected.
env_line() {
  local key=$1 value=$2
  if [[ $value == *"'"* || $value == *$'\n'* ]]; then
    log "ERROR: the value for $key contains a single quote or a newline"
    exit 1
  fi
  printf "%s='%s'\n" "$key" "$value"
}

imds() {
  local token
  token=$(curl -fsS -X PUT http://169.254.169.254/latest/api/token \
    -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
  curl -fsS -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1"
}
PUBLIC_IP=$(imds public-ipv4)
AWS_REGION=$(imds placement/region)

log "rendering $RELEASE_DIR/.env"
ENV_FILE=$RELEASE_DIR/.env
install -m 0600 /dev/null "$ENV_FILE"
{
  env_line IMAGE_REGISTRY "$IMAGE_REPO"
  env_line IMAGE_TAG "$TAG"
  env_line DATA_DIR /data
  env_line DJANGO_SECRET_KEY "$(param django_secret_key)"
  env_line DJANGO_DEBUG false
  env_line DJANGO_ALLOWED_HOSTS "$PUBLIC_IP,localhost,127.0.0.1"
  env_line DJANGO_CSRF_TRUSTED_ORIGINS "http://$PUBLIC_IP"
  # Plain HTTP (no TLS, an accepted risk), so cookies cannot be Secure.
  env_line DJANGO_SECURE_COOKIES false
  env_line DJANGO_LOG_LEVEL INFO
  env_line DJANGO_TIME_ZONE UTC
  env_line POSTGRES_DB ims
  env_line POSTGRES_USER ims
  env_line POSTGRES_PASSWORD "$(param db_password)"
  env_line GUNICORN_WORKERS 2
  # Starts the monitoring services too (they are in a compose profile).
  env_line COMPOSE_PROFILES monitoring
} >"$ENV_FILE"

# Secret files: no trailing newline, mode 0400, owned by the reading container's UID.
# Containers see only the bind-mounted file, not the 0700 directory around it.
install -d -m 0700 "$RELEASE_DIR/secrets"
for name in "${SECRET_FILES[@]}"; do
  owner=$(secret_owner "$name")
  install -m 0400 -o "$owner" -g "$owner" /dev/null "$RELEASE_DIR/secrets/$name"
  printf '%s' "$(param "$name")" >"$RELEASE_DIR/secrets/$name"
done

# Alertmanager does not expand variables in its config, so render the template here.
# Only these three placeholders are replaced, and each value must match a strict
# pattern first, so nothing in a parameter can change the YAML's structure.
# shellcheck disable=SC2016 # the single-quoted ${...} are literal placeholder names
render_alertmanager() {
  local template=$RELEASE_DIR/alertmanager/alertmanager.yml.tmpl
  local out=$RELEASE_DIR/alertmanager/alertmanager.yml
  local alert_email smtp_username text
  alert_email=$(param alert_email)
  smtp_username=$(param smtp_username)
  if ! [[ $alert_email =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; then
    log "ERROR: /ims/prod/alert_email is not a plain email address"
    exit 1
  fi
  if ! [[ $smtp_username =~ ^[A-Z0-9]{16,128}$ ]]; then
    log "ERROR: /ims/prod/smtp_username is not an access key ID"
    exit 1
  fi
  if ! [[ $AWS_REGION =~ ^[a-z]{2}(-[a-z]+)+-[0-9]$ ]]; then
    log "ERROR: unexpected region from instance metadata: $AWS_REGION"
    exit 1
  fi
  text=$(<"$template")
  text=${text//'${ALERT_EMAIL}'/"$alert_email"}
  text=${text//'${SMTP_USERNAME}'/"$smtp_username"}
  text=${text//'${AWS_REGION}'/"$AWS_REGION"}
  if [[ $text == *'${'* ]]; then
    log "ERROR: $template has a placeholder deploy.sh does not know"
    exit 1
  fi
  install -m 0400 -o "$UID_NOBODY" -g "$UID_NOBODY" /dev/null "$out"
  printf '%s\n' "$text" >"$out"
}
log "rendering the Alertmanager configuration"
render_alertmanager

# Persistent monitoring data on the EBS volume (cloud-init creates the directories);
# the owner must match the container UID. Idempotent.
install -d -m 0750 -o "$UID_NOBODY" -g "$UID_NOBODY" /data/prometheus
install -d -m 0750 -o "$UID_GRAFANA" -g "$UID_GRAFANA" /data/grafana

# --------------------------------------------------------------------------------------
# 3. nginx: install the release's site config and validate it before anything else
# --------------------------------------------------------------------------------------
log "installing the nginx site configuration"
PHASE=site-staged
if [ -f "$SITE" ]; then
  cp -p "$SITE" "$SITE.bak"
else
  rm -f "$SITE.bak"
fi
install -m 0644 "$RELEASE_DIR/nginx/ims.conf" "$SITE"
ln -sfn "$SITE" "$SITE_LINK"
if ! nginx -t; then
  log "ERROR: nginx rejected the release's ims.conf; no container has been changed"
  exit 1
fi
# Not reloaded yet: nginx keeps serving the running release with the old config.

# --------------------------------------------------------------------------------------
# 4-5. Registry login and pull
# --------------------------------------------------------------------------------------
cd "$RELEASE_DIR"
log "logging in to ghcr.io"
param ghcr_token | docker login ghcr.io --username "$(param ghcr_username)" --password-stdin >/dev/null
log "pulling $IMAGE_REPO:$TAG"
compose pull --quiet

# --------------------------------------------------------------------------------------
# 6. Migrations with the new image (the running release keeps serving)
# --------------------------------------------------------------------------------------
log "applying migrations"
compose run --rm app python manage.py migrate --noinput

# --------------------------------------------------------------------------------------
# 7. Switch: new containers, then nginx reload (graceful)
# --------------------------------------------------------------------------------------
PHASE=switching
log "starting $TAG"
compose up -d --no-build --remove-orphans
nginx -t
systemctl reload nginx

# --------------------------------------------------------------------------------------
# 8. Health gate
# --------------------------------------------------------------------------------------
log "waiting for $HEALTH_URL (up to $((HEALTH_ATTEMPTS * HEALTH_INTERVAL)) s)"
if ! wait_healthy; then
  log "ERROR: $TAG did not pass its health check"
  compose ps || true
  compose logs --no-color --tail 40 app || true
  exit 1 # the EXIT trap rolls back
fi

# --------------------------------------------------------------------------------------
# 9. Success: publish `current`, prune
# --------------------------------------------------------------------------------------
PHASE=complete
ln -sfn "$RELEASE_DIR" "$CURRENT_LINK.new"
mv -Tf "$CURRENT_LINK.new" "$CURRENT_LINK"
rm -f "$SITE.bak"
touch "$RELEASE_DIR" # release age for pruning = time of its last successful deploy
log "release $TAG is live; $CURRENT_LINK -> $RELEASE_DIR"

prune() {
  local current dir tag n=0
  current=$(readlink -f "$CURRENT_LINK")
  while IFS= read -r dir; do
    n=$((n + 1))
    if [ "$n" -le "$KEEP_RELEASES" ] || [ "$dir" = "$current" ]; then
      continue
    fi
    log "pruning release $(basename "$dir")"
    rm -rf -- "$dir"
  done < <(find "$RELEASES_DIR" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' |
    sort -rn | cut -d' ' -f2-)

  # Keep the images of retained releases (rollback works without a registry);
  # remove the rest.
  while IFS= read -r tag; do
    if [ "$tag" != "<none>" ] && [ ! -d "$RELEASES_DIR/$tag" ]; then
      docker image rm "$IMAGE_REPO:$tag" >/dev/null || true
    fi
  done < <(docker image ls "$IMAGE_REPO" --format '{{.Tag}}')
  docker image prune -f >/dev/null
}
prune || log "warning: pruning failed (the deploy itself succeeded)"
