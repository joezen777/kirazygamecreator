# Access evaluation: letting other people use the AWS-hosted Kiro Crew dashboard

Status: evaluation only. Nothing in `infra/` has been changed. Kiro Crew version inspected: **0.14.1** (the local
`kirocrew` container, package `kiro_crew` under `/usr/local/lib/python3.12/site-packages`). I also read the docs at
kiro.dev/docs/crew (installation, running-24-7, security, configuration) and the KiroCrew GitHub guides
(`docs/guides/remote-and-mobile.md`, `docs/architecture/security-deep-dive.md`).
All emails below are placeholders (`you@example.com`, `teammate@example.com`). The account id placeholder is `123456789012`.

---

## 1. Current state, and why a Cognito user still hits a token wall

```
browser --HTTPS--> CloudFront (*.cloudfront.net) --HTTP:80--> EC2 SG (CloudFront prefix list only)
        --> oauth2-proxy :4180 (Cognito OIDC, PKCE, cookie _oauth2_proxy)
        --> kirocrew gateway :5476 on docker network "kc" (not published; KIROCREW_BIND=0.0.0.0 in the image)
```

oauth2-proxy only decides whether a request may reach the upstream. Once it has, Kiro Crew runs its own
`token_auth_middleware` (`kiro_crew/dashboard/token_auth.py`). Its docstring says "ALL requests require a valid token".
Loopback is not exempt either. The gateway accepts only these credentials:

| Credential | Where it comes from | Lifetime |
|---|---|---|
| `?token=<signed link>` | `kirocrew token [--ttl]`, run **on the gateway host** with the HMAC key `token_signing.key` in the Crew home | The link must be redeemed within `LINK_WINDOW_SECS = 300` (5 min) and is single-use. |
| `mc_token_<port>` cookie | Set when a link is redeemed | Up to 20 h (`--ttl`, default 20h). |
| `mc_refresh_<port>` cookie | Set alongside it, path `/api/auth/refresh` | 30-day sliding window (`MAX_REFRESH_TTL_SECS`), rotate-on-use, reuse detection. |
| `Authorization: Bearer` | `kirocrew token --bearer` | Read only on the Crew API paths under `/v1/`, never for the dashboard UI. |
| SSM invite / tailnet identity | Shared Crew paths (see Option B) | Per invite, revocable. |

A Cognito login only produces oauth2-proxy's own session cookie. oauth2-proxy runs with `--pass-access-token=false`. Even
if it passed the Cognito token, Crew has no OIDC, trusted-header or SSO login for the dashboard. Neither the code nor
the docs mention one. `shared_crew/identity.py` says explicitly: "A request body, query, display name, email or
forwarding header never names a principal."

The result: a teammate signs in to Cognito, reaches the gateway, and gets the "no token" / session-expired page. Today
the only way in is for an admin to open an SSM session, run `docker exec kirocrew kirocrew token`, and send the link,
which the teammate must open within 5 minutes.

What else the gateway sees behind this proxy:
- **Peer address:** every request comes from the oauth2-proxy container's bridge IP. The token's IP pin (`ip:<remote>`)
  is therefore the same for every user, so the pin adds no isolation between users behind the proxy.
- **Forwarding headers:** oauth2-proxy (Go reverse proxy) adds `X-Forwarded-For`, and CloudFront adds its own.
  `origin.is_direct_local_request` treats any request with forwarding headers as remote, so **config-write and
  secret-reveal endpoints refuse it**. This is good for security, but some Settings actions will fail from the web.
  Admins do those over SSM.
- **Scheme:** `X-Forwarded-Proto: https` is honoured only when the immediate peer is loopback. Here the peer is
  the oauth2-proxy container's bridge IP, so the gateway thinks the connection is plain HTTP and sets `mc_token_*`
  **without `Secure`**. The docs warn that mobile browsers then withhold the cookie from the `wss://` upgrade, so the
  dashboard WebSocket returns 403 and the dashboard flaps between online and offline.
