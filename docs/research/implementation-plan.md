# Implementation plan: internet research + lightweight browser/admin capabilities

Status: **plan only — nothing implemented.** This file is the input for the
implementation work that follows. It decomposes the recommendation in
`docs/research/recommendation.md` into ordered, self-contained tasks.

It should be read together with:

- `docs/architecture.md` — system context and data flow.
- `docs/research/extension-points.md` — where each change lands (file/line refs).
- `docs/research/recommendation.md` — the recommended approach (opencode
  `webfetch`/`websearch` for research; a scoped Playwright MCP server for
  browser/admin work; both attached to new narrow agents, **not** the `build`
  agent).

Line numbers below are as observed at the time of writing and may drift.

---

## 0. Decisions that must be resolved first

The following decisions gate tasks. Each has a recommended default so work can
proceed, but **the default must be confirmed before the gated task starts**. A
task marked `[DECISION: Dn]` is blocked until `Dn` is decided.

| ID | Decision | Recommended default | Gated tasks |
| --- | --- | --- | --- |
| D1 | Browser profile: ephemeral vs persistent | Ephemeral `--isolated` (no retained state) | T7, T9 |
| D2 | Where registrar/site credentials live | Host `.env` → compose env → Playwright `--secrets`; **never** a persistent browser profile; never in the model context unless strictly required | T7, T9, T12 |
| D3 | Playwright MCP artifact + deployment form | `mcr.microsoft.com/playwright/mcp` pinned image, run as a **remote** sidecar; no `vision`/`devtools` | T7, T8 |
| D4 | `websearch`: in scope now or deferred | Defer `websearch`; ship `webfetch` only in the first cut | T3, T5 |
| D5 | Self-hosted confirmed (no SaaS stealth/CAPTCHA/proxy) | Confirmed self-hosted | All |
| D6 | Sidecar container vs in-container local MCP | Dedicated sidecar container | T7, T8 |
| D7 | Job type granularity: two types vs one combined | Two types: `research` + `browserTask` | T1, T4, T5 |
| D8 | Harden the existing `build` agent in this effort | Defer to a follow-up (new agents only) | T14 |
| D9 | Network egress allowlist for the browser sidecar | Add `--allowed-hosts` allowlist; maintain it in compose | T7, T13 |
| D10 | Artifact/redaction policy for browser output | Redact via `--secrets`/`--redact-url-params`; persist browser results to `report.md` only after redaction | T10, T12 |

---

## Phase A — Internet research capability (opencode `webfetch`)

### T1. Add `research` and `browserTask` to the public job `type` contract

`[DECISION: D7]`

**Changes**

- Extend the `type` `Literal` in `services/api/app/models.py:17` to include
  `"research"` and `"browserTask"`.
- In `validate_type_and_fields` (`services/api/app/models.py:26-39`), add
  `research` and `browserTask` to the prompt-only branch (the tuple that
  currently is `("adHoc", "planner")`) so both **require `prompt`** and
  **forbid `issueNumber`**.

**Files affected**

- `services/api/app/models.py`

**Tests**

- `services/api/tests/unit/test_models.py`: valid `research`/`browserTask`
  payloads; missing `prompt` rejected; `issueNumber` forbidden.
- `services/api/tests/unit/test_main.py`: `POST /jobs` with `type: "research"`
  and `type: "browserTask"` returns `queued` and issues the existing
  `INSERT INTO jobs` with the right `type` in the params tuple.

**Security measures**

- Keep `task` excluded from the public Literal (created internally only).
- No new columns, so no persistence surface is widened.

### T2. Define narrow `research` and `browser` agents in opencode config

`[DECISION: D4, D7]`

**Changes**

- Add a top-level `agents` block to `services/agent/opencode-config.json` using
  opencode's V2 agent schema (`mode: "primary"`, `description`, and a
  `permissions` list).
- `research` agent: `mode: "primary"`, permissions allow only `read`, `grep`,
  `glob`, and `webfetch` (add `websearch` only if D4 resolves to "in scope").
  Explicitly **deny** `shell`/`edit`/`write`/`curl` via a `*` deny-first rule.
- `browser` agent: `mode: "primary"`, permissions allow only the Playwright MCP
  tool namespace (e.g. `playwright_*`), deny everything else. Add read-only
  discovery (`read`/`grep`/`glob`) only if repo context is needed.

