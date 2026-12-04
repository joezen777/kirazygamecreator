# Auth proxy: Cognito sign-in in front of the AWS Kiro Crew dashboard

Status: deployed and verified end to end on the AWS stack, 2026-12-04, Kiro Crew 0.14.1, oauth2-proxy v7.7.1,
nginx 1.27. This document builds on [access-evaluation.md](access-evaluation.md) (Option A, the "crew-login broker").
Emails here are placeholders (`you@example.com`). The real allowed domain is never committed; it comes from
`terraform.tfvars` locally or the `ALLOWED_EMAIL_DOMAIN` repo variable in CI.

## What a user experiences
1. Open `https://<cloudfront-domain>/` (`terraform output -raw login_url`).
2. Cognito hosted UI. First time only: **Sign up** with a work email (`@<allowed_email_domain>`) and a password.
   Cognito emails a 6-digit code. Enter it to confirm the address. TOTP MFA is optional and can be enrolled later.
3. Sign in. You land in the Kiro Crew dashboard. There is no second token and no link from an admin.
4. The Crew session lasts 8 h. After that, opening `/` signs you in again silently while your Cognito/proxy session
   is still valid.

## Architecture
```
browser ──HTTPS──> CloudFront (*.cloudfront.net, redirect-to-https, adds X-Origin-Verify: <secret>)
          ──HTTP:80──> EC2 SG (CloudFront origin-facing prefix list only)
                       └─ :80 -> kirazy-net (pause container; owns ONE network namespace, the only published port)
                          ┌──────────────────────── shared netns (like a Kubernetes pod) ───────────────────────┐
                          │ nginx :8080        403 unless X-Origin-Verify matches; strips client identity /     │
                          │                    internal-auth headers; X-Forwarded-Proto=https; WebSocket        │
                          │                    upgrade; access log without query strings; "/" without a Crew    │
                          │                    cookie -> /_crew/login                                           │
                          │   └─> oauth2-proxy 127.0.0.1:4180   Cognito OIDC (PKCE), --email-domain, verified    │
                          │                    email only, cookie 8h / refresh 30m, Secure, HttpOnly, SameSite=Lax│
                          │        ├─> 127.0.0.1:5476 kirocrew gateway (KIROCREW_BIND=127.0.0.1)                 │
                          │        └─> 127.0.0.1:8099 crew-broker /_crew/* (runs inside the kirocrew container)   │
                          └──────────────────────────────────────────────────────────────────────────────────────┘
Cognito user pool: self-sign-up -> pre-sign-up Lambda (domain check) -> emailed code -> CONFIRMED
```
Why one namespace: the gateway honours `X-Forwarded-Proto: https` only from a **loopback** peer. With oauth2-proxy on
loopback, the gateway marks its session cookie `Secure`, which mobile browsers need before they send it on the `wss://`
upgrade. It also lets the gateway bind `127.0.0.1` only, so nothing outside the namespace can reach it. The pause
container owns the namespace, so restarting kirocrew (for example a Crew self-update) doesn't strand nginx and
oauth2-proxy in a dead namespace.

### The crew-login broker (`infra/terraform/files/crew-broker.py`)
The gateway has no trusted-header or SSO mode. It only accepts its own signed token, and `kirocrew token` mints one only
for a caller it can prove is the gateway's own user (local secret plus connected-peer check). So the broker runs **inside**
the kirocrew container, started by the host unit `kirazy-broker.service` (`docker exec -i ... < /etc/kirazy/broker.key`).
It has no docker socket and no published port. For `GET /_crew/login` it:
1. requires `X-Kirazy-Broker: <key>`. nginx adds the key only on `/_crew/`. The key reaches the broker on stdin, so
   it is never in argv, env or a file inside the container.
2. requires `X-Forwarded-Email`, set by oauth2-proxy after a verified login (nginx strips any client copy), to be
   exactly `@<allowed_email_domain>`. This is the third domain check.
