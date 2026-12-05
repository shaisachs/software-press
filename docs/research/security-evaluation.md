# Security evaluation: OpenClaw vs the opencode-native path

A focused security and maturity review of **OpenClaw** against the two
opencode-native options for adding internet-research and lightweight
browser/admin capabilities to software-press. It addresses the specific worry
that OpenClaw "isn't very mature and not secure enough."

Read together with `docs/research/tool-options.md` (§7 covers OpenClaw's shape;
§1–§6 cover the opencode-native candidates) and
`docs/research/extension-points.md` (where the agent's permission model and
extension points are enumerated). Line/star/commit/advisory figures are as
observed **December 2026** and will drift.

> **TL;DR.** OpenClaw is *not* immature — it is one of the most active,
> best-funded open-source AI-assistant projects (≈396k stars, 137k commits,
> 501(c)(3)-governed, corporate donors). But it is *secure only under a
> specific threat model* — one trusted operator on their own host, with tools
> running on the host and sandboxing off by default — that is a poor match for
> software-press's non-interactive single container. The "not secure enough"
> instinct is directionally right, but for the wrong reason: the risk is not
> immaturity, it is that OpenClaw's whole architecture (a second assistant
> runtime with host-level code execution, in-process plugins, and a large,
> fast-moving advisory surface) is the *opposite* of the least-privilege,
> already-vetted-container approach software-press should take. The
> opencode-native path (built-in `webfetch`/`websearch` + a scoped Playwright
> MCP server) keeps the agent runtime and secret handling inside the
> `sp-agent` container we already trust.

---

## 1. What OpenClaw actually is

