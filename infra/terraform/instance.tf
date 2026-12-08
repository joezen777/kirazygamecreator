data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "random_password" "cookie" {
  length  = 32
  special = false
}

# Secrets in SSM Parameter Store (standard tier is free); instance reads them at boot.
resource "aws_ssm_parameter" "client_secret" {
  name  = "/${var.name}/oauth2/client_secret"
  type  = "SecureString"
  value = aws_cognito_user_pool_client.proxy.client_secret
}
resource "aws_ssm_parameter" "cookie_secret" {
  name  = "/${var.name}/oauth2/cookie_secret"
  type  = "SecureString"
  value = random_password.cookie.result
}
# Shared secret CloudFront adds as a custom origin header; nginx on the instance 403s anything without it.
resource "random_password" "origin" {
  length  = 40
  special = false
}
resource "aws_ssm_parameter" "origin_secret" {
  name  = "/${var.name}/auth/origin_secret"
  type  = "SecureString"
  value = random_password.origin.result
}
# Key nginx adds on /_crew/ only; the crew-login broker refuses requests without it.
resource "random_password" "broker" {
  length  = 40
  special = false
}
resource "aws_ssm_parameter" "broker_key" {
  name  = "/${var.name}/auth/broker_key"
  type  = "SecureString"
  value = random_password.broker.result
}
# Not secret, but kept out of user_data so changing it is `terraform apply` + `scripts/aws-crew.sh reload`, no reboot.
resource "aws_ssm_parameter" "allowed_email_domain" {
  name  = "/${var.name}/auth/allowed_email_domain"
  type  = "String"
  value = lower(var.allowed_email_domain)
}

resource "aws_iam_role" "gw" {
  name_prefix = "${var.name}-gw-"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.gw.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}
resource "aws_iam_role_policy" "params" {
  role = aws_iam_role.gw.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["ssm:GetParameter"],
      Resource = [aws_ssm_parameter.client_secret.arn, aws_ssm_parameter.cookie_secret.arn, aws_ssm_parameter.origin_secret.arn,
    aws_ssm_parameter.broker_key.arn, aws_ssm_parameter.allowed_email_domain.arn] }]
  })
}
resource "aws_iam_instance_profile" "gw" {
  name_prefix = "${var.name}-gw-"
  role        = aws_iam_role.gw.name
}

resource "aws_instance" "gw" {
  ami                         = data.aws_ssm_parameter.al2023.value
  instance_type               = var.instance_type
  subnet_id                   = data.aws_subnets.default.ids[0]
  vpc_security_group_ids      = [aws_security_group.gw.id]
  iam_instance_profile        = aws_iam_instance_profile.gw.name
  associate_public_ip_address = true
  # Hop limit 1: containers (one NAT hop away) cannot fetch the instance role's credentials from IMDS.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2 # containers on the Docker bridge can use the instance role (user-requested for Bedrock/Nova Act/AgentCore)
  }
  root_block_device {
    volume_size = 30 # free tier EBS: 30 GB
    volume_type = "gp3"
    encrypted   = true
  }
  # false: a user_data change stops/starts the instance (same EBS volume, same EIP) and the per-boot script re-applies
  # it, instead of replacing the instance and losing the Kiro login / workspace.
  user_data_replace_on_change = false
  # Embedded files are gzip+base64 to stay under EC2's 16 KB user_data limit (gzipping the whole user_data via
  # user_data_base64 works too, but the AWS provider then shows a perpetual user_data diff).
  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    image       = var.kirocrew_image
    cf_domain   = aws_cloudfront_distribution.this.domain_name
    swap_gb     = var.swap_gb
    pause_image = var.pause_image
    broker_b64  = base64gzip(file("${path.module}/files/crew-broker.py"))
    auth_up_b64 = base64gzip(templatefile("${path.module}/files/auth-up.sh.tftpl", {
      region       = var.region
      issuer       = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.this.id}"
      client_id    = aws_cognito_user_pool_client.proxy.id
      redirect_url = "https://${aws_cloudfront_distribution.this.domain_name}/oauth2/callback"
      secret_param = aws_ssm_parameter.client_secret.name
      cookie_param = aws_ssm_parameter.cookie_secret.name
      origin_param = aws_ssm_parameter.origin_secret.name
      broker_param = aws_ssm_parameter.broker_key.name
      domain_param = aws_ssm_parameter.allowed_email_domain.name
      crew_ttl     = var.crew_session_ttl
      oauth2_image = var.oauth2_proxy_image
      nginx_image  = var.nginx_image
    }))
    # Shared with local runs: derived image (Node under /usr) and the Task Runner tool allowlist.
    dockerfile_b64 = base64gzip(file("${path.module}/../../local/Dockerfile"))
    hooks_json     = jsonencode(jsondecode(file("${path.module}/../../local/crew-hooks.json")))
  })
  tags = { Name = "${var.name}-gw" }
  # The AMI data source tracks "latest AL2023"; without this every new AMI release would REPLACE the instance (and
  # wipe the Kiro login / workspace) on the next apply. Upgrade deliberately: terraform apply -replace=aws_instance.gw
  # user_data only runs at first boot; ignoring it avoids an instance stop/start on edits
  lifecycle { ignore_changes = [ami, user_data] }
}

# AI services for the Crew host: full access to Bedrock, Nova Act and AgentCore (user-requested, 2026-12-04).
# NOT free tier when used (model/agent usage is billed). Scope is service-wide on purpose; tighten later.
resource "aws_iam_role_policy" "ai_services" {
  name = "ai-services-full"
  role = aws_iam_role.gw.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "BedrockNovaActAgentCoreFull"
      Effect   = "Allow"
      Action   = ["bedrock:*", "nova-act:*", "bedrock-agentcore:*"]
      Resource = "*"
      },
      {
        Sid      = "PassRolesToAiServices"
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = "*"
        Condition = {
          StringEquals = { "iam:PassedToService" = ["bedrock.amazonaws.com", "bedrock-agentcore.amazonaws.com"] }
        }
      },
      {
        # Nova Act service-linked role (user-requested, 2026-12-08); limited to that one service.
        Sid      = "NovaActServiceLinkedRole"
        Effect   = "Allow"
        Action   = ["iam:CreateServiceLinkedRole"]
        Resource = "arn:aws:iam::*:role/aws-service-role/nova-act.amazonaws.com/*"
        Condition = {
          StringEquals = { "iam:AWSServiceName" = "nova-act.amazonaws.com" }
        }
    }]
  })
}
