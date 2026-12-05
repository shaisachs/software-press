# Tool options: extending the agent beyond coding

Research notes on candidate tools/approaches for giving the software-press
agent two new capabilities: **(a) internet research** and **(b) lightweight
administrative/browser tasks** (register a domain, fill out a simple form).
Read together with `docs/architecture.md` and
`docs/research/extension-points.md`.

The agent runs **opencode** inside a single headless Docker container
(`services/agent`, `node:22-bookworm`, `USER agent`, `CMD python3 -m
app.JobRunner`). It is non-interactive: the worker block-pops jobs off Redis and
invokes `opencode run --agent <agent> "<prompt>"` in a repo workspace. Any
candidate must therefore fit one of the extension points documented in
`extension-points.md`: (1) an opencode built-in tool, (2) an opencode **agent**
or **MCP server** declared in `opencode-config.json`, or (3) a **sidecar
container** wired into `docker-compose.yaml`. There is no display server, no
browser, and no human in the loop in the container today.

> **Version note on opencode's tool names.** `services/agent/opencode-config.json`
> declares permissions for `bash`, `curl`, `read`, `grep`, `glob`, `edit` under a
> `permission` object. Current opencode (V2) docs describe a single `shell` tool
> (replacing the older `bash`/`curl` split) plus built-in `webfetch`, `websearch`,
> and a desktop-app-only `browser` namespace, and use a `permissions` array. If the
> agent is upgraded to a recent opencode, that config block should be revisited;
> the `bash`/`curl` keys may no longer map to the tools they are meant to allow.

---

## 1. opencode built-in `webfetch` / `websearch` (and `curl` via shell)

**What it does.** opencode ships web access as first-party tools rather than
something you bolt on. `webfetch` retrieves a single HTTP(S) URL and returns it
as Markdown, text, or HTML (no binary downloads, up to 120 s timeout).
`websearch` runs a query against a configured search integration. General
purpose `curl` falls under the shell tool: because the agent config sets `bash`
(and in current opencode `shell`) to `allow`, the agent can already `curl`
arbitrary URLs today.

**How it is hosted/run.** Nothing to install or run — these are built into the
opencode binary already present in the `sp-agent` image. `webfetch` is gated by
a `webfetch` permission keyed on the requested URL; `websearch` is gated by a
`websearch` permission keyed on the query and requires a search provider to be
selected/configured (opencode supports multiple providers, rate limits, and
disabling the tool).

**Maturity/maintenance.** First-party, maintained in lockstep with opencode
itself (the agent already pins `opencode-ai` via npm). No additional dependency
to patch.

**Security posture.** `webfetch` is read-only network egress and is the closest
thing to a "least privilege" web capability opencode offers — no credentials, no
state, no script execution. `websearch` may require an API key for some search
providers (would follow the existing `{env:...}` pattern in
`opencode-auth.json`). The catch is that `shell`/`bash` is already `allow`, so
the agent can reach the internet regardless; these tools do not add new attack
surface, they mainly give the model a *structured* way to fetch pages instead of
raw `curl`.

**Fit with software-press.** Best fit for capability (a) internet research.
Zero new infrastructure, no container changes, no MCP server, no credentials.
Add a `webfetch` (and optionally `websearch`) permission entry to
`opencode-config.json` and, for `websearch`, a provider + any key in
`opencode-auth.json`/`docker-compose.yaml`. It does **not** cover (b): there is
no built-in form-filling or browser interaction outside the desktop app's
`browser` namespace, which requires the opencode desktop client and a display —
unavailable in this headless container.

Docs: https://opencode.ai/docs/tools/ (Web: webfetch/websearch),
https://opencode.ai/docs/websearch/

---

## 2. Playwright MCP server (Microsoft)

**What it does.** An MCP server exposing browser automation over Playwright.
LLMs drive pages through **structured accessibility snapshots** (not
screenshots/vision), with tools like `browser_click`, `browser_fill_form`,
`browser_type`, `browser_snapshot`, `browser_navigate`, `browser_take_screenshot`,
plus optional `vision`, `pdf`, and `devtools` capability groups. Because it uses
the accessibility tree, it does not need a vision-capable model.

**How it is hosted/run.** `npx @playwright/mcp@latest` (stdio), or as an HTTP
server with `--port` (Streamable HTTP), or as a prebuilt Docker image
(`mcr.microsoft.com/playwright/mcp`, headless Chromium only). It can run with a
persistent browser profile (`--user-data-dir`), in isolated in-memory sessions
(`--isolated`), headless (`--headless`), or attached to an existing browser via a
CDP endpoint or the Playwright browser extension. For software-press this means
either (a) declare it as a **local MCP server** in `opencode-config.json`
(`type: "local"`, `command: ["npx", "@playwright/mcp@latest"]`) and install a
browser + deps in the `sp-agent` image, or (b) run it as a **sidecar container**
and register it as a `type: "remote"` server.