OpenClaw is the renamed **Clawdbot / Moltbot** (Peter Steinberger's "space
lobster" personal assistant), now stewarded by the independent **OpenClaw
Foundation** (501(c)(3)), MIT-licensed. It is a **self-hosted personal-assistant
runtime**: a local "Gateway" control plane + Control UI/CLI/TUI + native apps,
which meets you in the chat channels you already use (Discord, WhatsApp,
Telegram, Slack, Teams, iMessage, Signal, and 20+ more) and drives tools,
skills, and plugins. State, memory, and credentials live on your hardware;
models (Claude, Codex, local) are swappable plugins.

It is **a peer/alternative to opencode, not an extension of it.** There is no
meaningful "OpenClaw MCP server" to bolt onto opencode; OpenClaw *consumes*
tools/plugins and would only reach browser automation via a plugin that itself
wraps Playwright/browser-use. So the comparison here is not "add OpenClaw to
opencode" — it is "would we run OpenClaw instead of, or alongside, opencode in
the `sp-agent` container."

---

## 2. Maintenance activity and maturity

| Signal | Value (Dec 2026) | Read |
| --- | --- | --- |
| Stars / forks | ~395.7k / ~83.1k | Extremely high visibility |
| Commits | ~137,277 | Very active |
| Open issues / PRs | 5k+ issues, 4.1k PRs | Large backlog; fast-moving |
| Security & quality alerts | 723 | See §4 |
| License / governance | MIT / OpenClaw Foundation 501(c)(3) | Independent, no paid tier |
| Node.js floor | **24.22.1+ / 26.12.1+ strongly recommended** | Rejects keys from Oct 2026 eMudhra TLS incident |

Verdict: **mature in the sense of active and well-resourced**, not in the sense
of "stable and boring." It moves fast (date-based releases, e.g. `2026.8.x`),
has an enormous surface area (multi-channel, multi-platform, plugins, sandbox
backends, node agents), and ships breaking changes. The repo itself flags the
Node floor not as a nicety but because older runtimes trust TLS certificates
signed with keys compromised in the **October 2026 eMudhra incident** — a
concrete example of how dependent a deployment is on staying current with this
project.

---

## 3. Maintainer trustworthiness

- Originated by **Peter Steinberger** ("Molty"), now developed in the open by the
  **OpenClaw Foundation**, an independent 501(c)(3) that **signs releases**.
- **Governance** explicitly states donors (Amazon, Lobster Computer Company,
  Offline Holdings, OpenAI, Red Hat, University of Michigan) and infrastructure
  sponsors (Blacksmith, Convex, GitHub, NVIDIA, Vercel) fund but do **not own or
  direct** the project; "OpenAI is a donor, not an owner."
- **Security work** is attributed in `SECURITY.md` to maintainers including
  engineers/researchers from **NVIDIA and Tencent**.
- **No paid bug bounty.** The policy says maintainers receive "a high volume of
  AI-generated scanner findings" and prioritize vetted reports with reproducible
  boundary-bypass impact.

Assessment: legitimate, well-resourced, and transparent about its trust model.
"Trustworthiness" of the maintainers is not the primary risk. The primary risk
is *what the tool is designed to do on your behalf* (see §6–§7).

---

## 4. Known CVEs / security advisories

The repo's Security tab shows **723 security/quality items** and a long
paginated list of published GitHub Security Advisories (GHSAs). Representative
recent authored advisories (all from the project's own disclosure process,
published by maintainer `joshavant`):

- **GHSA-pw3x-g8v8-fvj2** (High, Nov 19 2026) — "OpenClaw delegation could skip
  approval for restricted agents."
- **GHSA-3mq7-q27j-mq7q** (High, Sep 11 2026) — "Exec approvals could outlive
  their reviewed working directory."
- **GHSA-9m4p-cqp4-jppq** (High, Sep 11 2026) — "WhatsApp login tool could reach
  non-owner turns."
- **GHSA-v7hh-7676-rg67** (Moderate) — Slack file downloads missing conversation
  authorization.
- **GHSA-vhpg-cq3w-v8p9** (Moderate) — "OpenAI-compatible transport could send
  provider credentials to the wrong endpoint."
- **GHSA-5j57-84cx-r295** (Moderate) — "iOS deep-link logs could expose
  unattended credentials."
- plus several more Moderate findings in the same Sep 11 2026 batch (Discord
  media policy, Prometheus diagnostics `operator.read`, browser-relay auth
  capacity, file-transfer approvals widening durable authority).

What this means for the "not secure enough" question:

1. The advisory **volume** is high — expected for a project this size and this
   fast-moving, but it signals a *continuous* stream of boundary bugs to track.
2. The **severity profile** clusters around authorization/policy bypasses in
   multi-channel, multi-user, and credential-transport surfaces. Most of these
   do **not** apply to a single-operator local deployment — but several
   (credential-to-wrong-endpoint, exec approvals outliving their directory,
   delegation skipping approval) are exactly the kind of bug that matters for
   a tool whose job is to run code and move credentials.
3. The project's own `SECURITY.md` **trust model narrows what it will even
   treat as a vulnerability**: prompt-injection-only chains, malicious plugins
   after a trusted operator installs them, and adversarial users sharing one
   gateway are declared **out of scope**. That is an honest and defensible
   position for a personal assistant, but it means the "security boundary" is
   largely *you* (the operator), not the software.

Net: OpenClaw has real, disclosed, promptly-fixed vulnerabilities at a higher
cadence than software-press wants to absorb for a non-coding side capability.

---

## 5. How it stores and uses credentials/secrets

OpenClaw stores credentials **on disk under `~/.openclaw/` (or
`$OPENCLAW_STATE_DIR/`)**, with the expectation that anything there may contain
secrets:

| Path | Contents |
| --- | --- |
| `openclaw.json` | Gateway/remote tokens, provider settings, allowlists |
| `credentials/**` | Channel creds (e.g. WhatsApp `creds.json`), legacy OAuth |
| `state/openclaw.sqlite` | Pairing/approval state, **MCP OAuth access/refresh tokens**, DCR secrets |
| `agents/<id>/agent/openclaw-agent.sqlite` | **Model auth profiles**, session transcripts |
| `agents/<id>/agent/codex-home/**` | Codex account/config |
| `secrets.json` (optional) | File-backed `SecretRef` provider payload |

- **File permissions** are tightened (`700` dirs, `600` files) and `openclaw doctor`
  will offer to fix them; docs still recommend full-disk encryption and a
  dedicated OS user.
- **Logs and transcripts store raw text including pasted secrets, file
  contents, command output, and `.env` reads.** Redaction
  (`logging.redactPatterns`, `openclaw status --all` masking) is **opt-in** and
  does not alter model context or transcripts.
- A genuinely good control: **workspace `.env` files are blocked from overriding
  provider credentials and `OPENCLAW_*` runtime settings**, so a cloned/attacker-
  supplied workspace cannot substitute its own provider account.

Contrast with the opencode-native path: opencode references secrets indirectly
via `auth.json` using `{env:DEEPSEEK_API_KEY}` and the value is injected by
`docker-compose.yaml` from the host env file — the agent never persists the key
to a transcript-by-default store, and the credential lives in the container
environment (already the vetted `sp-agent` boundary). OpenClaw's model is
"persist everything locally and treat disk as the boundary"; opencode's is
"reference env vars, keep the secret in the container."

---

## 6. Does it execute arbitrary code?

**Yes, by design — that is the product.** OpenClaw's purpose is to run tools,
including:

- `exec` / shell (`system.run`) on the host or a node,
- a browser,
- **Node Code Mode** (`node:vm`) — the docs are explicit that `node:vm` is **not
  a security boundary**; the worker runs with the Gateway process's OS
  privileges, and its "limited globals" are programming constraints, not
  containment,
- **plugins, loaded in-process with the Gateway** and treated as the *trusted
  computing base* — "installing or enabling a plugin grants it the same trust
  level as local code running on that gateway host."

There is a hardened **QuickJS** code-mode executor (WASM guest, memory/exec
limits) and opt-in **sandbox backends** (Docker, Podman, SSH, OpenShell,
Crabbox), plus a `tools.elevated` escape hatch that runs `exec` *outside* the
sandbox. But the defaults are host-first: **`agents.defaults.sandbox.mode` is
`off`** and `tools.exec.host` is `auto` (→ gateway when no sandbox runtime).

The supply chain is also a code-execution surface: the recommended install is
`curl …/install.sh | bash` (or `iwr …/install.ps1 | iex`), and the npm route is
`npm install -g openclaw@latest --allow-scripts=openclaw` — i.e. **install-time
lifecycle scripts run by default**.

---

## 7. Permission model

The core of OpenClaw's security philosophy, stated in its own docs:

- **"One trust boundary per gateway."** It is *not* a multi-tenant,
  adversarial-user boundary. Session identifiers are "routing controls, not
  per-user authorization boundaries." Anyone who passes Gateway auth is a
  trusted operator; multiple mutually-untrusted people sharing one gateway is
  explicitly a non-goal.
- **Exec approvals / allowlists are operator guardrails**, not an authorization
  boundary — they reduce accidental command execution but "are not a complete
  semantic model" of what a runtime may load.
- **Allowlists gate *triggering* and owner-style commands**, not universal
  context redaction (docs admit channel behavior on this is "not fully
  uniform").
- **The model/agent is explicitly *not* a trusted principal** — prompt injection
  is assumed, and security comes from host/config trust, auth, tool policy,
  sandboxing, and approvals.
- **Sandboxing is opt-in**, the Gateway always stays on the host, and the docs
  themselves say the sandbox "is not a perfect security boundary."

This is a coherent, well-documented model for "my assistant on my laptop." It is
**not** a model that maps onto software-press, which is a multi-job,
non-interactive worker where the thing operating tools is an untrusted model
inside a shared container.

---

## 8. Contrast (1): opencode's existing tool/agent mechanism with scoped permissions

The opencode-native path does not add a new runtime. It extends the opencode
binary already pinned and running in the `sp-agent` image:

- **Built-in `webfetch` / `websearch`** are read-only network egress (fetch a
  URL as markdown/text; run a search query), gated by URL/query-scoped
  permissions. No credentials, no state, no script execution — the closest thing
  to least privilege available.
- **Scoped per-agent permissions.** opencode's config can declare a *dedicated
  narrow agent* with a reduced tool set (e.g. `webfetch` + `websearch` only, no
  `edit`/`write`/`bash`), separate from the existing `build` agent. This is the
  key advantage over OpenClaw: least privilege is a *first-class, per-agent*
  dial, not a global "sandbox on/off."
- **Filesystem scope** is already bounded by `external_directory` (only `/tmp`
  outside the workspace) and the container mounts.
- **Secrets** are referenced, not persisted (§5): `{env:...}` in
  `opencode-auth.json`, values injected from `docker-compose.yaml`.

Caveat that must be stated honestly: **in this repo's current config, `bash` is
`allow`**, so the `build` agent can already run arbitrary shell and `curl`
anywhere. opencode-native does not *eliminate* arbitrary code execution — it
*contains and scopes* it inside the already-vetted container and lets us attach
new capabilities to a *narrower* agent. That is the meaningful difference from
OpenClaw, where host execution and in-process plugins are the default posture.

---

## 9. Contrast (2): adding one or more MCP servers to opencode

The other opencode-native option is an **MCP server** — a subprocess or sidecar
declared in `opencode-config.json` (`type: "local"` or `"remote"`):

- The agent runtime **stays inside the vetted `sp-agent` container**; an MCP
  server is an extra process at most a sidecar on the compose network. Secret
  handling, model calls, and job orchestration remain where they are today.
- **Playwright MCP** (Microsoft, the leading browser MCP) gives structured
  browser automation with real scoping knobs: `--isolated` (throwaway profile),
  `--allowed-hosts`/`--allowed-origins`/`--blocked-origins` (network
  allow/block), `--secrets`/`--redact-url-params` (redact values from tool
  output), workspace-root-only file access (unrestricted access off by default),
  and `--sandbox`. No cloud account, no API key, self-hosted.
- Because it runs as an ordinary process, it inherits the container's existing
  isolation and can be further locked down with `--cap-drop`, read-only rootfs,
  and a dedicated narrow agent (per §8).

The difference is structural: OpenClaw is a *second agent loop with its own
Gateway, channels, plugins, and host-exec model*; an MCP server is a *bounded
tool surface* behind opencode's existing permission system.

---

## 10. Concrete risks and mitigations

| Risk | OpenClaw exposure | opencode-native exposure | Mitigation |
| --- | --- | --- | --- |
| Arbitrary code / host takeover by the model | Default: host exec, `node:vm` "not a boundary", in-process plugins | `bash` currently `allow` in `build` agent; scoped away for new agents | Sandbox (opencode: container + `--cap-drop=ALL`, read-only rootfs; OpenClaw: opt-in Docker/Podman/QuickJS), **dedicated narrow agent**, no host mounts |
| Secret leakage | Persisted in `~/.openclaw`, transcripts/logs store raw secrets by default | Referenced via `{env:...}`, not persisted | Env injection from compose; `--secrets`/`--redact-url-params`; OpenClaw `logging.redactPatterns` + tight perms; never hard-code |
| Network egress to untrusted hosts | Host egress by default (needed for channels/providers) | `webfetch` URL-scoped; MCP `--allowed-hosts` | Network allow-lists, keep sidecar on the internal compose network (no host `ports`), SSRF policy |
| Browser profile contamination / session theft | Browser via plugin; docs warn against signing runtime into personal accounts | Playwright MCP profile is local | **Browser profile isolation**: ephemeral/`--isolated` `user-data-dir`, dedicated container user, no personal Apple/Google/password-manager accounts |
| Prompt injection steering the tool | Assumed; boundary is operator config | Same assumption | Treat model as untrusted; approval gates; least privilege; strong modern model tier |
| Supply chain (install scripts, plugins, deps) | `curl \| bash`, npm `--allow-scripts`, in-process plugins, fast-moving deps | Pinned `opencode-ai` + Playwright MCP, both `==`-pinnable | Pin exact versions; review install scripts; allowlist trusted plugin ids; scan deps |
| Telemetry | Daily update check on by default (version/OS/arch/approx. location); feature stats opt-in | None built in | `update.checkOnStart: false` / `OPENCLAW_NO_AUTO_UPDATE=1`; `DO_NOT_TRACK=1` |

---

## 11. Recommendation

For software-press's two new capabilities:

- **Internet research** → opencode built-in `webfetch` (optionally `websearch`).
  Zero new runtime, no key, read-only, URL-scoped. (tool-options.md §1)
- **Browser/admin tasks** → **Playwright MCP** as a scoped sidecar/local MCP
  server, exposed to a **new dedicated narrow agent** (no `bash`/`edit`), with
  `--isolated`, `--allowed-hosts`, and redaction on. (tool-options.md §2,
  extension-points.md §7)

**Do not adopt OpenClaw** for this. The decision is not "is it secure" in the
abstract — under its own one-trusted-operator, self-hosted threat model it is
defensible — but whether its shape fits. It does not:

1. It is a *whole alternative assistant runtime* (Gateway + channels + apps +
   in-process plugins), not a component we can embed or declare in
   `opencode-config.json`.
2. Its defaults (host exec, sandbox off, plugins as trusted code, raw-secret
   transcripts, `curl | bash` install) are the opposite of the least-privilege,
   already-vetted-container posture the rest of the stack already has.
3. Its advisory volume and fast-moving surface add a security-patch treadmill
   for a capability that Playwright MCP covers with a fraction of the exposure.

Treat OpenClaw as a *product* decision (replace/sit-alongside opencode) to be
made explicitly and separately — not as a solution to "register a domain, fill a
simple form."

### Sources

- OpenClaw repo / security policy: https://github.com/openclaw/openclaw · https://github.com/openclaw/openclaw/security
- OpenClaw docs — security: https://docs.openclaw.ai/gateway/security · sandboxing: https://docs.openclaw.ai/gateway/sandboxing · secrets/storage: https://docs.openclaw.ai/gateway/security/secrets-and-storage · telemetry: https://docs.openclaw.ai/gateway/telemetry
- opencode tools/MCP: https://opencode.ai/docs/tools/ · https://opencode.ai/docs/mcp-servers/
- Playwright MCP: https://github.com/microsoft/playwright-mcp

Star/commit/advisory counts, GHSA IDs, and Node/version specifics are as
observed at the time of research (December 2026) and will drift.