- **Host/Origin:** `KIROCREW_CORS_ORIGINS=https://<cf-domain>` is already set. `build_allowed_hosts` derives the Host
  allowlist from the allowed origins, so the CloudFront Host and Origin pass. oauth2-proxy passes the Host header by
  default.

### Shared Crew facts that drive the design (from the code)
- **Single owner, no roles.** `shared_crew/teammate_access.py` says every admitted teammate "acts as the Crew owner
  everywhere except the Terminal". They can use bots, every approval mode including Trust and YOLO, apps, settings and
  updates. Only these stay with the owner: the terminal, managing invites/access, credential and token routes,
  shutdown, and the config keys that open listeners. The docs say the same: "there are no roles or per-session access
  controls in this release". Every person "can see every session and Crew memory". **A viewer role cannot be built on
  Crew today.**
- Anyone who holds a plain dashboard token (Option A) is not even a "teammate". They are the owner.
  `KIROCREW_OWNER_ID` is the single-owner lock for chat channels (Slack/Teams/Telegram/Webex) and does not apply to the
  dashboard.
- Shared Crew is a **Feature Preview** (`shared_crew.preview`, turned on from the dashboard by the owner). Its native
  remote paths are Tailscale and an **AWS SSM Link**: `dashboard.shared_crew.ssm=true`, `ssm_port` default 5477, bound
  on `127.0.0.1`, admitted only by a per-person invite `?ssm_invite=<id>.<secret>`, revocable, and never treated as
  the owner.
- `dashboard.entry_port` (an entry gate for reverse proxies) serves **only the Crew API with a Bearer token**, never
  the dashboard UI, and refuses owner routes. It is not a fix for browser users.

---

## 2. Gaps

