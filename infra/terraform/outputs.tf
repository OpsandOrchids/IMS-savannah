output "instance_id" {
  description = "EC2 instance ID (GitHub variable EC2_INSTANCE_ID in change 4)."
  value       = aws_instance.app.id
}

output "public_ip" {
  description = "Elastic IP: the app is served at http://<public_ip>/."
  value       = aws_eip.app.public_ip
}

output "app_url" {
  description = "Public URL of the app (plain HTTP; no TLS is an accepted risk)."
  value       = "http://${aws_eip.app.public_ip}/"
}

output "aws_region" {
  description = "Region (GitHub variable AWS_REGION in change 4)."
  value       = var.aws_region
}

output "artifacts_bucket" {
  description = "Bundle and command-log bucket (GitHub variable ARTIFACT_BUCKET in change 4)."
  value       = aws_s3_bucket.artifacts.id
}

output "deploy_role_arn" {
  description = "Role assumed by GitHub Actions through OIDC (GitHub variable AWS_DEPLOY_ROLE_ARN in change 4)."
  value       = aws_iam_role.deploy.arn
}

output "data_volume_id" {
  description = "Persistent data volume (protected by prevent_destroy)."
  value       = aws_ebs_volume.data.id
}

output "ssh_command" {
  description = "Backup access over SSH, from admin_cidr only."
  value       = "ssh ubuntu@${aws_eip.app.public_ip}"
}

output "ssm_shell_command" {
  description = "Primary shell access through Session Manager (needs the session-manager-plugin)."
  value       = "aws ssm start-session --region ${var.aws_region} --target ${aws_instance.app.id}"
}

output "alertmanager_smtp_user" {
  description = "IAM user whose access key becomes the SES SMTP credentials (docs/runbook.md, SES alert email)."
  value       = aws_iam_user.alertmanager_smtp.name
}

output "prometheus_port_forward_command" {
  description = "Forwards localhost:9090 to Prometheus on the host's loopback; then open http://localhost:9090."
  value       = "aws ssm start-session --region ${var.aws_region} --target ${aws_instance.app.id} --document-name AWS-StartPortForwardingSession --parameters '{\"portNumber\":[\"9090\"],\"localPortNumber\":[\"9090\"]}'"
}

output "grafana_port_forward_command" {
  description = "Forwards localhost:3000 to Grafana on the host's loopback; then open http://localhost:3000."
  value       = "aws ssm start-session --region ${var.aws_region} --target ${aws_instance.app.id} --document-name AWS-StartPortForwardingSession --parameters '{\"portNumber\":[\"3000\"],\"localPortNumber\":[\"3000\"]}'"
}
