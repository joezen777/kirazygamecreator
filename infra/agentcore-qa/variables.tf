variable "region" {
  description = "AgentCore Runtime/Browser and Bedrock region"
  type        = string
  default     = "us-east-1"
}

variable "image_tag" {
  description = "Runtime image tag in the ECR repository; empty = create everything except the runtime (first deploy)"
  type        = string
  default     = ""
}

variable "results_retention_days" {
  description = "Days QA run results are kept in the results bucket"
  type        = number
  default     = 90
}

variable "categorysolitaire_remote" {
  description = "Public git remote of the game repo the runtime fetches the harness from"
  type        = string
  default     = "https://github.com/joezen777/categorysolitaire.git"
}