**Maturity/maintenance.** ~40k GitHub stars, Apache-2.0, maintained by Microsoft
(the Playwright team), frequent releases. The most mature and widely-adopted
browser MCP server; opencode documents it by name in the MCP setup guides.

**Security posture.** Explicitly documented as *not* a security boundary (per the
MCP Security Best Practices). That said it has more scoping knobs than most:
`--allowed-hosts`/`--allowed-origins`/`--blocked-origins` (network allow/block),
`--isolated` (throwaway profile), `--secrets`/`--redact-url-params` (redact
values from tool responses), workspace-root-only file access
(`--allow-unrestricted-file-access` off by default), and `--sandbox`. Its
`secrets`/redaction features are *convenience* controls, not hard guarantees —
the model can still see a typed password in the DOM. In the software-press
container, the same caveats as today apply: `shell` is already `allow`, so a
browser tool should be attached to a **dedicated narrow agent** rather than the
`build` agent if least privilege matters.

**Fit with software-press.** Strong fit for capability (b), and the lowest-risk
way to add real browser automation to an opencode-based stack. No cloud account
or API key; fully self-hosted. It is the natural first candidate: add it as an
MCP server (local sidecar is cleanest for headless Chromium + `--no-sandbox`),
scope it, and expose it to a new job `type` via a new strategy (`agent_name()`)
as described in `extension-points.md` §7. Notably, Microsoft also ships a
**Playwright CLI + SKILLs** path (`microsoft/playwright-cli`) aimed specifically
at token-efficiency for coding agents; worth weighing against MCP for this repo
since opencode supports skills.

Docs: https://github.com/microsoft/playwright-mcp, https://www.npmjs.com/package/@playwright/mcp

---

## 3. browser-use (and its MCP server)

**What it does.** "Open source browser agent infrastructure." Rather than a tool
the coding agent calls, browser-use is a **self-contained agent**: you give it a
task and it drives a real browser by writing Python against raw Chrome DevTools
Protocol (CDP) in a persistent REPL, powered by its own LLM loop (default model
`bu-4.0`). Ships as a Python library, a CLI, and an MCP server
(`browser-use --mcp`, which exposes the same Python as a single `browser_exec`
tool). Cloud offerings add stealth browsers, CAPTCHA solving, residential
proxies, and a hosted agent API (~$0.06/browser-hour).

**How it is hosted/run.** Python package (`browser-use==1.x`, pin exact), run
locally against `Browser('chromium')` (local Chrome via CDP) or a cloud browser.
The MCP server is a single process; the library is an SDK you embed. It is a
heavier runtime than Playwright MCP: it assumes its own model provider (Browser
Use gateway or any OpenAI-compatible endpoint) and its own agent loop, separate
from opencode's.