**Files affected**

- `services/agent/opencode-config.json`

**Security measures**

- Least privilege: each new agent gets a deny-by-default `permissions` list;
  no `bash`/`shell`/`edit`/`write`/`curl`.
- Do **not** modify the existing `build` agent's permissions (defer per D8).
- **Verification step**: the current config still uses the legacy top-level
  `permission` map (V1). Confirm against the pinned opencode version that
  per-agent `permissions` rules override the legacy global map; if they do not,
  migrate the global config to the V2 `permissions` list first. This is a
  load-bearing config check before anything else ships.

**Tests**

- Extend `services/agent/tests/test_config.py` (or add a small config test) to
  load `opencode-config.json`, assert the two agents exist, are `primary`, and
  that neither agent permits `shell`/`edit`/`write`.

### T3. (Optional) Configure `websearch` provider + auth

`[DECISION: D4]` — skip entirely if D4 = "defer".

**Changes**

- Add the search provider opencode expects (e.g. under the provider/search
  config section) and reference its key in
  `services/agent/opencode-auth.json` via `{env:...}`.
- Inject the key from `docker-compose.yaml` (`agent.environment`), mirroring
  `DEEPSEEK_API_KEY`.

**Files affected**

- `services/agent/opencode-config.json`
- `services/agent/opencode-auth.json`
- `docker-compose.yaml`
- `.env` / `.env.prod` (host-side, not committed)

**Security measures**

- Secret referenced, not persisted; value injected from the host env file.
- Never hard-code the key in config or auth JSON.

### T4. Implement `ResearchStrategy` and `BrowserTaskStrategy`

`[DECISION: D7]`

**Changes**

- Add `ResearchStrategy` and `BrowserTaskStrategy` subclasses to
  `services/agent/app/JobStrategy.py`:
  - `setup_item_run()` → `checkout_workspace_branch()` (same as
    `AdHocPromptStrategy`/`IssueArchitectStrategy`).
  - `agent_name()` → `"research"` / `"browser"`.
  - `commits_changes()` → `False`.
  - `build_prompt()` → return `self.job_item.job.prompt`.
  - `close_item_run(output)` → default no-op (stdout already streamed to
    `output.txt` by `CommandRunner`); extend in T10 if a report artifact is
    wanted.
- Wire the two branches into `_build_strategy()` in
  `services/agent/app/JobItem.py:42-53`, and add the imports at the top of the
  file.

**Files affected**

- `services/agent/app/JobStrategy.py`
- `services/agent/app/JobItem.py`

**Tests**

- `services/agent/tests/test_JobItem.py`: strategy selection for `research` and
  `browserTask`; assert the selected strategy is the right class.
- `services/agent/tests/test_JobStrategy.py`: `agent_name()`,
  `commits_changes() is False`, `build_prompt()` returns the prompt,
  `setup_item_run()` checks out the workspace branch.

**Security measures**

- These jobs never commit/push; `commits_changes()=False` guarantees the git
  commit flow is skipped even if the agent writes something.
- Agent selection is a narrow, dedicated agent (T2), never `build`.

### T5. Run and pass the agent + API unit suites for Phase A

**Changes**

- No code; verification gate.

**Files affected**

- None.

**Tests**

- `scripts/test-unit.sh` (runs `services/agent/tests` and
  `services/api/tests/unit`).

**Security measures**

- Confirm no regression to existing strategy dispatch (unknown/missing type
  still raises).

---

## Phase B — Browser/admin capability (Playwright MCP sidecar)

### T6. Add the Playwright MCP sidecar service to `docker-compose.yaml`

`[DECISION: D1, D3, D6]`

**Changes**

- Add a `playwright` service:
  - Image: pinned `mcr.microsoft.com/playwright/mcp` (or `npx
    @playwright/mcp@<exact-version>` per D3); pin an exact tag, not `latest`.
  - No host `ports`; internal compose network only, like `ollama`.
  - Command flags (exact names verified against the pinned version):
    `--isolated` (D1), `--allowed-hosts <list>` (D9), `--sandbox`,
    `--redact-url-params`, and the Streamable HTTP endpoint (`--port`).
  - Healthcheck + `depends_on` wiring so the `agent` service can await it.
- Add a `depends_on: playwright: condition: service_healthy` to the `agent`
  service (or make it optional if browser jobs are rare — decide during review).

