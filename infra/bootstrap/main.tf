# One-time bootstrap (local state): S3 bucket for Terraform state + GitHub OIDC role for Actions.
# Run:  terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply -var github_repo=OWNER/REPO -var aws_profile=PROFILE
# Then store the outputs as GitHub *repository variables* (AWS_ROLE_ARN, TF_STATE_BUCKET, AWS_REGION). Never commit them.
terraform {
  required_version = ">= 1.6"
  required_providers { aws = { source = "hashicorp/aws", version = "~> 5.80" } }
}
variable "github_repo" { type = string }
variable "region" {
  type    = string
  default = "us-east-1"
}
variable "aws_profile" {
  type    = string
  default = null
}
provider "aws" {
  region  = var.region
  profile = var.aws_profile
}
data "aws_caller_identity" "me" {}

resource "aws_s3_bucket" "state" { bucket = "kirazy-tfstate-${data.aws_caller_identity.me.account_id}" }
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}
resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}
resource "aws_iam_role" "gha" {
  name = "kirazy-github-actions"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        StringLike   = { "token.actions.githubusercontent.com:sub" = "repo:${var.github_repo}:*" }
      }
    }]
  })
}
# Broad on purpose for a throwaway sandbox account; tighten before reuse.
resource "aws_iam_role_policy_attachment" "admin" {
  role       = aws_iam_role.gha.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}
output "AWS_ROLE_ARN" { value = aws_iam_role.gha.arn }
output "TF_STATE_BUCKET" { value = aws_s3_bucket.state.bucket }
