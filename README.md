# kirazygamecreator

Runs a **Kiro Crew** multi-agent setup that builds the first version of
[Category Solitaire](https://github.com/joezen777/categorysolitaire), to compare multi-agent autonomous coding
(tokens, speed, accuracy) with the vibe / steering / spec-driven results in that repo.

- **Local:** Colima + Docker on macOS (`scripts/local-up.sh`).
- **AWS:** Terraform + GitHub Actions, free-tier only, Cognito self-sign-up limited to the company email domain, straight into the Crew dashboard (`infra/terraform`, [docs/auth-proxy.md](docs/auth-proxy.md)).

## Layout
| Path | Purpose |
|---|---|
| `game-spec/TASK.md` | Task Runner spec (verbatim game prompt + deterministic acceptance criteria) |
| `.kiro/steering/` | Steering rules inherited by every session |
| `.kiro/agents/` | product-owner, architect, visual-designer, implementer, qa-verifier, reviewer, qa-player, ops-keeper |
| `.kiro/workflows/` | `pdlc-pipeline` Crew Workflow (see [docs/pipeline.md](docs/pipeline.md)) |
| `local/` | seccomp profile for the container |
| `scripts/` | local up/down, run, metrics |
| `infra/terraform/` | AWS deployment |

## Local quick start
```bash
scripts/local-up.sh                         # starts Colima + kirocrew container, installs agents
docker exec -it kirocrew kiro-cli login     # one-time Kiro sign-in (interactive)
docker exec kirocrew kirocrew token --ttl 2h   # dashboard link -> http://localhost:5476/?token=...
scripts/run-game-task.sh                    # kirocrew run game-spec/TASK.md, with timing
scripts/local-down.sh [--colima]
```

### Sandbox note (Colima / Ubuntu 24.04 VM)
Kiro Crew's inner sandbox needs unprivileged user namespaces. The Colima VM blocks them via
`kernel.apparmor_restrict_unprivileged_userns=1`, so agent command execution is **disabled (fail-closed)** until you choose:
1. (preferred) `colima ssh -- sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0` then recreate the container
   (`docker rm -f kirocrew` + volume `kirocrew-home` removal of `config.json`, or `docker exec kirocrew kirocrew config set agent.sandbox auto`) — resets on VM restart.
2. `docker rm -f kirocrew` and re-run with `-e KIROCREW_ALLOW_UNSANDBOXED=1` (container is the only boundary).
