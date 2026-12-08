# These values contain the account id: scripts read them with `terraform output -raw` and never print them.
output "ecr_repository_url" { value = aws_ecr_repository.runtime.repository_url }
output "results_bucket" { value = aws_s3_bucket.results.bucket }
output "runtime_arn" { value = try(aws_bedrockagentcore_agent_runtime.qa[0].agent_runtime_arn, "") }
output "image_tag" { value = var.image_tag }
