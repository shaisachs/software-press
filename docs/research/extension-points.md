# Extension points for non-coding capabilities

Notes on every integration point that matters for adding non-coding capabilities
(new job types, new opencode agents/MCP servers, or new sidecar containers).
Read together with `docs/architecture.md`; line references are as of the current
tree and may drift.

## 1. Job `type` enum and strategy dispatch

The canonical list of job types lives in two places that must stay in sync:

- **API (public contract)** — `services/api/app/models.py:17`
  `type: Literal["adHoc", "issueResolver", "issueArchitect", "planner"]`.
  `task` is intentionally absent here: it is created internally by the agent, not
  accepted from clients.
- **Agent (worker)** — `services/agent/app/JobItem.py:42-53` `_build_strategy()`,
  a hard-coded `if/elif` chain mapping a `type` string to a strategy object:
  `adHoc -> AdHocPromptStrategy`, `issueResolver -> IssueResolveStrategy`,
  `issueArchitect -> IssueArchitectStrategy`, `planner -> PlannerStrategy`,
  `task -> TaskStrategy`; anything else raises `Exception(f"unknown job type:
  {self.job.type}")`.

Strategies live in `services/agent/app/JobStrategy.py`. `JobStrategy` is the base
class whose hooks (`setup_item_run`, `build_prompt`, `agent_name`,
`commits_changes`, `close_item_run`, `reset_workspace`) let a new type vary the
lifecycle without touching `JobItem.run()`:

- `agent_name()` selects which opencode agent is invoked (default `"build"`;
  planner overrides to `"plan"`).
- `commits_changes()` decides whether the git commit flow runs (default `True`;
  planner and architect return `False`).
- `build_prompt()` produces the prompt text (may be `None` for types that build
  prompts elsewhere).
- `close_item_run(output)` runs post-opencode side effects (push + PR for
  `issueResolver`, comment-on-issue for `issueArchitect`, task creation for
  `planner`).

`JobItem.run()` (`JobItem.py:85-102`) is the fixed orchestration: strategy
`setup_item_run` -> `build_prompt` -> `run_prompt(prompt, agent=agent_name())` ->
if `commits_changes()` then stage/commit (and `close_item_run`) else
`close_item_run` -> `reset_workspace`.

Dispatch test surface: `services/agent/tests/test_JobItem.py:175-232`
(strategy selection per type + unknown/missing type), and
`services/agent/tests/test_JobStrategy.py` (per-strategy behavior).

## 2. opencode invocation

`services/agent/app/JobItem.py:61-83` `run_prompt(prompt, agent="build")`:

- Writes the prompt to a temp file (`tempfile.mkstemp` prefix `opencode-prompt-`,
  suffix `.md`).
- Runs via `CommandRunner` (subprocess, `cwd` = repo workspace):
  `opencode --dir <workspace> --model <model> run --agent <agent>
  "Follow the instructions in the attached prompt file." -f <prompt_path>`.
- The effective model comes from `JobItem.model` (`JobItem.py:38-40`): the job's
  `model` field if set, else `config.opencode_model()` (i.e.
  `{OPENCODE_PROVIDER}/{OPENCODE_MODEL}`).
- Returns stdout; output is also streamed to the job's `output.txt` by
  `CommandRunner.run` (`command_runner.py:22-26`).

The `--agent <name>` values used today are `"build"` (all coding jobs) and
`"plan"` (planner). These are opencode *agent names* that must be defined in the
opencode config (or built-in defaults). A second opencode invocation exists in the
git hook `services/agent/prepare-commit-msg:16` (hard-coded
`opencode run --model deepseek/deepseek-flash "..."`) to generate commit messages.

Model validation: `config.model_is_available()` (`services/agent/app/config.py:41-42`)
reads `available_models()` from the opencode config at `OPENCODE_CONFIG_PATH`
(default `~/.config/opencode/config.json`) and builds `provider/model` strings.
`JobItem.__init__` (`JobItem.py:25-26`) rejects unknown models.

## 3. opencode permission / tool model

`services/agent/opencode-config.json` (copied to
`~/.config/opencode/config.json` by `bootstrap.sh:17-18`) declares:

