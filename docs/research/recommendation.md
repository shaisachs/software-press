# Recommendation: internet research and lightweight browser/admin capabilities

Synthesis of `docs/research/tool-options.md`,
`docs/research/security-evaluation.md`, and
`docs/research/extension-points.md` into a concrete recommendation. This is a
**design/research document only** — nothing here is implemented. Read together
with `docs/architecture.md` for the system context.

> **Recommendation in one line.** Add **opencode's built-in `webfetch`** (with
> `websearch` optional) for internet research, and a **Playwright MCP server**
> for browser/admin tasks, exposed to **new dedicated narrow job types/agents**
> — not to the existing `build` agent. Do **not** adopt OpenClaw or a second
> agent runtime.

---

## 1. Goal and scope

Software Press (`software-press`) is a containerized agentic system that turns
prompts and GitHub issues into code via a single non-interactive opencode worker
(`services/agent`, `node:22-bookworm`, `USER agent`, `CMD python3 -m
app.JobRunner`). The user wants to extend that worker beyond code editing with
two new capabilities:

- **(a) Internet research** — have the agent fetch and reason over web pages.
- **(b) Lightweight administrative/browser tasks** — register a domain, fill out
  a simple form, and similar single-session, low-complexity web workflows.

The binding constraints, from the prior findings, are:

- **Least privilege.** The user's stated concern is *maturity and security* —
  in particular, the instinct that the proposed OpenClaw path "isn't very mature
  and not secure enough." Any addition must not widen the trust boundary beyond
  the container the stack already vets.
- **No second agent runtime.** The existing extension points are: (1) an opencode
  built-in tool, (2) an opencode **agent** or **MCP server** declared in
  `opencode-config.json`, or (3) a **sidecar container** in
  `docker-compose.yaml`. A whole parallel assistant/runtime is out of scope.
- **Self-hosted / no new cloud account.** The stack already runs headless,
  single-container, on DeepSeek + Ollama, with secrets injected from the host
  env. A hosted/SaaS browser (or a new model vendor) is a mismatch unless it is
  an explicit, separate decision.
- **Headless.** There is no display server, no browser, and no human in the loop
  in the container today.

Scope is deliberately *not*: full RPA pipelines, many recurring credential/2FA
workflows, or desktop (non-browser) automation. Those would reopen the tool
choice (Skyvern / computer use), and are called out as fallbacks only.

---

## 2. Tool options and security/maturity comparison

Seven candidates were evaluated (`tool-options.md`); the comparison that matters
for the recommendation is summarized here (figures as of December 2026).

| Candidate | Maturity / maintenance | Security posture | Fit |
| --- | --- | --- | --- |
| **opencode `webfetch` / `websearch`** | First-party, maintained in lockstep with opencode (already pinned in `sp-agent`) | Read-only network egress; URL/query-scoped permission; no creds, state, or script execution | **Best for (a).** Zero new infra; does not cover (b). |
| **Playwright MCP (Microsoft)** | ~40k★, Apache-2.0, Microsoft-maintained, opencode-documented | Not a sandbox, but host/origin allowlists, `--isolated`, secrets redaction, workspace-root-only FS, `--sandbox` | **Best for (b).** Self-hosted, no key, native MCP. |
| **browser-use** | ~123k★, MIT, very active but fast-moving ("pin `==`") | `sensitive_data`/`type_secret`, domain lists; explicitly "guard, not sandbox"; local CDP port unauthenticated | Fallback for anti-bot/CAPTCHA sites; duplicates opencode's loop. |
| **Claude computer use** | First-party Anthropic, maintained | Strong warnings; prompt-injection classifier; VM isolation advised | Weak: vision+desktop, Anthropic-model only, separate loop. |
| **Skyvern** | ~24k★, active, company-backed | Credential vaults + password managers; **AGPL-3.0**; telemetry on | Overkill; parallel RPA platform; license concern. |
| **Stagehand (Browserbase)** | ~26k★, MIT, active | `observe()` keeps credentials out of the model; hosted path = SaaS | Moderate; hosted MCP is SaaS, local path more work than Playwright. |
| **OpenClaw (ex-Clawdbot/Moltbot)** | ~396k★, MIT, foundation-governed, very active (137k commits) | **Not immature, but wrong threat model**: host exec, sandbox off by default, in-process plugins, raw-secret transcripts, `curl | bash` install | None as a component; a peer/alternative to opencode. |

### On the OpenClaw concern specifically

The user's worry that OpenClaw "isn't mature" is **not** supported by the
evidence (`security-evaluation.md` §2–§3): it is one of the best-resourced
open-source AI-assistant projects. The "not secure enough" instinct is *right,
but for the wrong reason*: the risk is not immaturity — it is that OpenClaw is a
whole second assistant runtime whose defaults (host code execution, sandboxing
off, plugins as the trusted computing base, secrets persisted to disk and logged
in transcripts, `curl … | bash` install) are the **opposite** of the
least-privilege, already-vetted-container posture software-press already has.
Its advisory volume is high and clustered around authorization/policy bypasses
exactly where a code-and-credential-moving tool is dangerous
(`security-evaluation.md` §4). It is a *product* decision (replace or sit
alongside opencode), not a component we can declare in `opencode-config.json`.

