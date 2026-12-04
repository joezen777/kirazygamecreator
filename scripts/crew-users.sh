#!/usr/bin/env bash
# Manage Kiro Crew sign-ins in the Cognito user pool. Emails are runtime arguments only: never put them in files,
# Terraform, commits or CI logs. Normal users self-sign-up in the hosted UI (only @allowed_email_domain is accepted);
# this script is for admins.
#   scripts/crew-users.sh add <email> [--suppress]   admin-create; Cognito emails a temporary password (3 days)
#                                                    (--suppress: no email; then use set-password)
#   scripts/crew-users.sh set-password <email>       set a PERMANENT password (prompted, not echoed; for out-of-band/tests)
#   scripts/crew-users.sh reset <email>              force a password reset (Cognito emails a code)
#   scripts/crew-users.sh mfa-reset <email>          clear TOTP so the user re-enrols (lost authenticator)
#   scripts/crew-users.sh disable <email>            block sign-in + revoke refresh tokens (live session ends <=30 min)
#   scripts/crew-users.sh enable <email>
#   scripts/crew-users.sh delete <email>             disable, sign out, delete
#   scripts/crew-users.sh admin|unadmin <email>      add/remove the `admins` group
#   scripts/crew-users.sh show <email>               status, verified flag, groups
#   scripts/crew-users.sh list                       all users (prints emails to YOUR terminal only; don't paste them)
#   scripts/crew-users.sh crew-logout                end every live Crew dashboard session (kirocrew logout, via SSM)
# Env: AWS_PROFILE (default opensearchdev), AWS_REGION (default us-east-1), USER_POOL_ID (default: terraform output).
# Example: scripts/crew-users.sh add you@example.com
set -euo pipefail
cd "$(dirname "$0")/.."
export AWS_PROFILE="${AWS_PROFILE:-opensearchdev}" AWS_REGION="${AWS_REGION:-us-east-1}"
POOL="${USER_POOL_ID:-$(terraform -chdir=infra/terraform output -raw user_pool_id)}"
cmd="${1:-}"; email="${2:-}"
need() { [ -n "$email" ] || { echo "usage: $0 $cmd <email>" >&2; exit 2; }; email=$(echo "$email" | tr '[:upper:]' '[:lower:]'); }
idp() { aws cognito-idp "$@" --user-pool-id "$POOL"; }

case "$cmd" in
  add)
    need
    extra=(--desired-delivery-mediums EMAIL)
    [ "${3:-}" = "--suppress" ] && extra=(--message-action SUPPRESS)
    # email_verified=true: the admin vouches for the address (the pre-sign-up Lambda still enforces the domain).
    idp admin-create-user --username "$email" "${extra[@]}" \
      --user-attributes Name=email,Value="$email" Name=email_verified,Value=true \
      --query 'User.UserStatus' --output text ;;
  set-password)
    need
    read -r -s -p "New permanent password for $email: " pw; echo
    idp admin-set-user-password --username "$email" --password "$pw" --permanent && echo "password set" ;;
  reset)      need; idp admin-reset-user-password --username "$email" && echo "reset code emailed" ;;
  mfa-reset)  need; idp admin-set-user-mfa-preference --username "$email" \
                --software-token-mfa-settings Enabled=false,PreferredMfa=false && echo "TOTP cleared" ;;
  disable)    need; idp admin-disable-user --username "$email"; idp admin-user-global-sign-out --username "$email"
              echo "disabled; oauth2-proxy drops the session at its next refresh (<=30 min). For immediate effect: $0 crew-logout" ;;
  enable)     need; idp admin-enable-user --username "$email" && echo enabled ;;
  delete)     need; idp admin-disable-user --username "$email" || true
              idp admin-user-global-sign-out --username "$email" || true
              idp admin-delete-user --username "$email" && echo deleted ;;
  admin)      need; idp admin-add-user-to-group --username "$email" --group-name admins && echo "added to admins" ;;
  unadmin)    need; idp admin-remove-user-from-group --username "$email" --group-name admins && echo "removed from admins" ;;
  show)       need
              idp admin-get-user --username "$email" \
                --query '{status:UserStatus,enabled:Enabled,email_verified:UserAttributes[?Name==`email_verified`]|[0].Value,mfa:UserMFASettingList}'
              idp admin-list-groups-for-user --username "$email" --query 'Groups[].GroupName' --output text ;;
  list)       idp list-users --query 'Users[].[Attributes[?Name==`email`]|[0].Value,UserStatus,Enabled]' --output text ;;
  crew-logout)
    exec scripts/aws-crew.sh crew-logout ;;
  *) sed -n '2,19p' "$0"; exit 2 ;;
esac
