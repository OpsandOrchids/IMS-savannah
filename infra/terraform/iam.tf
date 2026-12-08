locals {
  ssm_param_path_arn = "arn:${local.partition}:ssm:${var.aws_region}:${local.account_id}:parameter/ims/prod"
  ssm_param_arns     = [local.ssm_param_path_arn, "${local.ssm_param_path_arn}/*"]
  run_shell_doc_arn  = "arn:${local.partition}:ssm:${var.aws_region}::document/AWS-RunShellScript"
  instance_arn       = "arn:${local.partition}:ec2:${var.aws_region}:${local.account_id}:instance/${aws_instance.app.id}"
  github_oidc_url    = "token.actions.githubusercontent.com"
}

# ======================================================================================
# Instance role: SSM management, /ims/prod/* parameters, releases/* read, ssm-logs/* write
# ======================================================================================
resource "aws_iam_role" "instance" {
  name        = "${local.name}-instance"
  description = "Crafty Yarn IMS host: SSM agent, deploy secrets and bundles"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "instance_ssm_core" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "instance" {
  name = "${local.name}-instance-access"
  role = aws_iam_role.instance.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadProdParameters"
        Effect   = "Allow"
        Action   = ["ssm:GetParametersByPath", "ssm:GetParameters", "ssm:GetParameter"]
        Resource = local.ssm_param_arns
      },
      {
        # AmazonSSMManagedInstanceCore allows ssm:GetParameter(s) on every parameter.
        # This explicit deny limits parameter reads to /ims/prod/ whatever managed
        # policies grant.
        Sid         = "DenyOtherParameters"
        Effect      = "Deny"
        Action      = ["ssm:GetParametersByPath", "ssm:GetParameters", "ssm:GetParameter", "ssm:GetParameterHistory"]
        NotResource = local.ssm_param_arns
      },
      {
        # SecureString values use the AWS-managed aws/ssm key; only via SSM.
        Sid      = "DecryptParametersViaSsm"
        Effect   = "Allow"
        Action   = "kms:Decrypt"
        Resource = "arn:${local.partition}:kms:${var.aws_region}:${local.account_id}:key/*"
        Condition = {
          StringEquals = { "kms:ViaService" = "ssm.${var.aws_region}.amazonaws.com" }
        }
      },
      {
        Sid      = "ReadReleaseBundles"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.artifacts.arn}/releases/*"
      },
      {
        Sid      = "ListReleaseBundles"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.artifacts.arn
        Condition = {
          StringLike = { "s3:prefix" = ["releases/*"] }
        }
      },
      {
        # The SSM agent uploads command output for `send-command --output-s3-*`.
        Sid      = "WriteCommandLogs"
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "${aws_s3_bucket.artifacts.arn}/ssm-logs/*"
      },
      {
        Sid      = "CommandLogBucketEncryption"
        Effect   = "Allow"
        Action   = "s3:GetEncryptionConfiguration"
        Resource = aws_s3_bucket.artifacts.arn
      },
    ]
  })
}

resource "aws_iam_instance_profile" "app" {
  name = "${local.name}-instance"
  role = aws_iam_role.instance.name
}

# ======================================================================================
# GitHub Actions: OIDC provider and deploy role (no long-lived AWS keys in CI)
# ======================================================================================
resource "aws_iam_openid_connect_provider" "github" {
  count = var.create_github_oidc_provider ? 1 : 0

  url            = "https://${local.github_oidc_url}"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_github_oidc_provider ? 0 : 1

  url = "https://${local.github_oidc_url}"
}

locals {
  github_oidc_provider_arn = (
    var.create_github_oidc_provider
    ? aws_iam_openid_connect_provider.github[0].arn
    : data.aws_iam_openid_connect_provider.github[0].arn
  )

  # GitHub's OIDC subject names the repository either as owner/repo or, with immutable
  # IDs, as owner@<owner id>/repo@<repo id>. The IDs pin the trust to this exact
  # repository: a repository re-created later under the same name gets new IDs.
  github_repo_parts = split("/", var.github_repository)
  github_subject_repo = (
    var.github_owner_id != "" && var.github_repository_id != ""
    ? "${local.github_repo_parts[0]}@${var.github_owner_id}/${local.github_repo_parts[1]}@${var.github_repository_id}"
    : var.github_repository
  )
}

resource "aws_iam_role" "deploy" {
  name                 = "${local.name}-github-deploy"
  description          = "Assumed by GitHub Actions jobs in the production environment of ${var.github_repository}"
  max_session_duration = 3600

  # Only jobs that run in this repository's `production` environment can assume the
  # role. GitHub enforces the environment's protection rules (main branch only)
  # before issuing the token.
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.github_oidc_provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.github_oidc_url}:aud" = "sts.amazonaws.com"
          "${local.github_oidc_url}:sub" = "repo:${local.github_subject_repo}:environment:production"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  name = "${local.name}-github-deploy"
  role = aws_iam_role.deploy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "UploadBundles"
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "${aws_s3_bucket.artifacts.arn}/releases/*"
      },
      {
        Sid      = "ReadCommandLogs"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.artifacts.arn}/ssm-logs/*"
      },
      {
        Sid      = "ListCommandLogs"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.artifacts.arn
        Condition = {
          StringLike = { "s3:prefix" = ["ssm-logs/*"] }
        }
      },
      {
        # Both the instance and the document must match: commands to any other
        # instance, or with any other document, are denied.
        Sid      = "RunDeployCommandOnThisInstance"
        Effect   = "Allow"
        Action   = "ssm:SendCommand"
        Resource = [local.instance_arn, local.run_shell_doc_arn]
      },
      {
        # These read-only actions do not support resource-level permissions.
        Sid    = "ReadCommandStatus"
        Effect = "Allow"
        Action = [
          "ssm:GetCommandInvocation",
          "ssm:ListCommandInvocations",
          "ssm:ListCommands",
          "ssm:DescribeInstanceInformation",
        ]
        Resource = "*"
      },
    ]
  })
}
