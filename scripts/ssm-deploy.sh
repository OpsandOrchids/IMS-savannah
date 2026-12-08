#!/usr/bin/env bash
#
# Delivers a release bundle to the EC2 host and runs deploy/deploy.sh there through
# SSM Run Command, then waits for the result. Called by the pipeline's deploy job; kept
# as a script (rather than inline YAML) so shellcheck lints it in the test stage.
#
#   ssm-deploy.sh <release-tag> <image-repository> <bundle.tar.gz>
#
# Environment: AWS_REGION, ARTIFACT_BUCKET, EC2_INSTANCE_ID, plus the deploy role's
# OIDC credentials. Needs the AWS CLI v2 and jq (both on the GitHub-hosted runner).

set -euo pipefail

readonly DEADLINE_SECONDS=900  # 15 minutes for the whole remote deploy
readonly POLL_SECONDS=5
readonly EXECUTION_TIMEOUT=840 # the host-side command is killed after 14 minutes
readonly DELIVERY_TIMEOUT=300  # the command is dropped if the agent is offline for 5 minutes

if [ "$#" -ne 3 ]; then
  echo "usage: $0 <release-tag> <image-repository> <bundle.tar.gz>" >&2
  exit 2
fi
readonly TAG=$1 IMAGE_REPO=$2 BUNDLE=$3
: "${AWS_REGION:?AWS_REGION is required}"
: "${ARTIFACT_BUCKET:?ARTIFACT_BUCKET is required}"
: "${EC2_INSTANCE_ID:?EC2_INSTANCE_ID is required}"

# The same checks deploy.sh makes; failing here avoids a pointless round trip.
if ! [[ $TAG =~ ^[0-9a-f]{40}$ ]]; then
  echo "invalid release tag: $TAG" >&2
  exit 2
fi
if ! [[ $IMAGE_REPO =~ ^[a-z0-9.-]+(/[a-z0-9._-]+)+$ ]]; then
  echo "invalid image repository (must be lowercase): $IMAGE_REPO" >&2
  exit 2
fi
if [ ! -f "$BUNDLE" ]; then
  echo "bundle not found: $BUNDLE" >&2
  exit 2
fi

aws_text() { aws "$@" --output text; }

readonly BUNDLE_KEY=releases/$TAG/bundle.tar.gz
readonly LOG_PREFIX=ssm-logs/$TAG

echo "==> uploading bundle to s3://$ARTIFACT_BUCKET/$BUNDLE_KEY"
aws s3 cp "$BUNDLE" "s3://$ARTIFACT_BUCKET/$BUNDLE_KEY" --only-show-errors

# AWS-RunShellScript parameters, built with jq so no value is spliced into JSON by hand.
# Values are shell-quoted with @sh; $D, $TAG, ... are expanded on the host.
# The host runs the commands with /bin/sh, so the bootstrap stays POSIX and hands
# over to bash for deploy.sh.
PARAMS_FILE=$(mktemp)
trap 'rm -f "$PARAMS_FILE"' EXIT
# shellcheck disable=SC2016 # the $ references are meant for the remote shell
jq -n \
  --arg region "$AWS_REGION" \
  --arg bucket "$ARTIFACT_BUCKET" \
  --arg tag "$TAG" \
  --arg image "$IMAGE_REPO" \
  --arg timeout "$EXECUTION_TIMEOUT" \
  '{
    executionTimeout: [$timeout],
    commands: [
      "set -eu",
      "export AWS_DEFAULT_REGION=\($region | @sh)",
      "BUCKET=\($bucket | @sh)",
      "TAG=\($tag | @sh)",
      "D=/opt/ims/releases/$TAG",
      "BUNDLE=/tmp/ims-bundle-$TAG.tar.gz",
      "mkdir -p \"$D\"",
      "aws s3 cp \"s3://$BUCKET/releases/$TAG/bundle.tar.gz\" \"$BUNDLE\" --only-show-errors",
      "tar --no-same-owner -xzf \"$BUNDLE\" -C \"$D\"",
      "rm -f \"$BUNDLE\"",
      "exec bash \"$D/deploy.sh\" \"$TAG\" \($image | @sh)"
    ]
  }' >"$PARAMS_FILE"

echo "==> sending the deploy command to $EC2_INSTANCE_ID"
COMMAND_ID=$(aws_text ssm send-command \
  --instance-ids "$EC2_INSTANCE_ID" \
  --document-name AWS-RunShellScript \
  --comment "ims deploy $TAG" \
  --parameters "file://$PARAMS_FILE" \
  --timeout-seconds "$DELIVERY_TIMEOUT" \
  --output-s3-bucket-name "$ARTIFACT_BUCKET" \
  --output-s3-key-prefix "$LOG_PREFIX" \
  --query Command.CommandId)
readonly COMMAND_ID
readonly FULL_LOG=s3://$ARTIFACT_BUCKET/$LOG_PREFIX/$COMMAND_ID/$EC2_INSTANCE_ID/awsrunShellScript/0.awsrunShellScript/
echo "    command id: $COMMAND_ID"

# Poll with explicit terminal states and a hard deadline.
deadline=$((SECONDS + DEADLINE_SECONDS))
status=Pending
last_reported=""
while :; do
  sleep "$POLL_SECONDS"
  if out=$(aws_text ssm get-command-invocation --command-id "$COMMAND_ID" \
    --instance-id "$EC2_INSTANCE_ID" --query Status 2>&1); then
    status=$out
  else
    case "$out" in
      # The invocation is registered a moment after send-command returns.
      *InvocationDoesNotExist*) status=Pending ;;
      *)
        echo "ERROR: could not read the command status: $out" >&2
        exit 1
        ;;
    esac
  fi

  case "$status" in
    Success | Failed | Cancelled | TimedOut | Cancelling) break ;;
  esac

  if [ "$status" != "$last_reported" ]; then
    echo "    status: $status"
    last_reported=$status
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "ERROR: the deploy did not finish within $((DEADLINE_SECONDS / 60)) minutes (last status: $status)" >&2
    echo "Full log (once the command ends): $FULL_LOG" >&2
    exit 1
  fi
done

echo "==> final status: $status"
echo "---- host output (SSM keeps the first 24 KB; the full log is in S3) ----"
aws_text ssm get-command-invocation --command-id "$COMMAND_ID" \
  --instance-id "$EC2_INSTANCE_ID" --query StandardOutputContent || true
if [ "$status" != Success ]; then
  echo "---- host errors ----"
  aws_text ssm get-command-invocation --command-id "$COMMAND_ID" \
    --instance-id "$EC2_INSTANCE_ID" --query StandardErrorContent || true
fi
echo "-----------------------------------------------------------------------"
echo "Full log: $FULL_LOG"

[ "$status" = Success ]