3. rate-limits (6/min per user, 60/min total), runs `kirocrew token --ttl 8h`, and **redeems the link itself on
   loopback**. It sends the forwarding headers a proxied browser would send: remote, HTTPS, same Host.
4. returns `302 /` with the gateway's own `Set-Cookie` headers (`mc_token_5476`, `mc_refresh_5476`, both
   `Secure; HttpOnly; SameSite=Lax`). If redeeming fails, it falls back to `302 /?token=<link>`.

Step 3 exists because Crew 0.14.1 accepts a link **more than once** within its 5-minute window (observed). If the link
never leaves the instance, it can't be replayed from browser history, a Referer header or the cleartext origin hop.
The broker logs `{event, outcome, user, ts}` to journald (`scripts/aws-crew.sh auth-logs`). It never logs the token or
the cookie.

## Configuration
| Variable / file | Where | Notes |
|---|---|---|
| `allowed_email_domain` | `terraform.tfvars` (gitignored) or repo variable `ALLOWED_EMAIL_DOMAIN` (→ `TF_VAR_allowed_email_domain`) | **No default.** Lowercase domain, exact match, no subdomains. Feeds the Lambda env, SSM `/kirazy/auth/allowed_email_domain`, oauth2-proxy and the broker. |
| `crew_session_ttl` | variable, default `8h` | Crew session minted by the broker. It matches the oauth2-proxy `--cookie-expire`. |
| `oauth2_proxy_image`, `nginx_image`, `pause_image` | variables | Pinned tags. |
| `/kirazy/oauth2/{client_secret,cookie_secret}`, `/kirazy/auth/{origin_secret,broker_key}` | SSM SecureString (free standard tier) | Read at boot into root-only `/etc/kirazy/*`. oauth2-proxy reads a config file (uid 65532, mode 0400). nginx reads its conf (root, 0400). |

Changing the domain doesn't reboot anything. Run `terraform apply`, which updates the Lambda env and the SSM
parameter, then `scripts/aws-crew.sh reload`, which re-runs `/opt/kirazy/auth-up.sh`. Any other `user_data` change makes Terraform **stop/start** the instance
(`user_data_replace_on_change = false`). The script runs on every boot (`cloud_final_modules: scripts-user, always`)
and is idempotent. The EBS volume, the `kirocrew-home` volume (Kiro login, Crew state) and the EIP survive.

## Why the emailed code matters (no auto-verify)
The pre-sign-up Lambda only **rejects** addresses outside the domain. It never sets `autoConfirmUser` or
`autoVerifyEmail`. A domain suffix check proves only that a string ends in `@<domain>`, not that the person signing up
reads that inbox. If the Lambda auto-verified, anyone on the internet could register `ceo@<domain>`, get a verified
account, and sign in as an owner of the Crew. Cognito's emailed code is the proof of ownership, and it is what makes
"anyone at the company can sign up without an admin" safe. oauth2-proxy also refuses unverified emails
(`--insecure-oidc-allow-unverified-email=false`). Changing the email later requires verifying the new address
(`attributes_require_verification_before_update`).

## Managing users (`scripts/crew-users.sh`, emails only as runtime arguments)
Users are not in Terraform. Emails would land in state and in CI plan logs.
```bash
scripts/crew-users.sh add you@example.com          # admin-create; Cognito emails a temporary password (3 days)
scripts/crew-users.sh disable you@example.com      # block + revoke refresh tokens; proxy session ends within 30 min
scripts/crew-users.sh crew-logout                  # end ALL live Crew sessions now (others just log in again)
scripts/crew-users.sh delete you@example.com
scripts/crew-users.sh reset|mfa-reset|enable|admin|unadmin|show <email>;  scripts/crew-users.sh list
```
The `admins` group exists but gates nothing yet. Every verified domain user is admitted (see residual risks).
Cognito's default sender allows about 50 emails/day. That covers sign-up codes and resets for a small team.

