# AgentCore QA runtime (opensearchdev account ONLY). A separate stack from infra/terraform so the live Kiro Crew
# instance stack (AWS provider 5.x) is never touched. Hosts the categorysolitaire `qa-harness-agentcore-browser/`
# variant in Amazon Bedrock AgentCore Runtime; the runtime drives AgentCore Browser and calls a Bedrock vision model.
# Paid when used (opensearchdev, user-approved 2026-12-08): AgentCore Runtime (vCPU/GB-seconds while a session is
# active), AgentCore Browser sessions, Bedrock model tokens, ECR storage, S3 storage. Nothing runs when idle.
# Apply through scripts/agentcore-qa/deploy.sh (it builds and pushes the image first). State is local and gitignored.
terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "kirazygamecreator", Component = "agentcore-qa" }
  }
  ignore_tags {
    keys = ["CreatorName"] # this account auto-tags resources with an email; keep it out of plans and logs
  }
}

data "aws_caller_identity" "me" {}
data "aws_partition" "p" {}

locals {
  account = data.aws_caller_identity.me.account_id
  arn_pre = "arn:${data.aws_partition.p.partition}"
}

resource "aws_ecr_repository" "runtime" {
  name                 = "kirazy-qa-runtime"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true
  image_scanning_configuration { scan_on_push = true }
}

resource "aws_ecr_lifecycle_policy" "runtime" {
  repository = aws_ecr_repository.runtime.name
  policy = jsonencode({ rules = [{
    rulePriority = 1, description = "keep the last 10 images",
    selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 },
    action       = { type = "expire" }
  }] })
}

resource "aws_s3_bucket" "results" {
  bucket_prefix = "kirazy-qa-results-"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "results" {
  bucket                  = aws_s3_bucket.results.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "results" {
  bucket = aws_s3_bucket.results.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_lifecycle_configuration" "results" {
  bucket = aws_s3_bucket.results.id
  rule {
    id     = "expire-runs"
    status = "Enabled"
    filter { prefix = "runs/" }
    expiration { days = var.results_retention_days }
  }
}

# Execution role assumed by AgentCore Runtime for the container.
resource "aws_iam_role" "runtime" {
  name = "kirazy-qa-runtime"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = local.account }
        ArnLike      = { "aws:SourceArn" = "${local.arn_pre}:bedrock-agentcore:${var.region}:${local.account}:*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "runtime" {
  name = "kirazy-qa-runtime"
  role = aws_iam_role.runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "PullImage", Effect = "Allow", Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"], Resource = aws_ecr_repository.runtime.arn },
      { Sid = "EcrAuth", Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
      {
        Sid      = "Logs", Effect = "Allow",
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"],
        Resource = "${local.arn_pre}:logs:${var.region}:${local.account}:log-group:/aws/bedrock-agentcore/runtimes/*"
      },
      { Sid = "LogGroups", Effect = "Allow", Action = ["logs:DescribeLogGroups"], Resource = "${local.arn_pre}:logs:${var.region}:${local.account}:log-group:*" },
      { Sid = "Traces", Effect = "Allow", Action = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"], Resource = "*" },
      {
        Sid       = "Metrics", Effect = "Allow", Action = ["cloudwatch:PutMetricData"], Resource = "*",
        Condition = { StringEquals = { "cloudwatch:namespace" = "bedrock-agentcore" } }
      },
      {
        Sid    = "WorkloadIdentity", Effect = "Allow",
        Action = ["bedrock-agentcore:GetWorkloadAccessToken", "bedrock-agentcore:GetWorkloadAccessTokenForJWT", "bedrock-agentcore:GetWorkloadAccessTokenForUserId"],
        Resource = [
          "${local.arn_pre}:bedrock-agentcore:${var.region}:${local.account}:workload-identity-directory/default",
          "${local.arn_pre}:bedrock-agentcore:${var.region}:${local.account}:workload-identity-directory/default/workload-identity/*",
        ]
      },
      {
        # The harness's observer model is configurable (harness.json), so allow Bedrock models in this region.
        Sid = "VisionModel", Effect = "Allow", Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
        Resource = [
          "${local.arn_pre}:bedrock:${var.region}::foundation-model/*",
          "${local.arn_pre}:bedrock:*::foundation-model/*",
          "${local.arn_pre}:bedrock:${var.region}:${local.account}:inference-profile/*",
        ]
      },
      {
        # AgentCore Browser sessions (the AWS-managed aws.browser.v1 lives under an AWS-owned ARN).
        Sid = "Browser", Effect = "Allow",
        Action = ["bedrock-agentcore:StartBrowserSession", "bedrock-agentcore:StopBrowserSession", "bedrock-agentcore:GetBrowserSession",
        "bedrock-agentcore:ListBrowserSessions", "bedrock-agentcore:ConnectBrowserAutomationStream", "bedrock-agentcore:UpdateBrowserStream"],
        Resource = "*"
      },
      { Sid = "WriteResults", Effect = "Allow", Action = ["s3:PutObject", "s3:GetObject"], Resource = "${aws_s3_bucket.results.arn}/runs/*" },
      { Sid = "ListResults", Effect = "Allow", Action = ["s3:ListBucket"], Resource = aws_s3_bucket.results.arn },
    ]
  })
}

# Created only once an image tag is given (deploy.sh pushes the image first).
resource "aws_bedrockagentcore_agent_runtime" "qa" {
  count              = var.image_tag == "" ? 0 : 1
  agent_runtime_name = "kirazy_qa_runtime"
  description        = "categorysolitaire qa-harness-agentcore-browser runner (kirazygamecreator scripts/agentcore-qa)"
  role_arn           = aws_iam_role.runtime.arn

  agent_runtime_artifact {
    container_configuration {
      container_uri = "${aws_ecr_repository.runtime.repository_url}:${var.image_tag}"
    }
  }
  network_configuration { network_mode = "PUBLIC" } # needs internet: GitHub (harness fetch) and the live card sites
  protocol_configuration { server_protocol = "HTTP" }
  lifecycle_configuration {
    idle_runtime_session_timeout = 900   # s; /ping answers HealthyBusy while a run is in progress
    max_lifetime                 = 28800 # s (8 h, the service maximum)
  }
  environment_variables = {
    RESULTS_BUCKET = aws_s3_bucket.results.bucket
    CS_REMOTE      = var.categorysolitaire_remote
  }
  depends_on = [aws_iam_role_policy.runtime]
}