**Files affected**

- `docker-compose.yaml`

**Security measures**

- `cap_drop: [ALL]`, `security_opt: ["no-new-privileges:true"]`.
- Read-only rootfs (`read_only: true`) with `tmpfs` for the paths Chromium
  needs (e.g. `/tmp`); if D1 = persistent profile, use a dedicated named volume
  **only** for the profile dir and apply a retention/rotation policy.
- No host ports, no host bind-mounts, no access to `workspaces`/`artifacts`.
- Keep it on the internal compose network so it is reachable only from
  `sp-agent` (and not published to the host).

### T7. Declare the Playwright MCP server in opencode config (remote)

`[DECISION: D2, D3, D6]`

**Changes**

- Add a top-level `mcp.servers` block in
  `services/agent/opencode-config.json`:
  - `type: "remote"`, `url: "http://playwright:<port>/mcp"`, `oauth: false`.
- Attach the server's tool namespace to the `browser` agent's `permissions`
  (already scoped in T2).
- If registrar credentials are needed (D2): pass them into the `playwright`
  sidecar as env vars from `docker-compose.yaml` (sourced from host `.env`) and
  register them with Playwright's `--secrets` flag so they are redacted from
  tool output and never appear in the model context.

**Files affected**

- `services/agent/opencode-config.json`
- `docker-compose.yaml`
- `.env` / `.env.prod` (host-side, not committed)

**Security measures**

- Remote MCP stays in-cluster; no OAuth (unauthenticated internal endpoint is
  acceptable only because the service is not exposed beyond the compose network).
- Secrets flow host `.env` → compose env → sidecar `--secrets`; never in
  `opencode-config.json`/`opencode-auth.json` unless as `{env:...}`.

### T8. (Optional) Add a `targetUrl` field + migration

`[DECISION: none strictly required — flagged as optional]`

Skip if the target URL is carried in the prompt text (default). Only do this if
a structured, validated URL is desired for browser jobs.

**Changes**

- New migration `migrations/009_add_target_url.sql` (`target_url TEXT`).
- Update `services/agent/app/db.py` (`fetch_job` SELECT + `Job` mapping),
  `services/agent/app/models.py` (`Job` dataclass),
  `services/api/app/models.py` (`CreateJobRequest` field + validation +
  response models), `services/api/app/main.py` (INSERT + SELECT lists).

**Files affected**

- `migrations/009_add_target_url.sql`
- `services/agent/app/db.py`, `services/agent/app/models.py`
- `services/api/app/models.py`, `services/api/app/main.py`

**Security measures**

- Add a URL validation pattern (scheme allowlist: `http`/`https` only) at the
  API layer.
- Still enforce `--allowed-hosts` on the sidecar so even a validated URL can't
  reach arbitrary hosts.

**Tests**

- Migration applies (functional suite already applies all migrations).
- API unit tests for the new field; agent `db.py` fetch mapping test.

### T9. Wire `BrowserTaskStrategy` to the browser agent end-to-end

`[DECISION: D1, D2]`

**Changes**

- No additional code beyond T4/T7 if the prompt carries the task description
  and the URL. This task is the integration verification:
  - `_build_strategy()` maps `browserTask` → `BrowserTaskStrategy`.
  - `run_prompt` invokes `opencode run --agent browser`.
  - The `browser` agent's only permitted tools are the Playwright MCP tools.

**Files affected**

- None (verification of T4/T7 wiring); fix-ups in `JobItem.py`/`JobStrategy.py`
  if needed.

**Tests**

- `services/agent/tests/test_JobItem.py`: assert the `opencode` invocation for a
  `browserTask` job uses `--agent browser` (mirror `test_run_uses_planner_agent`).

**Security measures**

- Confirm the browser agent cannot invoke `shell`/`edit`/`write` (per T2
  config assertions).

### T10. Persist research/browser results as a redacted artifact

`[DECISION: D10]`

**Changes**

- Plumb the artifact directory onto the job object so strategies can write into
  it: in `services/agent/app/JobRunner.py`, set
  `job_item.job.artifact_path = artifact_path` before `run()` (and fix
  `mark_running`/`fetch_job` so `artifact_path` is actually persisted — it is
  currently written as `None`). Keep this scoped and separately reviewed.
