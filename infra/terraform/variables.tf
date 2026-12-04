variable "region" {
  type    = string
  default = "us-east-1"
}
variable "aws_profile" {
  type    = string
  default = null
}
variable "name" {
  type    = string
  default = "kirazy"
}
variable "instance_type" {
  # Idle Kiro Crew already uses ~740 MB (RAM+swap) on a t3.micro; a real Task Runner run thrashes 1 GB.
  # t3.small (2 GB) is free-tier eligible on accounts created after Jul 2025 (credit-based Free plan; check with
  # `aws ec2 describe-instance-types --filters Name=free-tier-eligible,Values=true`). Older accounts: only t2/t3.micro.
  description = "EC2 type. Must be in this account's free-tier-eligible list."
  type        = string
  default     = "t3.small"
}
variable "allowed_email_domain" {
  # No default on purpose: supply it from an untracked terraform.tfvars locally, or the GitHub repo variable
  # ALLOWED_EMAIL_DOMAIN (-> TF_VAR_allowed_email_domain) in CI. Enforced by the Cognito pre-sign-up Lambda
  # (self-sign-up) and again by oauth2-proxy --email-domain and the crew-login broker.
  description = "Only emails ending in @<this domain> may sign up / sign in (exact match, no subdomains), e.g. example.com."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.allowed_email_domain))
    error_message = "allowed_email_domain must be a lowercase DNS domain such as example.com (no @, no wildcard)."
  }
}
variable "crew_session_ttl" {
  description = "Lifetime of the Kiro Crew dashboard session minted by the crew-login broker (matches the oauth2-proxy cookie)."
  type        = string
  default     = "8h"
}
variable "kirocrew_image" {
  type    = string
  default = "ghcr.io/kirodotdev/kirocrew:stable"
}
variable "swap_gb" {
  description = "Swap file size on the instance (EBS-backed, inside the 30 GB free-tier volume)."
  type        = number
  default     = 2
}
variable "oauth2_proxy_image" {
  type    = string
  default = "quay.io/oauth2-proxy/oauth2-proxy:v7.7.1"
}
variable "nginx_image" {
  type    = string
  default = "public.ecr.aws/nginx/nginx:1.27-alpine"
}
variable "pause_image" {
  description = "Owns the shared network namespace (kirocrew + oauth2-proxy + nginx), like a Kubernetes pod sandbox."
  type        = string
  default     = "registry.k8s.io/pause:3.10"
}