| # | Gap | Today | Impact |
|---|---|---|---|
| G1 | **Token injection** | Nothing mints a Crew link for a Cognito user | Nobody but an SSM admin can get in |
| G2 | **WebSocket path** | CloudFront supports WebSocket with Managed-AllViewer. oauth2-proxy v7 proxies WebSocket. `origin_read_timeout = 60` | Probably works on desktop. Insecure cookie (no `Secure`) breaks `wss://` on mobile. An idle socket can drop after 60 s unless Crew heartbeats (it has `ws_heartbeat.py`). Needs testing (T7). |
| G3 | **Cookie/CORS/dashboard.url** | `KIROCREW_CORS_ORIGINS` set, `dashboard.url` unset | Chat/notification links point at `localhost:5476`. Setting `dashboard.url=https://<cf-domain>` also derives the port and bind from the URL. Verify it does not try to bind :443 before relying on it, otherwise keep CORS_ORIGINS only. |
| G4 | **Onboarding** | Users come from `var.users` / repo variable `TF_USERS_JSON` | Every onboarding needs a Terraform apply. **Emails land in Terraform state and in the plan output of CI logs**, and GitHub *variables* are not masked. This conflicts with the AGENTS.md "no emails in logs" rule. |
| G5 | **Offboarding** | Disabling a Cognito user does not end live sessions | oauth2-proxy's cookie lasts **168 h by default**, and `--cookie-refresh` is unset, so it never re-checks Cognito. The Crew refresh cookie lasts 30 days. A removed user can keep access for up to 7 days. |
| G6 | **Groups/roles** | No Cognito groups. `--email-domain='*'` admits every pool user | Admin and viewer cannot be told apart. Crew has no viewer role, so "viewer" can only mean "not admitted". |
| G7 | **MFA** | `mfa_configuration` unset (OFF) | Password-only access to what amounts to a remote code-execution console |
| G8 | **Password policy** | 12 characters, upper/lower/number, symbols off. Temporary password valid 7 days (default) | Acceptable. Turn symbols on and shorten temporary-password validity to 3 days. |
| G9 | **Session lifetime** | Cognito defaults (1 h ID/access, 30 d refresh), oauth2-proxy 7 d, Crew cookie 20 h plus 30 d refresh | Too long for a shared owner console |
| G10 | **Audit trail** | Crew audit sees one anonymous owner (`ip:<proxy-ip>`). oauth2-proxy logs go to `docker logs` only. Cognito has no sign-in log export | You cannot answer who ran a given agent task |
| G11 | **Shared Kiro identity** | One `kiro-cli login` on the box | All credits and quota burn on one Kiro account. `kirocrew usage` breaks spend down by day/model/agent/channel/session, not by person. One heavy user can exhaust the month for everyone. Seat-sharing may conflict with Kiro subscription terms (check them; I did not verify). It also makes the metrics comparison in AGENTS.md noisy. |
| G12 | **Origin hop in cleartext** | `origin_protocol_policy = "http-only"` to the EIP's public DNS | oauth2-proxy cookies and Crew `?token=` links cross the public internet unencrypted between the CloudFront edge and EC2. The SG limits *who can connect*, not who can read the traffic. |
| G13 | **Origin bypass** | SG allows the CloudFront prefix list, which includes **other customers' distributions** | Anyone can create their own CloudFront distribution that points at the EIP and reach oauth2-proxy. The Cognito gate still holds, but there is no origin-verify secret. |
| G14 | **Secrets handling** | `user_data` runs with `set -x` and is tee'd to `/var/log/kirocrew-boot.log`. `--client-secret="$CLIENT_SECRET"` and `--cookie-secret` are passed on the command line | **The expanded client secret and cookie secret are written to the boot log, to cloud-init output, probably to the EC2 console output, and to `docker inspect` / `ps`.** Both secrets are also in Terraform state (S3, encrypted, but readable by the deploy role). |
| G15 | **Agent reach** | Every admitted user is the owner and can make agents run shell commands (sandboxed) | Crew is sandboxed, but the instance role can read the two SSM secrets. Confirm the IMDS hop limit is 1 (set it explicitly) so containers cannot get role credentials. |
| G16 | **SSM admin access** | Admins use `AmazonSSMManagedInstanceCore` on the instance plus their own IAM | There is no scoped admin policy, no session logging, and nothing restricts which document or port admins can forward |
| G17 | **Capacity** | t3.micro, 1 GB RAM | Two or three concurrent sessions plus the embedding model will swap heavily. Set the Shared Crew admission limits (`principal_concurrency`, `crew_concurrency`). |

---

## 3. Design options (all AWS free tier unless flagged)

### Option A: Cognito as the real gate, plus a "crew-login" token broker (recommended for business users)
How it works: oauth2-proxy routes `/_crew/login` to a tiny broker sidecar and everything else to the gateway. When a
user signs in, the broker checks the identity headers oauth2-proxy set (`X-Auth-Request-Email`, `X-Auth-Request-Groups`),
mints a short link (`kirocrew token --ttl 8h`) using the same image and the same `kirocrew-home` volume, and redirects
to `https://<cf-domain>/?token=...`. The gateway sets its cookie, and the user is in.
- Pros: ordinary browser UX (email + password + TOTP). Cognito groups decide who may mint. Offboarding is a Cognito
  disable plus a short oauth2-proxy cookie. Everything is free: Cognito Lite tier up to 10k MAU, TOTP MFA free, no new
  AWS service.
- Cons: every user is the **owner**. There is no per-person attribution inside Crew, so attribution comes only from
  broker and oauth2-proxy logs. You must trust the broker: anyone who can reach `/_crew/login` past oauth2-proxy gets
  owner access. Revoking one person's live Crew cookie means `kirocrew logout`, which logs **everyone** out. The broker
  needs read access to `token_signing.key` (mount the volume read-only, and verify that `kirocrew token` does not need
  to write; see the open questions).