- In `ResearchStrategy.close_item_run` and `BrowserTaskStrategy.close_item_run`,
  write the opencode stdout to `report.md` in the artifact directory (if output
  present).

**Files affected**

- `services/agent/app/JobRunner.py`
- `services/agent/app/JobStrategy.py`
- `services/agent/app/db.py` (artifact_path round-trip, if fixing the bug)

**Security measures**

- Only persist after Playwright's `--secrets`/`--redact-url-params` redaction
  ran on the tool responses (D10).
- Never persist browser session cookies/profile to the artifact directory.

**Tests**

- `services/agent/tests/test_JobRunner.py`: artifact_path set on the job.
- `services/agent/tests/test_JobStrategy.py`: `close_item_run` writes `report.md`
  when output is non-empty; skips when empty.

---

## Phase C — Security hardening & egress

### T11. Add a network egress allowlist for the browser sidecar

`[DECISION: D9]`

**Changes**

- Populate `--allowed-hosts` (and `--blocked-origins` where useful) on the
  `playwright` service command in `docker-compose.yaml` from an env/override
  list so the allowlist is configurable without rebuilding the image.

**Files affected**

- `docker-compose.yaml`
- `.env` / `.env.prod` (allowlist variable)

**Security measures**

- Deny-by-default egress; only the domains needed for the browser task class
  are reachable.
- Document the process for adding a domain to the allowlist.

### T12. Enforce secret handling and output redaction for browser jobs

`[DECISION: D2, D10]`

**Changes**

- Ensure `--secrets` registration and `--redact-url-params` are present in the
  sidecar command (T7); add a compose override for the registrar credentials.
- Confirm no secret value is ever written to `output.txt`/`report.md` (relies
  on Playwright redaction + never passing secrets through the prompt).

**Files affected**

- `docker-compose.yaml`
- `.env` / `.env.prod`

**Security measures**

- Secrets referenced via env, injected by compose, redacted by Playwright.
- No hard-coded secrets; no secret in `opencode-config.json` or `auth.json`.

### T13. (Follow-up, flagged) Tighten the existing `build` agent

`[DECISION: D8]` — recommended to **defer**.

**Changes**

- Narrow the `build` agent's global `permission` (e.g. make `curl`/network egress
  scoped or `ask`), as a separate, independently-reviewable change.

**Files affected**

- `services/agent/opencode-config.json`

**Security measures**

- Reduces the pre-existing wide-open `bash`/`curl` surface documented in
  `extension-points.md` §8. Out of scope for the research/browser cut unless D8
  says otherwise.

---

## Phase D — Verification & documentation

### T14. Update documentation

**Changes**

- Update `README.md` (job types, new examples for `research` and `browserTask`,
  env vars for the browser sidecar).
- Update `docs/architecture.md` (new agents, MCP sidecar, container diagram).
- Add/adjust `docs/research/recommendation.md` status note if desired (not
  required).

**Files affected**

- `README.md`
- `docs/architecture.md`

### T15. Full verification

**Changes**

- None; final gate.

**Tests**

- `scripts/test-unit.sh`
- `scripts/test-functional.sh`
- Manual smoke: submit a `research` job and a `browserTask` job against a
  sandboxed target; verify results land in `output.txt`/`report.md` and no code
  was committed.

**Security measures**

- Confirm the browser sidecar is unreachable from the host (no published
  ports) and that the `browser`/`research` agents cannot use `shell`/`edit`.

---

## Task ordering summary

1. T0 resolve decisions D1–D10.
2. T1 → T2 → T4 → T5 (research + browser job/agent wiring, unit-tested).
3. T6 → T7 → T9 (browser sidecar + MCP + end-to-end wiring).
4. T10 (artifact persistence) — optional/independent.
5. T3 (websearch) — optional, only if D4 = in scope.
6. T8 (targetUrl migration) — optional.
7. T11 → T12 → T13 (egress/secret hardening).
8. T14 → T15 (docs + full verification).

Tasks marked optional are independent and can be omitted without blocking the
core capability.

---

## References

- `docs/research/recommendation.md`
- `docs/research/security-evaluation.md`
- `docs/research/extension-points.md`
- opencode agents: https://opencode.ai/docs/agents/
- opencode MCP servers: https://opencode.ai/docs/mcp-servers/
- Playwright MCP: https://github.com/microsoft/playwright-mcp
