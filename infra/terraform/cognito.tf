# Self-sign-up restricted to @var.allowed_email_domain (pre-sign-up Lambda, lambda.tf). The user proves inbox ownership
# with the emailed verification code (Cognito default sender, free); nobody is auto-confirmed or auto-verified.
# Users are NOT managed in Terraform (emails would land in state and CI logs): use scripts/crew-users.sh.
resource "aws_cognito_user_pool" "this" {
  name                     = "${var.name}-users"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  user_pool_tier           = "ESSENTIALS" # free tier 10k MAU (Lite/Essentials). PLUS (threat protection) is NOT free.

  admin_create_user_config { allow_admin_create_user_only = false }
  lambda_config { pre_sign_up = aws_lambda_function.presignup.arn }

  verification_message_template { default_email_option = "CONFIRM_WITH_CODE" }
  # A changed email stays unverified (and the old one stays in force) until the new address confirms its code.
  user_attribute_update_settings { attributes_require_verification_before_update = ["email"] }
  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  # TOTP MFA is optional (users can enrol in the hosted UI). SMS MFA would cost SNS money, so it stays off.
  mfa_configuration = "OPTIONAL"
  software_token_mfa_configuration { enabled = true }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 3
  }
}

# Cheap role marker for later use (nothing gates on it yet: every verified @domain user is admitted).
resource "aws_cognito_user_group" "admins" {
  name         = "admins"
  user_pool_id = aws_cognito_user_pool.this.id
  description  = "Crew operators (manage users via scripts/crew-users.sh)"
}

resource "random_id" "domain" { byte_length = 4 }
resource "aws_cognito_user_pool_domain" "this" {
  domain       = "${var.name}-${random_id.domain.hex}"
  user_pool_id = aws_cognito_user_pool.this.id
}

resource "aws_cognito_user_pool_client" "proxy" {
  name                                 = "${var.name}-oauth2-proxy"
  user_pool_id                         = aws_cognito_user_pool.this.id
  generate_secret                      = true
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = ["https://${aws_cloudfront_distribution.this.domain_name}/oauth2/callback"]
  logout_urls                          = ["https://${aws_cloudfront_distribution.this.domain_name}/"]
  explicit_auth_flows                  = ["ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors        = "ENABLED"
  enable_token_revocation              = true
  id_token_validity                    = 60
  access_token_validity                = 60
  refresh_token_validity               = 12
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }
}