- **Providers/models** (`provider`): `sp-ollama` (`qwen2.5:0.5b`,
  `http://ollama:11434/v1`) and `deepseek` (`deepseek-v4-pro`,
  `deepseek-flash`, `https://api.deepseek.com/v1`), both via
  `@ai-sdk/openai-compatible`.
- **Permissions** (`permission`): `bash`, `edit`, `read`, `grep`, `glob`,
  `curl` all set to `"allow"` — i.e. the agent has unrestricted use of those
  tools, including `curl` (network egress from the agent container is not
  otherwise restricted).
- **`external_directory`**: only `/tmp` and `/tmp/**` are `"allow"` — any path
  outside the workspace and `/tmp` is off-limits to the agent's file tools.
  Workspace files (under `/workspaces`) are implicitly in scope by `--dir`.
- `autoupdate: false`.

Credentials are separate, in `services/agent/opencode-auth.json` (copied to
`~/.local/share/opencode/auth.json` by `bootstrap.sh:14-15`): `sp-ollama` uses a
hard-coded placeholder key; `deepseek` uses `{env:DEEPSEEK_API_KEY}`.

Adding a new opencode **agent** or **MCP server** means editing this config file
(and `bootstrap.sh` only if file paths change — they currently do not). A new
provider must also be reflected in `opencode-auth.json` if it needs a key, and in
`config.available_models()` if a job may request it by name.

## 4. API request/validation models

`services/api/app/models.py`:

- `CreateJobRequest` (lines 11-39): fields `repo` (regex `REPO_PATTERN`),
  `prompt` (optional), `issueNumber` (optional, `gt=0`), `model` (optional,
  regex `MODEL_PATTERN`), `branch` (optional, regex `BRANCH_PATTERN`), `type`
  (`Literal` of the four public types).
- Cross-field validation `validate_type_and_fields` (lines 26-39): `adHoc` and
  `planner` require `prompt` and forbid `issueNumber`; `issueResolver` and
  `issueArchitect` require `issueNumber` and forbid `prompt`. A new type needs a
  matching branch here.
- Response models: `CreateJobResponse`, `JobResponse`, `JobTaskResponse`,
  `JobTasksResponse` (lines 51-90).

`services/api/app/main.py`:

- `POST /jobs` (`create_job`, lines 52-74): generates a UUID, `INSERT`s a
  `queued` row (columns `id, prompt, issue_number, repo, model, branch, type,
  status`), commits, and `enqueue_job(job_id)` onto Redis `jobs`.
- `GET /jobs/{job_id}` (lines 76-122) and `GET /jobs/{job_id}/tasks` (lines
  125-168) read back rows; the `SELECT` column lists are hand-written and must be
  extended if new columns are added.
- Validation error handler (lines 27-37) returns 400 with a JSON list of errors.

API persistence: `services/api/app/db_layer.py` (psycopg2 via env vars) and
`services/api/app/queue_redis.py` (Redis `RPUSH` to `jobs`).

Test surface: `services/api/tests/unit/test_models.py` and `test_main.py`.

## 5. Postgres schema / migrations

Migrations are plain yoyo steps in `migrations/`, applied idempotently by
`scripts/migrate.sh` (installs yoyo + psycopg2, waits for Postgres, runs
`yoyo apply`). New migrations must be named in ascending order (`00N_...sql`)
since yoyo applies by name order.

`jobs` table evolution:

- `001_create_jobs.sql` — `id UUID PK`, `prompt TEXT NOT NULL`, `status TEXT NOT
  NULL`, timestamps, `artifact_path`, `error`.
- `002_add_github_columns.sql` — `issue_number INTEGER`, `pr_number INTEGER`.
- `003_allow_null_prompt.sql` — `prompt` nullable (issue jobs carry no prompt).
- `004_add_repo_column.sql` — `repo TEXT`.
- `005_add_model_column.sql` — `model TEXT`.
- `006_add_type_column.sql` — `type TEXT NOT NULL` with backfill of existing rows.
- `007_add_branch_column.sql` — `branch TEXT`.
- `008_add_parent_job_id.sql` — `parent_job_id UUID REFERENCES jobs(id) ON DELETE
  CASCADE`, `task_index INTEGER`, index on `parent_job_id`.