## First real login (human, real browser)
1. `terraform -chdir=infra/terraform output -raw login_url` and open it in a private window.
2. Choose **Sign up**, enter your work email and a password (12+ characters, upper, lower, number, symbol), then enter
   the emailed code.
3. You should land in the Crew dashboard. In devtools, `wss://<cf>/api/ws` should show `101` and stay open.
4. Kiro sign-in on the instance is still a one-time admin step: `scripts/aws-crew.sh login` (interactive `kiro-cli
   login` in the container). Until then the dashboard loads, but agents can't run.

## Verification (2026-12-04)
| # | Test | Result |
|---|---|---|
| a | No cookies: `/` → 302 `/_crew/login` → 302 Cognito authorize (PKCE S256, https callback). `/api/sessions`, `/_crew/login`, `/?token=x`, `/ws` → 302 Cognito. Forged `X-Forwarded-Email`/`X-Kirazy-Broker` without a session → 302 Cognito | PASS |
| b | `sign-up` API with SECRET_HASH for a non-domain address | PASS: `UserLambdaValidationException` |
| c | Hosted-UI login (scripted form POST) of a verified test user → `_oauth2_proxy` cookie (Secure, HttpOnly, Lax) → broker `302 /` with `mc_token_5476` + `mc_refresh_5476` (Secure, HttpOnly, Lax) → `/` 200 Crew UI; `/api/health`, `/api/status`, `/api/sessions` 200; `wss:///api/ws` 101, frames received, open for 70 s through CloudFront's 60 s origin timeout | PASS |
| c2 | Allowed-domain sign-up returns `UserConfirmed:false` + code by email; that UNCONFIRMED user can't log in. A verified user from a non-allowed domain (domain switched after creation) gets oauth2-proxy `403` / `AuthFailure unauthorized` | PASS |
| c3 | A logged-in user forging `X-Forwarded-Email` for another domain: the broker sees the real session email | PASS |
| d | `curl http://<eip-dns>/` from the internet: timeout (SG). On the instance without/with a wrong `X-Origin-Verify`: 403. Viewer-sent `X-Origin-Verify` is overwritten by CloudFront. Gateway :5476 and broker :8099 unreachable from the host. Only `kirazy-net` publishes a port. IMDS from the kirocrew container: blocked (hop limit 1) | PASS |
| e | Lookalike sign-ups `evil<domain>`, `<domain>.evil.net`, `sub.<domain>`, `<domain-minus-letter>`, other domains, `x@example.invalid@<domain>`: all rejected. Lambda unit tests: 22 cases | PASS |
| f | The 4 current secrets: 0 hits in `/var/log`, `/var/lib/cloud`, journald, `docker inspect`, `docker logs`, `ps`, `/proc/*/environ`, EC2 console output | PASS (after the fix below) |

Reproduce (c): `scripts/auth-e2e.py "$(terraform -chdir=infra/terraform output -raw url)" <test-email> <pwfile>` with a
throwaway admin-created user. (b)/(e) used `aws cognito-idp sign-up` with a computed `SECRET_HASH`.

Not verified: a real inbox receiving the code and a real browser or phone session (a human does this). The 30-minute
offboarding via `--cookie-refresh` (`disable` → locked out within 30 min). Idle WebSocket beyond 70 s on mobile Safari.

**Secret-leak fix applied during rollout.** The old `set -x` user_data had printed the client and cookie secrets into
`/var/log/kirocrew-boot.log`, `cloud-init-output.log`, journald and the EC2 console. Also, the first per-boot run
re-executed the stale pre-change script (cloud-init keeps old `scripts/part-001`). Both secrets were **rotated twice**:
the Cognito app client was replaced and a new cookie secret generated. The stale script and the old log contents were
removed. The boot script now deletes stale cloud-init scripts itself. Nothing leaked into git.

