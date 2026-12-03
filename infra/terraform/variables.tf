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
  description = "t3.micro is free-tier eligible (accounts <=Jul 2025: 750h/mo for 12 months)."
  type        = string
  default     = "t3.micro"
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