There is **no CHECK constraint or enum type** on `type` — it is `TEXT`, validated
only at the API layer (Literal) and enforced at dispatch by the agent's
`_build_strategy` raising on unknown types. Consequently:

- Adding a new job type requires: extend `CreateJobRequest.type` Literal +
  validation in `models.py`; add a `_build_strategy` branch in `JobItem.py`; and
  (only if the type carries new data) a new migration + `db.py`/`main.py` SELECT/
  INSERT updates. No schema change is required just to add a type that reuses
  existing columns.
- Adding new fields/columns requires a new `00N_...sql` migration plus updates to
  both `db.py` (`fetch_job`/`create_task`/etc.) and `main.py` (INSERT/SELECT
  lists) and the response models.

## 6. Agent container / Dockerfile

`services/agent/Dockerfile`:

- Base `node:22-bookworm`; installs `git`, `ripgrep`, `fd-find`, `jq`, `curl`,
  `bash`, `ca-certificates`, `python3`, `python3-pip`; then `gh` (GitHub CLI).
- Pre-seeds `github.com` SSH known hosts; creates an unprivileged `agent` user
  (container ultimately runs as `USER agent`).
- Installs `opencode-ai` globally via npm (`npm install -g opencode-ai`).
- `WORKDIR /app`; `ENV GH_PROTOCOL=ssh`, `ENV HOME=/home/agent`.
- `pip install` requirements; copies source; `chown -R agent:agent`; creates
  `/workspaces` and `/artifacts` owned by agent.
- Runs `python3 -m pytest tests` at build time.
- `bootstrap.sh "$GIT_NAME" "$GIT_EMAIL"` (build args) moves opencode
  config/auth into `$HOME`, installs an SSH private key (copied as
  `services/agent/id_rsa`), sets git user, `insteadOf` URL rewrite, and installs
  the `prepare-commit-msg` hook.
- `CMD python3 -m app.JobRunner`.

`services/agent/bootstrap.sh` is the config-seeding point: it copies
`opencode-auth.json` -> `auth.json`, `opencode-config.json` -> `config.json`,
`id_rsa` -> `~/.ssh/id_rsa`, and installs the commit-msg hook. Any new opencode
config artifact (e.g. MCP server config, extra auth) must be added here as well.

Runtime wiring in `docker-compose.yaml` (`agent` service, lines 84-115):

- Build args `GIT_NAME`/`GIT_EMAIL` from env.
- Depends on healthy `postgres`/`redis`, started `ollama`, and completed
  `db-migrate`.
- Volume mounts (bind mounts from host): `./artifacts:/artifacts`,
  `./logs:/app/logs`, `./datasets:/app/datasets`, `./workspaces:/workspaces`.
  These are the only filesystem mounts; `/tmp` is inside the container (and is
  the only external dir allowed by opencode permissions).
- Environment: `DATABASE_URL`, `REDIS_URL`, `OLLAMA_BASE_URL`,
  `OPENCODE_PROVIDER=deepseek`, `OPENCODE_MODEL=deepseek-flash`,
  `WORKSPACES_ROOT=/workspaces`, `ARTIFACT_ROOT=/artifacts`, plus secrets
  `DEEPSEEK_API_KEY` and `GH_TOKEN` injected from the host env file.

Agent runtime config surface: `services/agent/app/config.py` reads `OPENCODE_PROVIDER`,
`OPENCODE_MODEL`, `WORKSPACES_ROOT`, `ARTIFACT_ROOT`, `OPENCODE_CONFIG_PATH`, and
Postgres/Redis host/db/user/password env vars (note: `db.py` and `queue_redis.py`
use host/port/keyword env vars rather than `DATABASE_URL`/`REDIS_URL`, which only
the API consumes).

## 7. What is required to add each kind of thing

### New job type (non-coding capability)

1. `services/api/app/models.py` — extend the `type` `Literal`; add/relax
   `validate_type_and_fields` for the new type's required/forbidden fields.