**Maturity/maintenance.** ~123k GitHub stars, MIT, very active (11k+ commits),
but the project explicitly warns that it **moves fast and breaks APIs** ("pin it
exactly (`==`), never `>=`"). Mature and popular, but a fast-moving dependency
surface.

**Security posture.** Has thoughtful controls for a non-sandboxed tool:
`sensitive_data` + `type_secret()` (values redacted from output/checkpoints but
*not* a sandbox — model-written Python can read them), domain allow/block lists
(`allowed_domains`/`prohibited_domains`/`block_ip_addresses`), and an explicit
"guard for an aligned model, not a sandbox" disclaimer. Warns that a local
`Browser('chromium')` opens an **unauthenticated debugging port on 127.0.0.1**
(use a container on shared machines). Cloud tier adds SOC 2/HIPAA/zero-retention
options (enterprise).

**Fit with software-press.** Poor-to-moderate fit. It duplicates opencode's agent
loop rather than extending it: you would be running a *second* agent with its own
model and its own task language inside (or beside) the `sp-agent`. As an MCP
tool (`browser_exec`) it is usable but brings a large Python dependency and its
own model key. Its cloud browser/CAPTCHA/proxy features are the main things
Playwright MCP lacks, so it is a reasonable *fallback* for sites that block
automation — not the first choice for basic form-filling or domain registration.

Docs: https://github.com/browser-use/browser-use, https://docs.browser-use.com

---

## 4. Anthropic Claude "computer use"

**What it does.** Not a self-hosted tool you install — it is an Anthropic API
feature. A client **toolset** (`computer_toolset_20260801`) gives a Claude model
17 member tools: `screenshot`, `zoom`, `left_click`/`right_click`/`double_click`,
`left_click_drag`, `mouse_move`, `cursor_position`, `scroll`, `type`, `key`,
`hold_key`, `wait`. Your application runs each call against a desktop environment
it controls and feeds screenshots back — a pixel/vision loop, not accessibility
trees. Anthropic also offers a lighter **browser use tool** (webpage-only) as the
closer fit when you do not need a full desktop.

**How it is hosted/run.** Through the Anthropic Messages API (or SDK); the
environment is *yours*. The reference implementation is a **Docker container**
running Xvfb + Mutter + Tint2 + Firefox, with an agent loop that translates tool
calls to mouse/keyboard/screenshot actions. Requires an Anthropic model (and key)
that supports the toolset.

**Maturity/maintenance.** First-party Anthropic feature, actively maintained, with
strong documentation and a maintained quickstart (`claude-quickstarts/computer-use-demo`).

**Security posture.** Anthropic is unusually explicit about the risks: recommend
a dedicated VM/container with minimal privileges, avoid giving the model
credentials, allowlist domains, and require human confirmation for consequential
actions. Anthropic adds a prompt-injection classifier over tool returns
(screenshots) and has trained the model against webpage-instructed actions — but
still instructs isolation. This is the most "we do desktop control, and we warn
you hard about it" of the group.

**Fit with software-press.** Weak fit. (1) It is **vision-based and desktop-wide**
— heavy (full X11 desktop) when the requirement is "fill a form," and tied to
Anthropic models, whereas software-press is wired to DeepSeek + Ollama. (2) It is
an API-level loop, not an opencode MCP tool, so it would be a new sidecar/worker
with its own agent loop — a bigger architectural change than adding an MCP server.
Choose it only if the goal is genuine *desktop* automation (beyond the browser),
which is not the stated requirement.

Docs: https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool

---

## 5. Skyvern

**What it does.** "Automate browser-based workflows with AI" using LLMs +
computer vision. A Playwright-compatible SDK with AI commands (`page.act`,
`page.extract`, `page.validate`, `page.agent.run_task`), plus a no-code
**workflow builder** (tasks/workflows with extraction, validation, loops, HTTP
blocks, custom code) and a UI. Positioned for RPA-style jobs: form-filling, login,
invoice download, job applications, government-site registration. Strong on
auth: Bitwarden/1Password/LastPass/custom credential integrations and
TOTP/2FA support.

**How it is hosted/run.** Self-hosted (pip `skyvern[server]` or Docker Compose
with Postgres + API + UI) or **Skyvern Cloud** (managed, with anti-bot, proxies,
CAPTCHA solvers). Exposes a REST API and an **MCP server**. It is a full
multi-service system, not a single MCP binary.

**Maturity/maintenance.** ~24k stars, actively maintained (7.8k commits), SOTA
claims on WebBench/WRITE tasks. Backed by a company (Skyvern) with a managed
cloud.

**Security posture.** Credential storage is a first-class feature (password-manager
integrations, credential vaults), which is both a strength (secrets are not
pasted into prompts) and a risk surface (it holds real logins). Telemetry is on
by default (`SKYVERN_TELEMETRY=false` to opt out). Browser-tunneling docs warn to
always use `--api-key` when exposing a browser. Copyleft concern: **AGPL-3.0** —
self-hosting the service is fine, but the license imposes source-disclosure
obligations on network use/modification that must be assessed for this project.

**Fit with software-press.** Overkill for the stated requirement. It is a parallel
RPA platform (own Postgres, UI, agent swarm, vision models) rather than an
extension of the opencode agent, and it brings an AGPL license. It would be the
right choice for *many* recurring, structured browser workflows with credentials
and 2FA, but not for "register a domain, fill a simple form" in this
single-container, DeepSeek-driven stack.

Docs: https://github.com/Skyvern-AI/skyvern, https://www.skyvern.com

---

## 6. Stagehand (Browserbase)

**What it does.** "The SDK for browser agents." A Playwright-style SDK
(TypeScript/Python/Go) that adds AI primitives to Playwright: `act` (natural-
language action), `observe` (return real selectors for an element), and `extract`
(schema-validated data), with self-healing against site changes and hybrid
accessibility-tree trimming for token efficiency. Also ships a `browse` CLI +
skill for coding agents, and a **hosted MCP server**.

**How it is hosted/run.** Three paths: (1) the SDK against a local Chrome
(`localBrowser.launch`, requires Chrome installed) or Browserbase's cloud
browsers; (2) the `browse` CLI/skill (local, no API key, no account); (3) a
**hosted MCP server** (`https://mcp.browserbase.com/mcp`) exposing
`navigate`/`act`/`observe`/`extract` — this requires a **Browserbase API key**
(SaaS) and runs the browser on Browserbase infra. The SDK also offers `fetch`
and `search` add-ons (web fetch/search without a browser).

**Maturity/maintenance.** ~26k stars, MIT, actively maintained by Browserbase,
fast-moving (V4). Multi-language monorepo (TS/Python/Go).

**Security posture.** Its signature claim is that `observe()` returns *selectors*,
so **credentials never reach the model** — you `.fill()` with env-provided secrets
in your own code rather than pasting them into prompts. Local mode runs entirely
on your machine. The hosted MCP path pushes the browser (and its session state) to
Browserbase, so a third party holds the session and the API key.

**Fit with software-press.** Moderate fit. The hosted MCP server is the most
"drop-in MCP" option and needs only a `type: "remote"` entry + a Browserbase key,
but it is **SaaS** (outbound browser + account + key), which conflicts with the
self-contained, no-cloud-account posture of the rest of the stack. The local
`browse` CLI/skill and SDK are self-hosted but require embedding a browser + a
TS/Python runtime and wiring a skill/CLI, which is more work than Playwright MCP
and adds no advantage for simple forms. Good fallback if a managed/anti-bot
browser is wanted.

Docs: https://github.com/browserbase/stagehand, https://stagehand.dev

---

## 7. OpenClaw (formerly Clawdbot / Moltbot)

**What it actually is — and what it is not.** OpenClaw is **the renamed
Clawdbot/Moltbot**, not a separate fork: the personal AI assistant originally by
Peter Steinberger ("Molty, the space lobster") that went
`Clawdbot → Moltbot → OpenClaw`, now stewarded by the independent OpenClaw
Foundation (501(c)(3)), MIT-licensed, ~396k stars. It is an **open-source
personal assistant that runs on your own devices and meets you in the channels
you already use** — Discord, iMessage, Slack, Teams, Telegram, WhatsApp, and 20+
more, plus native apps for macOS/iOS/Android/Windows/Linux. One local "Gateway"
is the control plane for sessions, tools, events, and channels; a Control UI/CLI/TUI
attach to it; capabilities come from **tools, skills, and plugins**. State,
memory, and credentials live on your hardware; models (Claude, Codex, local) are
swappable plugins. Browser control is just *one* plugin/skill category — OpenClaw
is a general assistant, not a browser-automation product.

**Naming disambiguation.** "OpenClaw" is frequently confused with:
- **Claude** (Anthropic) — unrelated; a model/API vendor.
- **Clawdbot / Moltbot** — *the same project's former names*, not different tools.
- **`openclaw`** the npm package — the assistant itself.
There is no "OpenClaw MCP server" of note; OpenClaw *consumes* tools/plugins and
can itself be driven by or expose MCP, but it is a peer/alternative to opencode,
not an extension of it.

**How it is hosted/run.** Installer (`curl https://openclaw.ai/install.sh | bash`)
or `npm install -g openclaw`; runs a Gateway (daemon) + Control UI + CLI/TUI on
your machine (macOS/Linux/Windows/WSL2), with companion apps/nodes on other
devices. Docker/Nix deployment paths exist.

**Maturity/maintenance.** Very active (137k commits, 5k+ open issues), large
community, foundation-governed with corporate donors (Amazon, OpenAI, Red Hat,
etc.). Mature as a *personal assistant*, though its surface area is enormous and
it moves quickly.

**Security posture.** State/credentials are self-hosted ("own your data"), but the
default is that **tools run on the host**; sandboxing is opt-in. Docs stress
treating inbound messages as untrusted, pairing unknown senders before DM access,
and reading the security/exposure-runbook/sandboxing guides before exposing the
Gateway. Update-check telemetry is on by default (opt-out).

**Fit with software-press.** Essentially none as a *component*. OpenClaw is a
whole alternative assistant runtime (Gateway + channels + apps), not something to
embed in the `sp-agent` container or declare in `opencode-config.json`. It would
only make sense if software-press decided to *replace or sit alongside* opencode
with a personal-assistant-style control plane — a product decision, not an
integration. If a browser capability is wanted, OpenClaw would reach it via a
plugin that itself wraps something like Playwright or browser-use, i.e. it still
does not solve the browser problem on its own.

Docs: https://github.com/openclaw/openclaw, https://docs.openclaw.ai

---

## Comparison table

| Tool | What it does | Hosted/run | Maintained / mature | Security posture | Fit w/ software-press |
| --- | --- | --- | --- | --- | --- |
| **opencode `webfetch`/`websearch`** | Read-only fetch of a URL as markdown/text; web search via a search integration | Built into opencode binary already in `sp-agent` (no install) | First-party, in-lockstep with opencode | Least privilege: read-only, URL/query-scoped permission; but `shell` is already `allow` | **Best for (a) research**; zero infra; no (b) |
| **Playwright MCP (Microsoft)** | Browser automation via accessibility snapshots (click/type/fill/snapshot) | `npx` stdio / `--port` HTTP / Docker image; local MCP server or sidecar | ~40k★, Apache-2.0, Microsoft-maintained | Not a sandbox, but host/origin allowlists, `--isolated`, secrets redaction, root-scoped FS | **Best for (b)**; self-hosted, no key, native MCP |
| **browser-use** | Self-contained browser agent (model writes Python over CDP) | Python lib / CLI / `--mcp`; local Chromium or cloud | ~123k★, MIT, very active, fast-moving | `sensitive_data`/`type_secret`, domain lists; explicitly not a sandbox | Duplicates opencode's loop; heavy; fallback for anti-bot/CAPTCHA sites |
| **Claude computer use** | Screenshot/mouse/keyboard desktop control (17 tools) | Anthropic Messages API; your Docker env (Xvfb+Firefox) | First-party, maintained | Strong warnings; prompt-injection classifier; VM/container isolation advised | Weak: vision+desktop, Anthropic-model only, separate loop |
| **Skyvern** | AI browser workflow/RPA (vision LLMs), workflow builder, auth/2FA | Self-host (pip/Docker+Postgres+UI) or Skyvern Cloud; REST + MCP | ~24k★, active, company-backed | Credential vaults + password managers; AGPL-3.0 copyleft; telemetry on | Overkill; parallel RPA platform; license concern |
| **Stagehand (Browserbase)** | SDK for browser agents: `act`/`observe`/`extract`; `browse` CLI; hosted MCP | SDK vs local Chrome, or hosted MCP (SaaS, needs key) | ~26k★, MIT, active | `observe()` keeps credentials out of the model; hosted path = SaaS | Moderate; hosted MCP is SaaS, local path more work than Playwright |
| **OpenClaw (ex-Clawdbot/Moltbot)** | Personal assistant: Gateway + chat channels + tools/plugins; browser via plugin | Installer/npm; local Gateway + Control UI + device apps | ~396k★, MIT, foundation-governed, very active | Self-hosted state; tools on host unless sandboxed; pairing + untrusted-input model | None as a component; peer/alternative to opencode, not an extension |

---

## Bottom line

- For **(a) internet research**, use opencode's built-in `webfetch` (and
  optionally `websearch`). No new container, no key, no MCP server. Only config
  changes to `opencode-config.json` (+ `opencode-auth.json` if `websearch` needs
  a provider key).