### Option B: Native Shared Crew over the AWS SSM Link (best for engineers/admins)
How it works: turn on the Shared Crew preview and `dashboard.shared_crew.ssm=true` (port 5477). Create a custom
Session document `Kiro-Crew-Shared-Crew-5477` that pins `portNumber`. Give each teammate an IAM identity (IAM Identity
Center is free) that may call `ssm:StartSession` only on that instance and that document. The owner issues a per-person
invite from the People tab. The teammate runs `aws ssm start-session ... --document-name Kiro-Crew-Shared-Crew-5477`
and opens `http://localhost:5477/?ssm_invite=<id>.<secret>`.
- Pros: built into Crew. Each person has their own principal (`ssm_invite` provenance), so attribution works. Revocation
  is per person, and open WebSockets are closed within `REVERIFY_SECS`. Teammates are never the owner and are kept out
  of the terminal and credential routes. Fair admission limits each person's share of the Crew. Nothing is published.
  CloudTrail logs StartSession. Session Manager is free.
- Cons: every user needs AWS credentials, the AWS CLI and the session-manager-plugin, which is poor UX for business
  users. It is a Feature Preview. It needs **`--network host`** for the kirocrew container (or the listener on the
  host's loopback), because the SSM listener binds the *container's* 127.0.0.1 and a Session Manager port forward lands
  on the *host's* loopback. Teammates still get owner-equivalent rights apart from the terminal.

### Option C (rejected): Tailscale `serve` + `dashboard.tailscale.trust_identity` / ALB `authenticate-oidc`
- Tailscale gives the best native identity (daemon `whois` plus `allowed_logins`), but it is **not AWS**. Its free
  personal plan has user limits, so this is outside the "AWS free tier only" constraint.
- An ALB with Cognito auth is **not free** outside the legacy 12-month free tier (about $16/month or more), and it still
  does not produce a Crew token. Rejected.

### Recommendation
**Use Option A for business users now, and add Option B for engineers once Shared Crew leaves preview.** Fix G5, G7,
G12–G14 in the same change. State the limitation plainly to stakeholders: everyone admitted is effectively an
**admin of the Crew and of one shared Kiro account**. A "viewer" means "not in the `crew-users` group". Keep the group
small and trusted until Crew ships roles.

---

## 4. Concrete change list (describe only; do not apply while the other deploy is running)

**infra/terraform/cognito.tf**
```hcl
resource "aws_cognito_user_pool" "this" {
  # ...existing...
  mfa_configuration = "ON"                    # TOTP; free. SMS MFA is NOT free (SNS charges), so don't enable sms_configuration
  software_token_mfa_configuration { enabled = true }
  deletion_protection = "ACTIVE"
  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 3
  }
  # keep the Lite feature plan (default); Plus/advanced security is NOT free
}
resource "aws_cognito_user_group" "crew" {
  for_each     = toset(["crew-admins", "crew-users"])
  name         = each.key
  user_pool_id = aws_cognito_user_pool.this.id
}

resource "aws_cognito_user_pool_client" "proxy" {
  # ...existing...
  id_token_validity      = 60      # minutes
  access_token_validity  = 60
  refresh_token_validity = 12      # hours
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }
  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
}
```
- **Remove `aws_cognito_user.u` and `var.users`** (and `TF_USERS_JSON`, `TF_VAR_users` in `.github/workflows/terraform.yml`).
  Manage users with the CLI runbook in section 6, so emails never appear in state, plans or CI logs. To keep one
  bootstrap admin in Terraform, pass it as a GitHub *secret*, not a variable.

**infra/terraform/user_data.sh.tftpl** (secrets and proxy hardening)
```bash
set -euo pipefail          # drop -x (it prints the expanded secrets into the boot log / console output)
install -d -m 700 /etc/kirazy
{ echo "OAUTH2_PROXY_CLIENT_SECRET=$(aws ssm get-parameter ... client_secret ...)";
  echo "OAUTH2_PROXY_COOKIE_SECRET=$(aws ssm get-parameter ... cookie_secret ...)"; } > /etc/kirazy/oauth2.env
chmod 600 /etc/kirazy/oauth2.env

docker run -d --name oauth2-proxy ... --env-file /etc/kirazy/oauth2.env \
  --provider=oidc --oidc-issuer-url=${issuer} --client-id=${client_id} \
  --oidc-groups-claim=cognito:groups --allowed-group=crew-users --allowed-group=crew-admins \
  --scope="openid email profile" --cookie-expire=8h --cookie-refresh=30m --cookie-samesite=lax \
  --set-xauthrequest=true --pass-host-header=true \
  --upstream=http://kirocrew:5476/ --upstream=http://crew-broker:8080/_crew/ \
  --request-logging=true --auth-logging=true \
  --log-driver awslogs --log-opt awslogs-group=/kirazy/oauth2-proxy --log-opt awslogs-region=${region}
```
- Remove the secret values from the command line (G14). `--cookie-refresh` re-checks Cognito every 30 min, so a
  disabled user is locked out within about 30 min (G5). The group allowlist covers G6. Request/auth logs in CloudWatch
  Logs cover G10 (free tier: 5 GB ingest/storage). Set a 30-day retention.
- The Cognito groups claim comes in the ID token, which oauth2-proxy reads. Confirm with `--show-debug-on-error` during
  the test.
- To fix the insecure-cookie problem (G2), try running oauth2-proxy in the gateway's network namespace
  (`--network container:kirocrew`, upstream `http://127.0.0.1:5476`). The peer is then loopback and `X-Forwarded-Proto:
  https` is honoured. Verify it does not make requests look "direct local": they still carry `X-Forwarded-For`, so they
  stay remote, which is the desired result.
- Broker sidecar (Option A). The same `${image}` runs a short Python handler (put it in `scripts/crew-broker.py`,
  copied by user_data). It mounts `kirocrew-home:/home/kirocrew:ro`, listens on `kc:8080`, and works like this:
  ```python
  # GET /_crew/login: only reachable through oauth2-proxy (no published port)
  email  = h.headers.get("X-Auth-Request-Email", "")
  groups = h.headers.get("X-Auth-Request-Groups", "").split(",")
  if not email or not ({"crew-users", "crew-admins"} & set(groups)): return 403
  link = subprocess.run(["kirocrew", "token", "--ttl", "8h"], capture_output=True, text=True).stdout
  tok  = parse_qs(urlparse(link.split()[-1]).query)["token"][0]     # never log tok
  log.info("crew-login user=%s groups=%s", email, groups)          # audit: who minted, when
  return 302, f"https://{CF_DOMAIN}/?token={quote(tok)}", "Cache-Control: no-store"
  ```
  Match the Crew cookie TTL (8h) to `--cookie-expire`. Tell users to bookmark `https://<cf-domain>/_crew/login`.
- Gateway env: keep `KIROCREW_CORS_ORIGINS=https://${cf_domain}`. Test `dashboard.url` separately (G3). Pin the image
  tag instead of `:stable`, so an update cannot silently change the auth model.

**infra/terraform/cloudfront.tf** (G12, G13)
- Add an origin-verify secret header (stored in SSM, rotated):
  an `origin { custom_header { ... } }` block with `name = "X-Origin-Verify"` and `value = random_password.origin.result`. Enforce it at the
  origin. oauth2-proxy cannot check arbitrary headers, so put a 10-line Caddy or nginx container in front of it, or have
  the broker pattern check it. Caddy is lighter: `@bad not header X-Origin-Verify {env.ORIGIN_SECRET}` then `respond @bad 403`.
- Cleartext origin hop: the free, proper fix is **CloudFront VPC origins** (no extra charge). They need the instance in
  a private subnet without a public IP. NAT Gateway is NOT free, so egress for `kiro-cli` and package installs needs
  IPv6 plus an egress-only internet gateway (free) wherever endpoints support IPv6. Treat this as a separate spike. Until
  then, record G12 as an accepted residual risk. The Crew link is single-use within 5 min, which limits replay.
- Add `/_crew/*` as an ordered cache behavior with CachingDisabled (the default already is) so the 302 is never cached.

**infra/terraform/instance.tf**
- `metadata_options { http_tokens = "required"  http_put_response_hop_limit = 1 }` (G15).
- Optionally a separate IAM policy document for admins (not attached here) that allows `ssm:StartSession` on
  `arn:aws:ec2:<region>:123456789012:instance/<id>` with the documents `AWS-StartInteractiveCommand` and
  `Kiro-Crew-Shared-Crew-5477`, plus `ssm:TerminateSession` on `${aws:username}-*` (G16). Put it in `infra/iam/` as a
  templated JSON with `<ACCOUNT>`, following the existing pattern.
- Option B: `aws_ssm_document` "Kiro-Crew-Shared-Crew-5477" (type Session, `AWS-StartPortForwardingSession` content
  with `portNumber` fixed at `5477`), and `--network host` for the kirocrew container with `KIROCREW_BIND=127.0.0.1`.
  oauth2-proxy then upstreams to `127.0.0.1:5476` and must also use host networking.
- Session Manager logging to CloudWatch Logs (free tier) through the account's `SSM-SessionManagerRunShell` preferences
  document.

**infra/terraform/outputs.tf**: add `login_url = "https://<cf>/_crew/login"`.

**scripts/**
- `scripts/cognito-user.sh add|reset|disable|remove|list <email> [group]`: a wrapper around the runbook commands below.
  Read the pool id from `terraform output -raw user_pool_id` and never echo it into committed files.
- Extend `scripts/check-secrets.sh` if needed. It already scans for emails and account ids.

**Free-tier check for these changes:** Cognito Lite with TOTP MFA and groups (free to 10k MAU); CloudWatch Logs (5 GB
free); SSM documents and Session Manager (free); CloudFront custom headers and VPC origins (no extra charge); IAM
Identity Center (free). **Not free, avoid:** Cognito Plus/threat protection, SMS MFA, ALB, NAT Gateway, AWS WAF.

---

## 5. Test plan

Preconditions: changes applied to a test stack. Two Cognito users: `you@example.com` (crew-admins) and
`teammate@example.com` (crew-users). A third, `outsider@example.com`, is in the pool with no group. Use private browser
windows. The URL is `terraform output -raw url`.

| ID | Test | Expected |
|---|---|---|
| T1 | `curl -sI https://<cf>/` with no cookies | `302` to `https://<cognito-domain>/oauth2/authorize...` |
| T2 | `curl -s -o /dev/null -w '%{http_code}' https://<cf>/api/sessions` with no cookies | `302` or `401`, never `200` |
| T3 | `curl http://<eip-public-dns>/` from a laptop | Connection times out (SG). Also test with your own CloudFront distribution pointing at the EIP, which should get `403` once the origin-verify header is in place |
| T4 | **Second user logs in**: teammate opens `/_crew/login`, sets a permanent password, enrolls TOTP, then is sent to `/?token=…` and lands on the dashboard | Dashboard loads, WebSocket shows connected (devtools: `wss://<cf>/...` returns 101), a chat can be started |
| T5 | The `outsider` (no group) completes Cognito login | oauth2-proxy `403`, and the broker is never called (check the broker log) |
| T6 | Replay: copy the `?token=` URL from T4 and open it in another browser after 5 minutes | Refused (single-use and 5-minute window) |
| T7 | WebSocket stability: leave the dashboard idle 10 min on desktop and on mobile Safari | Stays connected (catches the insecure-cookie problem and the 60 s origin timeout) |
| T8 | Offboard: `admin-disable-user` teammate while their session is open | Next request after `--cookie-refresh` (at most 30 min) redirects to Cognito and login fails. Then run `docker exec kirocrew kirocrew logout` and the open Crew session is refused immediately |
| T9 | Audit: `aws logs filter-log-events --log-group-name /kirazy/oauth2-proxy --filter-pattern teammate` | Shows the login and `crew-login user=teammate@...` |
| T10 | Secrets: on the instance, `sudo grep -c "$(sudo cat /etc/kirazy/oauth2.env \| cut -d= -f2)" /var/log/kirocrew-boot.log /var/log/cloud-init-output.log`, and `docker inspect oauth2-proxy \| grep -i secret` | Zero matches in the logs. Secrets appear only as env (acceptable) or not at all |
| T11 | IMDS from a container: `docker exec kirocrew curl -s -m 3 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60'` | Times out (hop limit 1) |
| T12 | Settings write from the web: try changing a config value as the teammate | Refused (remote request). This is expected and documented |

Record the results in this file or in the PR (pass/fail, date, Crew version).

---

## 6. User onboarding runbook (admins, via AWS CLI)

Set once per shell. Never paste real values into committed files.
```bash
export AWS_PROFILE=<admin-profile> AWS_REGION=us-east-1
POOL=$(terraform -chdir=infra/terraform output -raw user_pool_id)
URL=$(terraform -chdir=infra/terraform output -raw url)
```

**Add a user** (Cognito emails a temporary password, valid 3 days):
```bash
aws cognito-idp admin-create-user --user-pool-id "$POOL" --username you@example.com \
  --user-attributes Name=email,Value=you@example.com Name=email_verified,Value=true Name=name,Value="Your Name" \
  --desired-delivery-mediums EMAIL
aws cognito-idp admin-add-user-to-group --user-pool-id "$POOL" --username you@example.com --group-name crew-users
```
Tell the user to open `$URL/_crew/login`, sign in with the temporary password, set a new one, and enroll an
authenticator app (TOTP). Remind them that they will have full owner rights in the Crew, and that every chat spends the
shared Kiro account's credits.
Note: Cognito's built-in email sender is free but limited to about 50 emails/day. That is fine for this team size.

**Reset a password** (user forgot it, or lost the TOTP device):
```bash
aws cognito-idp admin-reset-user-password --user-pool-id "$POOL" --username you@example.com     # emails a code
# or set a new temporary one and share it out-of-band:
aws cognito-idp admin-set-user-password --user-pool-id "$POOL" --username you@example.com \
  --password '<temp-password>' --no-permanent
# lost authenticator: clear MFA so they re-enroll on next login
aws cognito-idp admin-set-user-mfa-preference --user-pool-id "$POOL" --username you@example.com \
  --software-token-mfa-settings Enabled=false,PreferredMfa=false
```

**Remove a user** (do all of these steps in order):
```bash
aws cognito-idp admin-disable-user       --user-pool-id "$POOL" --username you@example.com   # blocks new logins/refresh
aws cognito-idp admin-user-global-sign-out --user-pool-id "$POOL" --username you@example.com # revokes Cognito refresh tokens
# end any live Crew session (logs EVERYONE out of the Crew; others just re-open /_crew/login):
aws ssm start-session --target <instance_id>      # then: sudo docker exec kirocrew kirocrew logout
# later, once audit retention needs are met:
aws cognito-idp admin-delete-user        --user-pool-id "$POOL" --username you@example.com
```
For Option B users, also revoke their invite in the dashboard (People, then Invites) and remove their IAM Identity Center
assignment.

**Promote or demote**: `admin-add-user-to-group` / `admin-remove-user-from-group` with `--group-name crew-admins`.
The change takes effect at the next oauth2-proxy refresh (at most 30 min).

**List**: `aws cognito-idp list-users-in-group --user-pool-id "$POOL" --group-name crew-users --query 'Users[].Username'`.
Don't paste the output into issues or commits, because it contains emails.

---

## Open questions to verify before building
1. Does `kirocrew token` run from a second container with the home volume mounted read-only? It may need to write
   nonce or consumption state. If it does, mount read-write, or run the broker as a process inside the kirocrew
   container using the custom `local/Dockerfile` image.
2. Does `dashboard.url=https://<cf-domain>` change the bind port? (G3)
3. Does the token's IP pin break when oauth2-proxy's container IP changes after a restart? (Users would need to log in
   again. That is acceptable.)
4. What do the Kiro subscription terms say about several people using one Kiro sign-in? (G11)
