terraform {
  required_version = ">= 1.6"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.80" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # CI passes bucket/key/region via -backend-config. Local runs: `terraform init -backend=false`.
  backend "s3" {}
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile # null in CI (OIDC creds from env)
  default_tags { tags = { Project = "kirazygamecreator", ManagedBy = "terraform" } }
}