- For **(b) browser/admin tasks**, **Playwright MCP** is the leading candidate:
  self-hosted, no account/key, Microsoft-maintained, native opencode MCP support,
  and the right security knobs for a narrow, dedicated agent. Add it as a local
  sidecar container (`mcr.microsoft.com/playwright/mcp` or `npx`, headless
  Chromium) registered as a `type: "remote"`/`"local"` server, exposed to a new
  job `type` via a new `JobStrategy` (`extension-points.md` §7), on a dedicated
  agent with a narrowed permission set rather than the existing `build` agent.
- Keep **browser-use** and **Stagehand** as fallbacks for sites that block
  automation (cloud stealth/CAPTCHA/proxies); **Skyvern** only if the requirement
  grows into structured, credentialed RPA workflows; **computer use** only for
  genuine desktop (non-browser) automation; **OpenClaw** is a different product
  decision, not an integration.

### Sources

- opencode tools: https://opencode.ai/docs/tools/ · MCP servers: https://opencode.ai/docs/mcp-servers/
- Playwright MCP: https://github.com/microsoft/playwright-mcp
- browser-use: https://github.com/browser-use/browser-use
- Anthropic computer use: https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool
- Skyvern: https://github.com/Skyvern-AI/skyvern
- Stagehand: https://github.com/browserbase/stagehand
- OpenClaw: https://github.com/openclaw/openclaw

Star/commit counts and license/feature details are as observed at the time of
research (December 2026) and will drift.
