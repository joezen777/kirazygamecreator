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
    Resource = [aws_ssm_parameter.client_secret.arn, aws_ssm_parameter.cookie_secret.arn] }]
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
  metadata_options { http_tokens = "required" }
  root_block_device {
    volume_size = 30 # free tier EBS: 30 GB
    volume_type = "gp3"
    encrypted   = true
  }
  user_data_replace_on_change = true
  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    region       = var.region
    image        = var.kirocrew_image
    issuer       = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.this.id}"
    client_id    = aws_cognito_user_pool_client.proxy.id
    redirect_url = "https://${aws_cloudfront_distribution.this.domain_name}/oauth2/callback"
    secret_param = aws_ssm_parameter.client_secret.name
    cookie_param = aws_ssm_parameter.cookie_secret.name
    cf_domain    = aws_cloudfront_distribution.this.domain_name
    swap_gb      = var.swap_gb
    # Shared with local runs: derived image (Node under /usr) and the Task Runner tool allowlist.
    dockerfile_b64 = filebase64("${path.module}/../../local/Dockerfile")
    hooks_json     = jsonencode(jsondecode(file("${path.module}/../../local/crew-hooks.json")))
  })
  tags = { Name = "${var.name}-gw" }
}
