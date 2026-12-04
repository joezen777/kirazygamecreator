# Cognito pre-sign-up trigger (Lambda free tier: 1M requests + 400k GB-s per month, always free).
data "archive_file" "presignup" {
  type        = "zip"
  source_file = "${path.module}/lambda/presignup/index.mjs"
  output_path = "${path.module}/.build/presignup.zip"
}

resource "aws_cloudwatch_log_group" "presignup" {
  name              = "/aws/lambda/${var.name}-presignup"
  retention_in_days = 14 # CloudWatch Logs free tier: 5 GB ingest/storage
}

resource "aws_iam_role" "presignup" {
  name_prefix = "${var.name}-presignup-"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}
# Inline, write-only to its own log group (no managed policies; the deploy role may only attach SSM core).
resource "aws_iam_role_policy" "presignup_logs" {
  role = aws_iam_role.presignup.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"],
    Resource = "${aws_cloudwatch_log_group.presignup.arn}:*" }]
  })
}

resource "aws_lambda_function" "presignup" {
  function_name    = "${var.name}-presignup"
  role             = aws_iam_role.presignup.arn
  runtime          = "nodejs22.x"
  handler          = "index.handler"
  filename         = data.archive_file.presignup.output_path
  source_code_hash = data.archive_file.presignup.output_base64sha256
  memory_size      = 128
  timeout          = 5
  environment { variables = { ALLOWED_EMAIL_DOMAIN = lower(var.allowed_email_domain) } }
  depends_on = [aws_cloudwatch_log_group.presignup, aws_iam_role_policy.presignup_logs]
}

resource "aws_lambda_permission" "cognito" {
  statement_id  = "AllowCognitoPreSignUp"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.presignup.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.this.arn
}
