# The host: one Ubuntu 24.04 instance, bootstrapped entirely by cloud-init.
# There is no aws_key_pair: the admin's SSH key is templated into the user data.

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

locals {
  user_data = templatefile("${path.module}/../cloud-init/user-data.yaml.tftpl", {
    ssh_public_key = trimspace(var.ssh_public_key)
    # On Nitro instances the volume appears as
    # /dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_vol<id without the dash>.
    data_volume_serial = replace(aws_ebs_volume.data.id, "-", "")
  })
}

resource "aws_instance" "app" {
  ami                    = data.aws_ami.ubuntu.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.app.id]
  iam_instance_profile   = aws_iam_instance_profile.app.name

  # Needed for internet access during bootstrap, before the Elastic IP is associated.
  # The bootstrap script retries downloads to ride out the address switch.
  associate_public_ip_address = true

  user_data                   = local.user_data
  user_data_replace_on_change = true

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required" # IMDSv2 only
    # 1 hop: processes on the host can reach IMDS, containers on the Docker bridge
    # cannot, so a compromised container cannot take the instance role's credentials.
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.root_volume_size_gb
    encrypted             = true
    delete_on_termination = true
  }

  # Standard credits: CPU is throttled at the baseline instead of billing for surplus
  # credits, which keeps costs inside the budget.
  credit_specification {
    cpu_credits = "standard"
  }

  tags = { Name = "${local.name}-app" }

  lifecycle {
    # New Ubuntu AMIs must not replace the instance unexpectedly; AMI upgrades are a
    # deliberate `terraform apply -replace=aws_instance.app`.
    ignore_changes = [ami]
  }
}

# The public address survives instance replacement: the EIP is a separate resource
# and only the association is recreated.
resource "aws_eip" "app" {
  domain = "vpc"

  tags = { Name = "${local.name}-app" }
}

resource "aws_eip_association" "app" {
  allocation_id = aws_eip.app.id
  instance_id   = aws_instance.app.id
}
