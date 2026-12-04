terraform {
  required_version = ">= 1.6"
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 5.80" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
    archive = { source = "hashicorp/archive", version = "~> 2.4" }
  }
  # CI passes bucket/key/region via -backend-config. Local runs: `terraform init -backend=false`.
  backend "s3" {}
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile # null in CI (OIDC creds from env)
  default_tags { tags = { Project = "kirazygamecreator", ManagedBy = "terraform" } }
  # Some accounts auto-tag new resources with the creator's identity (incl. an email). Ignore those keys so plans
  # never show (or log in CI) them and don't fight the tagger.
  ignore_tags { keys = ["CreatorId", "CreatorName"] }
}
