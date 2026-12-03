terraform {
  required_version = ">= 1.6"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.80" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # Remote state is supplied by CI via -backend-config (see infra/README.md). Local runs use local state.
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile # null in CI (OIDC creds from env)
  default_tags { tags = { Project = "kirazygamecreator", ManagedBy = "terraform" } }
}