The opencode-native path wins because it **adds no runtime**: it reuses the
opencode binary already pinned in the image, and it keeps the model, secret
handling, and job orchestration inside the `sp-agent` container we already
trust.

---

## 3. Recommended primary approach

### (a) Internet research — opencode built-in `webfetch` (+ optional `websearch`)

Use opencode's first-party `webfetch` (retrieve a URL as Markdown/text/HTML) and
optionally `websearch` (search via a configured provider). This is read-only,
URL/query-scoped, needs no new container, no key, and no MCP server — the
closest thing to least privilege opencode offers. It is enabled by a
`permission` entry, not by new code.

Because the current config already sets `bash`/`curl` (and, on recent opencode,
`shell`) to `allow`, the agent *can already reach the internet* via raw `curl`.
So `webfetch` does not add attack surface; it gives the model a **structured,
scopeable** way to fetch pages rather than shelling out. The honest caveat
(`security-evaluation.md` §8, `extension-points.md` §8) is that the current
`build` agent already has wide-open permissions — which is precisely why the new
capabilities should live on **dedicated narrow agents**, not on `build`.

### (b) Browser/admin tasks — Playwright MCP as a scoped sidecar

Use **Playwright MCP (Microsoft)** for capability (b). It exposes browser
automation over structured accessibility snapshots (click/type/fill/navigate/
snapshot), does not need a vision model, is self-hosted with no account/key, and
is maintained by the Playwright team. It has the right scoping knobs for a
narrow agent: `--allowed-hosts`/`--allowed-origins`/`--blocked-origins`
(network allow/block), `--isolated` (throwaway profile), `--secrets`/
`--redact-url-params` (redact values from responses), workspace-root-only file
access (unrestricted access off by default), and `--sandbox`.

**Where it runs.** Prefer a **dedicated sandboxed sidecar container**
(`mcr.microsoft.com/playwright/mcp` or `npx @playwright/mcp`, headless
Chromium) registered as a `type: "remote"` MCP server, rather than installing a
browser inside the `sp-agent` image. Rationale:

- It keeps the heavier browser runtime and its deps out of the worker image.
- The sidecar can be further locked down independently of the agent:
  `--cap-drop=ALL`, read-only rootfs, no host `ports`, and a throwaway profile.
- It stays on the internal compose network (like `ollama`), reachable as
  `http://<service>:<port>` from the agent's opencode config.

Running it as a `type: "local"` MCP server *inside* the agent container is an
acceptable smaller-footprint alternative, but it pulls browser deps into the
worker and weakens the isolation argument — so the sidecar is preferred. Either
way, the browser tool must be attached to a **new narrow agent** (no
`bash`/`edit`/`write`), not the `build` agent.

### Justification against maturity/security concerns

- **Maturity**: both chosen pieces are first-party or major-vendor-maintained,
  slow-moving relative to the alternatives, and opencode-documented. They are
  the *least* churn options that still satisfy the requirement (contrast with
  browser-use's "breaks APIs, pin `==`" warning, or OpenClaw's advisory treadmill).
- **Security**: no second agent loop, no new model vendor, no cloud browser, no
  new secret store. The model remains inside the vetted `sp-agent` container;
  browser automation is a *bounded tool surface* behind opencode's per-agent
  permission dial, run in an isolated sidecar. This directly addresses the
  user's least-privilege concern.
- **Effort**: research is config-only; browser work is one sidecar + one MCP
  entry + one strategy, with no change to the worker orchestration loop.

### Fallbacks (explicitly out of primary scope)

- **browser-use** or **Stagehand (hosted)** — only if sites block automation and
  stealth/CAPTCHA/proxies become a real requirement.
- **Skyvern** — only if the requirement grows into many recurring, credentialed
  RPA workflows (revisit the AGPL-3.0 license at that point).
- **computer use** — only for genuine desktop (non-browser) automation.
- **OpenClaw** — a separate *product* decision, never a component of this stack.

---

## 4. How this plugs into software-press

At a high level, this maps cleanly onto the existing job-type / strategy /
opencode-config extension points documented in `extension-points.md`.

### New job types

- Add one (or two) public job `type`s, e.g. **`research`** for (a) and
  **`browserTask`** (or similar) for (b), to the `type` `Literal` in
  `services/api/app/models.py:17` plus their `validate_type_and_fields` branches.
- Implement a **new `JobStrategy` subclass** per type in
  `services/agent/app/JobStrategy.py`, and add a `_build_strategy()` branch in
  `services/agent/app/JobItem.py:42-53`:
  - `agent_name()` returns the new **narrow agent** (`"research"` / `"browser"`)
    instead of `"build"`.
  - `commits_changes()` returns `False` (these jobs do not commit code).
  - `build_prompt()`/`close_item_run()` write the result as an **artifact**
    (e.g. `output.txt` / a Markdown report) rather than pushing a PR.
