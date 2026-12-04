output "url" { value = "https://${aws_cloudfront_distribution.this.domain_name}" }
output "instance_id" { value = aws_instance.gw.id }
output "user_pool_id" { value = aws_cognito_user_pool.this.id }
output "ssm_login_cmd" {
  value = "aws ssm start-session --target ${aws_instance.gw.id} --region ${var.region}   # then: sudo docker exec -it kirocrew kiro-cli login"
}
output "login_url" { value = "https://${aws_cloudfront_distribution.this.domain_name}/" }
output "allowed_email_domain" { value = lower(var.allowed_email_domain) }
