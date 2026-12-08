# Persistent data volume (/data on the host: postgres, prometheus, grafana).
# It is independent of the instance: replacing the instance detaches it and attaches
# it to the new one; cloud-init mounts it without formatting when it has a filesystem.

resource "aws_ebs_volume" "data" {
  availability_zone = local.availability_zone
  size              = var.data_volume_size_gb
  type              = "gp3"
  encrypted         = true

  tags = {
    Name     = "${local.name}-data"
    Snapshot = "${local.name}-data-daily" # selected by the DLM policy below
  }

  lifecycle {
    # Terraform refuses any plan that would delete this volume. Teardown steps are in
    # docs/runbook.md.
    prevent_destroy = true
  }
}

resource "aws_volume_attachment" "data" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.data.id
  instance_id = aws_instance.app.id

  # Stop the instance before detaching so the filesystem is unmounted cleanly when the
  # instance is replaced.
  stop_instance_before_detaching = true
}

# --------------------------------------------------------------------------------------
# Daily snapshots of the data volume, 7 kept.
# --------------------------------------------------------------------------------------
resource "aws_iam_role" "dlm" {
  name = "${local.name}-dlm"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "dlm.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "dlm" {
  role       = aws_iam_role.dlm.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}

# The description allows only letters, digits, spaces, hyphens and underscores.
resource "aws_dlm_lifecycle_policy" "data" {
  description        = "IMS data volume daily snapshots - 7 retained"
  execution_role_arn = aws_iam_role.dlm.arn
  state              = "ENABLED"

  policy_details {
    resource_types = ["VOLUME"]

    target_tags = {
      Snapshot = "${local.name}-data-daily"
    }

    schedule {
      name      = "daily"
      copy_tags = true

      create_rule {
        interval      = 24
        interval_unit = "HOURS"
        times         = ["03:00"] # UTC
      }

      retain_rule {
        count = 7
      }

      tags_to_add = {
        SnapshotCreator = "dlm"
      }
    }
  }
}