- No schema change is needed if the new types reuse existing columns
  (`repo`, `prompt`, `model`, `branch`); add a migration only if the type needs
  new persistent fields (e.g. a target URL or credential reference).

### opencode config changes (`services/agent/opencode-config.json`)

- Define the new **agents** with a **narrowed permission set** (e.g. the
  `research` agent gets `webfetch`/`websearch` only; the `browser` agent gets the
  MCP tools only — **no `bash`/`edit`/`write`**), leaving the existing `build`
  agent untouched.
- Add `webfetch` (and optionally `websearch`) to the permissions of the new
  agents; select/configure a search provider if `websearch` is used.
- Declare the **Playwright MCP server** as `type: "remote"` pointing at the
  sidecar's in-cluster URL (`http://<service>:<port>`), or `type: "local"` if the
  in-container route is chosen.
- If any new credential is required (e.g. a search-provider key), reference it in
  `services/agent/opencode-auth.json` via `{env:...}` and inject it from
  `docker-compose.yaml` — never hard-code. This mirrors the existing
  `DEEPSEEK_API_KEY` pattern.

### Infrastructure (`docker-compose.yaml`)

- Add the **Playwright MCP sidecar** service, on the internal network only (no
  host `ports`), with `--isolated`, `--allowed-hosts`, redaction flags, and
  (ideally) `--cap-drop`/read-only rootfs. Add healthcheck/`depends_on` as
  appropriate, mirroring how `ollama` is referenced as `http://ollama:11434`.
- `bootstrap.sh` needs no change unless a new config file path is introduced
  (MCP/agent definitions live in the existing `opencode-config.json`).

No change to `JobItem.run()`'s orchestration is required — the strategy pattern
already abstracts agent selection and post-run behavior.

---

## 5. Open questions and risks needing user decisions

These must be decided before any implementation; they are the load-bearing
choices the recommendation hinges on.

1. **Persistent vs. throwaway browser profile.** Domain registration often
   requires login/2FA that survives a session. Should the sidecar use an
   **ephemeral `--isolated` profile** (cleanest, no retained state) or a
   **persistent `--user-data-dir`** (enables sessions but stores cookies/session
   on disk)? Persistent profiles increase risk and need a retention/rotation
   policy.
2. **How to store domain-registrar credentials.** The recommended path does not
   define a credential store. Options: env-injected (`{env:...}`, matching
   DeepSeek), a Docker secret / host env file, a dedicated vault, or (explicitly
   discouraged) a persistent browser profile holding the login. This decision
   also determines whether credentials ever enter the model's context.
3. **Which MCP server to adopt.** Playwright MCP is recommended, but confirm the
   exact artifact/form: `mcr.microsoft.com/playwright/mcp` vs. `npx
   @playwright/mcp`, local vs. remote, and whether the optional `vision`/`devtools`
   capability groups are wanted. Also confirm whether **browser-use** should be
   kept as a documented fallback for anti-bot sites.
4. **`websearch`: yes or no, and which provider.** `webfetch` needs no key;
   `websearch` may need one and a provider choice. Decide whether search is in
   scope for the first cut or deferred.
5. **SaaS vs. self-hosted.** The recommendation is fully self-hosted. Confirm the
   user accepts that this means no built-in stealth browser / CAPTCHA solving /
   residential proxies (which is what Stagehand-hosted/browser-use-cloud/Skyvern
   Cloud provide) until/unless a fallback is chosen.
6. **Sidecar vs. in-container.** Confirm the dedicated sidecar container is
   acceptable (extra service + image pull) versus running Playwright MCP as a
   `type: "local"` server inside the agent container.
7. **Job type granularity.** One combined type or two separate types
   (`research` vs. `browserTask`)? This affects the API contract, strategy count,
   and how per-agent permissions are split.
8. **Permission model risk (pre-existing).** The `build` agent still has
   `bash`/`curl` `allow`; the new narrow agents mitigate new-surface risk but do
   not harden the existing agent. Decide whether tightening `build` is in scope
   for this effort or a follow-up.
9. **Network egress policy.** There is currently no egress restriction. Decide
   whether to add an allowlist (Playwright `--allowed-hosts`, or a compose-network
   egress proxy) and, if so, how the domain allowlist is maintained.
10. **Output/artifact handling.** Browser sessions and fetched pages can leak
    sensitive content into `output.txt`/artifacts. Decide on redaction
    (`--secrets`/`--redact-url-params`) and whether browser tool responses should
    be persisted at all.

---

### Sources

- opencode tools / MCP: https://opencode.ai/docs/tools/ · https://opencode.ai/docs/mcp-servers/
- Playwright MCP: https://github.com/microsoft/playwright-mcp
- browser-use: https://github.com/browser-use/browser-use
- OpenClaw: https://github.com/openclaw/openclaw

Star/commit/advisory counts, license details, and version specifics are as
observed at the time of research (December 2026) and will drift.
