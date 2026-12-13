# Hermes Agent: review and isolated setup

Status: **reviewed, not approved.** No council decision recorded. This doc
is the written review SECURITY.md asks for before a new third-party
dependency, plus a setup that keeps Hermes outside every Psyndica blast zone.
Running it is Sun's call.

Reviewed: `NousResearch/hermes-agent` main at `0b5cb5d` (2026-12-13), and
`install.sh` (sha256 `c73dad4d…93214`, 1,320 lines). The latest release tag
seen was `v2026.9.24`. The review was read-only: nothing was installed or
executed.

## What it is

An autonomous agent: it runs shell commands, reads and writes files, drives
a browser, runs scheduled jobs, loads plugins and skills, and can connect to
chat gateways (Slack, Teams, Telegram and others). MIT licence, Nous
Research. It is large (about 31,000 files, 335 locked Python packages) and
under daily development.

## Findings

| # | Finding | Risk | Mitigation in the setup below |
|---|---|---|---|
| 1 | **Its own SECURITY.md says the OS is the only real boundary.** The approval gate, redaction and skill scanner are "heuristics, not boundaries". The default terminal backend runs commands **directly on the host**. | High if run on any machine with keys or repo access | Dedicated VPS; run inside its Docker image (their "whole-process wrapping") |
| 2 | **Plugins auto-update by default** (`plugins.auto_apply`, checked every 24 h). Unreviewed code reaches the box without a human step. | High | Set `plugins.auto_apply: false`; install no third-party plugins or skills without reading their code |
| 3 | Skills and plugins run **inside the agent process** with full access to its credentials, including the model API key. | Medium | Model key is scoped to Workers AI only, so a leak costs inference money, not funds or code |
| 4 | Default `docker-compose.yml` uses `network_mode: host`. | Medium | Remove it; use a bridge network |
| 5 | Calls home to Nous hosts: `inference-api`, `portal`, `welcome-api` (anonymous auth), `hermes-assets`. | Low–medium (metadata) | Use the `custom` provider so model traffic goes to Cloudflare, not Nous; firewall egress if you want to be strict |
| 6 | OTLP telemetry export is **off** unless you configure an endpoint. | Low | Leave it off |
| 7 | Supply chain: exact version pins, a locked dependency tree, and a SHA-256-checked `uv` download. Better than most. | Positive | Still pin a release tag, never `main` |
| 8 | The dashboard stores API keys and binds to 127.0.0.1. | Medium if exposed | Never expose it; reach it over an SSH tunnel only |
| 9 | No built-in Workers AI provider, but any OpenAI-compatible endpoint works through the `custom` provider. | n/a | See config below |

**Strongest objection (Moon):** an autonomous agent that reads the web is a
standing prompt-injection target. Hermes says so itself. Any job it does
should be one you could also do by hand. Its output is input to a human
decision, never a decision.

## Hard boundaries (non-negotiable)

Hermes is **Tier 3, Infrastructure, on its own host.** The host must never
hold, and Hermes must never be given:

- wallet keys, seeds, xpubs of the reserve, or swarm/exchange API keys;
- GitHub credentials for `psyndica_treasury`, or any git push access;
- a Cloudflare login, or any token beyond the Workers AI scope below;
- the collector secret, `ORACLE_TOKEN`, or SSH keys to the sats node VPS
  (docs/VPS_NODE.md). It is a different machine and the two never trust
  each other;
- seat keys or anything under `governance/`.

Kill switch: revoke the Workers AI token in the Cloudflare dashboard, then
`docker compose down`. Either one alone stops it.

## Setup on an isolated VPS

You run all of this yourself. Claude does not run it.

1. **New, empty VPS.** It must not be the sats node. Make a non-root user,
   allow SSH key login only, and turn off agent forwarding
   (`ForwardAgent no`).
2. **Install Docker** from the distro or Docker's official repository.
3. **Scoped model token.** In the Cloudflare dashboard, on the Psyndica
   account, create an API token whose only permission is Workers AI. Add a
   Workers AI usage alert. Store the token in your password manager.
4. **Get a pinned release.** Clone the repo and check out a release tag that
   is at least two weeks old. Don't pipe the installer into bash.
   ```bash
   git clone https://github.com/NousResearch/hermes-agent.git && cd hermes-agent
   ```
   ```bash
   git checkout v2026.9.24
   ```
5. **Harden the compose file.** Delete `network_mode: host`. Leave
   `API_SERVER_HOST` and every gateway block commented out.
6. **Config** (`~/.hermes/config.yaml`):
   ```yaml
   model:
     provider: "custom"
     base_url: "https://api.cloudflare.com/client/v4/accounts/a7af458288e323f4df46109c929a2541/ai/v1"
     default: "@cf/openai/gpt-oss-120b"
   plugins:
     auto_apply: false
   ```
   Put the token in `~/.hermes/.env` (mode 600) as `OPENAI_API_KEY=…`,
   which is the variable Hermes reads for a custom OpenAI-compatible
   endpoint. It must never go in the config file or this repo.
7. **Start it** inside its container:
   ```bash
   HERMES_UID=$(id -u) HERMES_GID=$(id -g) docker compose up -d
   ```
8. **First session:** ask it something harmless, then check the Workers AI
   usage graph to confirm traffic goes to Cloudflare. Report to Sun and
   stop. Gateways, plugins and cron jobs each need their own decision
   later.

## Updating

Updates are manual and use the same review: read the release notes, diff
the new tag against the current one with extra attention to
`terminal_backends/`, `pm/`, `hermes_cli/plugins_*` and `SECURITY.md`, then
check out the new tag and rebuild. Never enable auto-apply.
