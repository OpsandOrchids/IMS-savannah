# ======================================================================================
# Alert email through Amazon SES (change 5)
#
# Alertmanager sends through SES SMTP (port 587) as the IAM user below. Its access key
# is NOT created here: aws_iam_access_key would store the secret (and the derived SMTP
# password) in the Terraform state. The operator creates the key with the CLI and
# derives the SMTP password with infra/scripts/ses-smtp-password.py (docs/runbook.md,
# "SES alert email").
#
# While the account is in the SES sandbox, mail can only go to verified addresses;
# alerts are sent from and to the same verified address, which is enough.
# ======================================================================================

resource "aws_sesv2_email_identity" "alert" {
  # Creating it sends a verification email; click the link once.
  email_identity = var.alert_email
}

resource "aws_iam_user" "alertmanager_smtp" {
  name = "${local.name}-alertmanager-smtp"
  path = "/ims/"
}

resource "aws_iam_user_policy" "alertmanager_smtp" {
  name = "${local.name}-send-alert-email"
  user = aws_iam_user.alertmanager_smtp.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      # SES SMTP authorises ses:SendRawEmail. The condition limits the sender to the
      # alert address, so a leaked key cannot send mail as anyone else.
      Sid      = "SendAlertEmailOnly"
      Effect   = "Allow"
      Action   = "ses:SendRawEmail"
      Resource = "*"
      Condition = {
        StringEquals = { "ses:FromAddress" = var.alert_email }
      }
    }]
  })
}
