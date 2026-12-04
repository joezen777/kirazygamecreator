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
variable "users" {
  description = "Cognito users to create (email => display name). Cognito emails each a temporary password."
  type        = map(string)
  default     = {}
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