## Troubleshooting
| Symptom | Check |
|---|---|
| 403 "Forbidden" from nginx on every request | The origin secret differs between CloudFront and the instance (a CloudFront update is still deploying, or the instance has an old `/etc/kirazy/nginx.conf`). Run `scripts/aws-crew.sh reload`. |
| 403 from oauth2-proxy after login | The email isn't `@<allowed_email_domain>` or isn't verified. Check `scripts/crew-users.sh show <email>`. |
| 502 on `/oauth2/callback` | nginx header buffers (the split ~8 KB session cookie). The conf sets 32k buffers. Check `docker logs nginx`. |
| `/_crew/login` 502 "Could not mint" | Gateway down or restarting. Check `scripts/aws-crew.sh status`, then `journalctl -u kirazy-broker`. |
| "Sign-up is limited to @..." | Working as intended. Lambda logs are in `/aws/lambda/kirazy-presignup` (decision only, no emails). |
| Dashboard keeps going back to Cognito | The oauth2-proxy cookie is blocked, or the clock is skewed. Use HTTPS only. |
| Crew "log out" seems not to work | The next visit to `/` mints a new Crew session while the Cognito/proxy session is valid. Sign out fully with `/oauth2/sign_out`. The Cognito hosted-UI session may still sign you back in until it expires. |

## Residual risks (accepted for now)
- **Everyone admitted is the Crew owner and shares one Kiro identity.** Crew 0.14.1 has no roles. Every verified
  domain user can see every session and memory, use every approval mode (including YOLO), and spend the single Kiro
  account's credits. Agents run shell commands in the container (sandboxed). "Anyone at the company can sign up"
  therefore means "anyone at the company is root-equivalent in this Crew". Keep the URL internal. Restrict sign-up
  further (an `admins` group gate in the broker, or admin-create-only) if the audience widens.
- **Kiro subscription terms** for several people using one Kiro sign-in: **not verified**. Check them before sharing
  widely.
- **Cleartext CloudFront→EC2 hop.** Proxy cookies and Crew session cookies cross the internet on HTTP between the edge
  and the EIP. The origin secret stops other distributions from using the origin. It doesn't encrypt anything, and an
  on-path observer could read it. The free fix is **CloudFront VPC origins**: instance in a private subnet, no public
  IP, which also removes the public-IPv4 charge. But egress (kiro-cli, npm, image pulls) then needs NAT (not free) or
  IPv6 plus an egress-only IGW. That is a separate spike. The broker keeping the token link on the instance limits
  what this hop exposes.
- **Attribution** lives only in the broker and oauth2-proxy logs (on the instance). Inside Crew, everyone is one owner.
- **Revocation is coarse.** Disabling a user takes up to 30 min. `crew-logout` logs everyone out. The Cognito refresh
  token lasts 12 h.
- **Self-sign-up email abuse:** Cognito's default sender sends codes only to `@<domain>` addresses (the Lambda rejects
  the rest), and the default 50/day cap bounds it.
- Some Settings writes are refused from the web: Crew treats proxied requests as remote. Admins use SSM.

## Rollback
- **Pause self-sign-up only:** set `admin_create_user_config { allow_admin_create_user_only = true }` and apply (in place).
- **Block all access fast:** `aws cloudfront update-distribution` → `Enabled=false`, or stop the instance.
- **Full revert:** `git revert` the auth-proxy commits and `terraform apply`. Warning: the previous config had
  `user_data_replace_on_change = true`, so that apply **replaces the instance** (Kiro login and workspace are lost;
  push/login again). To keep the instance, revert everything except `user_data_replace_on_change = false`.

## Free tier
Lambda (1M requests/month, always free), Cognito Essentials (10k MAU; TOTP free; SMS MFA and Plus are **not** free and
are not used), CloudWatch Logs (5 GB, 14-day retention), SSM standard parameters, CloudFront custom headers. nginx,
the pause container and oauth2-proxy use about 10 MB RAM together. No new paid service. The existing EIP public IPv4
charge is unchanged.
