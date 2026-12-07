#!/usr/bin/env python3
"""Derive an Amazon SES SMTP password from an IAM secret access key.

SES SMTP does not accept the IAM secret key directly: the password is an AWS SigV4
signature of the fixed message "SendRawEmail", computed with the secret key for one
region (AWS documentation: "Obtaining Amazon SES SMTP credentials").

Usage (the secret is read from stdin, so it never appears in the process list or in
your shell history):

    printf '%s' "$SECRET_ACCESS_KEY" | python infra/scripts/ses-smtp-password.py us-east-1

The SMTP username is the access key ID itself. See docs/runbook.md, "SES alert email".
"""

import base64
import hashlib
import hmac
import re
import sys

# Fixed values from the AWS algorithm.
DATE = "11111111"
SERVICE = "ses"
MESSAGE = "SendRawEmail"
TERMINAL = "aws4_request"
VERSION = 0x04


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def smtp_password(secret_access_key: str, region: str) -> str:
    signature = _sign(("AWS4" + secret_access_key).encode("utf-8"), DATE)
    for part in (region, SERVICE, TERMINAL, MESSAGE):
        signature = _sign(signature, part)
    return base64.b64encode(bytes([VERSION]) + signature).decode("utf-8")


def main() -> int:
    if len(sys.argv) != 2 or not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", sys.argv[1]):
        print("usage: ses-smtp-password.py <aws-region>   (secret access key on stdin)", file=sys.stderr)
        return 2
    secret = sys.stdin.read().strip()
    if not secret:
        print("no secret access key on stdin", file=sys.stderr)
        return 2
    print(smtp_password(secret, sys.argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