2. `services/agent/app/JobStrategy.py` — implement a new `JobStrategy` subclass
   (choose `agent_name()`, `commits_changes()`, `build_prompt()`,
   `close_item_run()` for the new behavior, e.g. no commit / no PR / write an
   artifact or call an external tool).
3. `services/agent/app/JobItem.py` — add a `_build_strategy()` branch.
4. If the type needs a new agent/tool: define the opencode agent (and/or MCP
   server) in `opencode-config.json`; see below.
5. If the type needs new persistent data: add a `00N_...sql` migration and update
   `db.py` (fetch/create/complete) and `main.py` (INSERT/SELECT) + response
   models.
6. Tests: extend `test_JobItem.py`, `test_JobStrategy.py`, `test_models.py`,
   `test_main.py` (and possibly the Karate functional suite in
   `services/api/tests/functional/jobs.feature`).

### New opencode agent or MCP server

- Add the agent/MCP definition to `services/agent/opencode-config.json` (agents
  live alongside `provider`/`permission`; MCP servers are declared there too).
- If the agent needs a credential, add a provider/entry in
  `services/agent/opencode-auth.json` (e.g. `{env:...}`) — and inject the env var
  in `docker-compose.yaml` (`agent.environment`).
- Select it from a strategy via `agent_name()` (or a hard-coded `--agent` value).
- If the new MCP server is itself a new container/sidecar, wire it in
  `docker-compose.yaml` and ensure the agent can reach it over the compose
  network (add the URL to opencode config, matching `OLLAMA_BASE_URL`-style
  `http://<service>:<port>` in-cluster addressing).
- No Python code change is required for the agent itself unless model validation
  (`available_models()`) or dispatch must know about it.

### New sidecar container

- Add a service to `docker-compose.yaml` (and `docker-compose.functional.yaml` if
  it must exist in the functional test topology).
- Point the agent (or another service) at it via an env var + in-cluster
  hostname, mirroring how `ollama` is referenced as `http://ollama:11434`.
- If it needs model/provider registration in opencode, update
  `opencode-config.json` (and `opencode-auth.json` if a key is required).
- Persist its state via a named volume (e.g. `./models/ollama` for Ollama) and
  add healthchecks/depends_on as appropriate.

## 8. Security-relevant constraints

- **Permissions are effectively wide open**: `opencode-config.json` sets `bash`,
  `edit`, `read`, `grep`, `glob`, and `curl` all to `allow`. The agent can run
  arbitrary shell commands and reach the network. A non-coding capability added
  on top of the existing `build` agent inherits this; consider a dedicated agent
  with a narrower permission set for anything that should not write code or shell
  out.
- **Filesystem scope**: `external_directory` allows only `/tmp` and `/tmp/**`
  outside the workspace. All other paths are blocked by opencode's file tools, but
  `bash` is allowed, so this is a tool-level guard, not a hard sandbox. The
  container mounts only `artifacts`, `logs`, `datasets`, and `workspaces` from the
  host.
- **Secrets**: `DEEPSEEK_API_KEY` and `GH_TOKEN` are passed via host `.env` into
  the `agent` container env. `opencode-auth.json` references `DEEPSEEK_API_KEY`
  via `{env:...}`; the GitHub token is consumed by `GithubClient` (`gh auth
  login --with-token`). A new provider/credential must be added to the env file
  and `docker-compose.yaml`, and referenced in `opencode-auth.json` — never
  hard-code secrets.
- **Network egress**: not restricted at the container/network level; the agent can
  reach the internet (needed for DeepSeek and GitHub). A new sidecar that exposes
  credentials or mutable data should be kept on the internal compose network
  (no host `ports`) unless intentionally public.
- **SSH/commit identity**: `bootstrap.sh` copies `services/agent/id_rsa` into the
  image and configures git to use it (`core.sshCommand`, `insteadOf` rewrite),
  plus the `prepare-commit-msg` hook runs opencode to auto-generate commit
  messages. Any new capability that commits/pushes must respect this identity
  setup.
- **DB/queue credentials**: Postgres `sp_user`/`sp_password` and Redis are
  unauthenticated and hard-coded in `docker-compose.yaml` and the `db_layer.py`/
  `db.py`/`config.py` defaults — only suitable for local/trusted use.
