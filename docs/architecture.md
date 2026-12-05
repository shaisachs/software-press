# Architecture

Software Press is a containerized agentic system that turns prompts (or GitHub
issues) into real code written, committed, and - for issues - pushed to GitHub
as a pull request. An AI coding agent runs inside a Docker container and does
the actual editing against a checked-out copy of your repository.

## High-level flow

1. A client submits a **job** to the API via `POST /jobs`, as an *ad hoc
   prompt*, a *GitHub issue number* to resolve, a *GitHub issue number* to
   architect (research only), or a *prompt to plan* into smaller tasks.
2. The API validates the request (per its `type`: `adHoc`, `issueResolver`,
   `issueArchitect`, or `planner`), inserts a row into **Postgres**, and pushes
   the job id onto a **Redis** queue.
3. The **agent** worker block-pops the job id off the queue, loads the job from
   Postgres, and marks it `running`.
4. For issue jobs it fetches the issue (and its comments) from GitHub via the
   `gh` CLI, then wraps it into a prompt.
5. The agent runs **opencode** (the CLI agent) in the target repo's workspace,
   pointed at the requested model (local **Ollama** or cloud **Deepseek**).
6. For `planner` jobs the agent uses opencode's `plan` agent to break the
   prompt into an ordered list of smaller tasks instead of editing code. It
   stores each task as a `task` job linked to the planner, then enqueues the
   task ids on the same Redis queue. Because the worker processes the queue
   serially, the tasks run one at a time, in order.
7. opencode writes files and commits them with git. For `issueResolver` jobs the
   agent pushes the branch and opens a pull request; for `issueArchitect` jobs
   the agent posts the research proposal as a comment on the issue instead;
   `task` jobs behave like ad hoc prompts and commit locally.
8. The agent records the outcome (success/failure, PR number, artifact paths)
   back in Postgres; the client can poll `GET /jobs/{job_id}` for the result and
   `GET /jobs/{job_id}/tasks` for a planner's child tasks and their statuses.

## Container diagram

```mermaid
flowchart LR
    Client["Client"] -->|"POST /jobs"| API

    subgraph Docker
        API["sp-api<br/>(services/api)"]
        AGENT["sp-agent<br/>(services/agent)"]

        PG[("sp-postgres")]
        RD[("sp-redis")]

        OLL["sp-ollama"]
    end

    GH["GitHub<br/>(issues, PRs)"]

    DS["DeepSeek"]

    API --> PG
    API -->|"enqueue job"| RD

    RD -->|"dequeue job"| AGENT
    AGENT --> PG

    AGENT --> GH

    AGENT --> OLL
    AGENT --> DS
```

## Components

### sp-api (`services/api`) - REST API

A FastAPI service (port `8000`) that exposes:

- `GET /health` - reports connectivity to Postgres and Redis.
- `POST /jobs` - accepts a `prompt` (ad hoc or planner), an `issueNumber`
  (GitHub issue), plus an optional `model` (`provider/model` format, e.g.
  `deepseek/deepseek-v4-pro`) and an optional `branch` (a repo branch to work
  on; defaults to the repo's default branch when omitted). Each job must carry a
  `type`: `adHoc` (prompt only), `issueResolver` (issue number only),
  `issueArchitect` (issue number only, research only), or `planner` (prompt
  only). The job's strategy is selected purely from `type`. When a `model` is
  supplied, it must name a model the agent can execute (read from the opencode
  config); otherwise the request is rejected with `400`. It creates a UUID job
  id, inserts a `queued` row into Postgres, and pushes the job id onto the
  Redis `jobs` queue. `task` rows are created internally by the agent, not by
  this endpoint.
- `GET /jobs/{job_id}` - returns the job's status, prompt, error, artifact
  path, pull request number, type, and (for tasks) `parent_job_id` /
  `task_index`.
- `GET /jobs/{job_id}/tasks` - returns the child tasks created by a planner,
  ordered by `task_index`, including each task's status, prompt, artifacts, and
  timestamps.

### sp-agent (`services/agent`) - worker

A Python process (`python -m app.JobRunner`) that loops forever, blocking on the
Redis `jobs` queue. For each job it:

1. Fetches the job from Postgres (`app/db.py`).
2. Validates the requested model against the configured opencode providers and
   that the repo exists under `WORKSPACES_ROOT`.
3. For issue jobs, fetches the issue + comments via the `gh` CLI
   (`app/GithubClient.py`) and builds a prompt.
4. Creates an artifact directory under `ARTIFACT_ROOT` (e.g.
   `artifacts/20260811180005-<job_id>/`) and marks the job `running`.
5. Checks out the job's target branch (the requested `branch`, or the repo's
   default branch when omitted) before running opencode - failing the job if
   that branch can't be checked out.
6. Runs `opencode run --agent build --model <model> "<prompt>"` in the repo's
   working directory (`app/JobItem.py:run_prompt`). Command output is streamed
   to `output.txt`. Planner jobs use the `plan` agent instead of `build`.
7. For `planner` jobs: parses the planned task list from opencode's output,
   inserts each task as a `queued` `task` row with `parent_job_id` and
   `task_index`, then pushes each task id onto the Redis `jobs` queue in order.
   Planner jobs do not modify or commit code; their tasks execute serially on
   subsequent worker iterations.
8. Stages and commits any changes (`app/GitClient.py`). A `prepare-commit-msg`
   git hook invokes opencode again to auto-generate a Conventional Commits
   message.
9. For `issueResolver` jobs: pushes the `feature/...` branch to origin and
   creates a pull request via `gh pr create` (based on the target branch); for
   `issueArchitect` jobs: posts the agent's proposal as a comment on the issue
   (`gh issue comment`) and makes no code changes; for ad hoc and task jobs it
   only commits locally.
10. Checks out the target branch once more to reset the workspace.
11. Records `completed`/`failed` status, any error, and the PR number in
    Postgres.

### sp-db-migrate - database migrations

`sp-db-migrate` is a one-shot container (like `sp-ollama-init`) that installs
[yoyo](https://pypi.org/project/yoyo-migrations/), applies any new migrations in
`migrations/` to Postgres idempotently, and exits. It runs on every `up`, before
`sp-api` and `sp-agent` start (`condition: service_completed_successfully`). The
entrypoint is `scripts/migrate.sh`; running it with the `mark` argument records
migrations as already applied without running them.

### sp-postgres - job store

Postgres 16 holding the `jobs` table (schema in `migrations/001..008`):

| column | purpose |
| --- | --- |
| `id` | UUID primary key |
| `prompt` | the prompt text (nullable for issue jobs) |
| `issue_number` | GitHub issue to resolve, if any |
| `repo` | `org/repo` targeted by the job |
| `model` | requested `provider/model`, optional |
| `branch` | repo branch to check out for the job, optional (defaults to the repo's default branch) |
| `type` | `adHoc` / `issueResolver` / `issueArchitect` / `planner` / `task` |
| `parent_job_id` | planner job that created a task, if any |
| `task_index` | position of a task in its planner's ordered task list |
| `status` | `queued` / `running` / `completed` / `failed` |
| `artifact_path` | artifact directory for the job |
| `error` | error text on failure |
| `pr_number` | created pull request, if any |
| timestamps | `created_at`, `started_at`, `completed_at` |

### sp-redis - job queue

Redis 7 backing a simple list queue named `jobs`. The API and the planner
`RPUSH` job ids; the agent `BLPOP`s them. This decouples the API from the worker
so jobs are never lost if the agent restarts mid-queue. Planner tasks are
enqueued on the same list in order, so the single worker executes them serially.

### sp-ollama + sp-ollama-init - local model serving

`sp-ollama` serves local models over an OpenAI-compatible API
(`http://ollama:11434/v1`). `sp-ollama-init` is a one-shot container that waits
for Ollama and pulls the default model (`qwen2.5:0.5b`, overridable via
`OLLAMA_MODEL`). The Qwen model is underpowered and intended mainly for testing
Ollama connectivity; heavier workloads use the Deepseek cloud models.

### DeepSeek - cloud provider

Deepseek's API (`https://api.deepseek.com/v1`) provides the `deepseek-v4-pro`
and `deepseek-flash` models, configured as opencode providers. The agent
authenticates via `DEEPSEEK_API_KEY`.

## Model providers

Both providers are declared in `services/agent/opencode-config.json` and use the
`@ai-sdk/openai-compatible` provider:

| provider | models | endpoint |
| --- | --- | --- |
| `sp-ollama` | `qwen2.5:0.5b` | `http://ollama:11434/v1` (in-cluster) |
| `deepseek` | `deepseek-v4-pro`, `deepseek-flash` | `https://api.deepseek.com/v1` |

The default model (`deepseek-flash`) comes from `OPENCODE_PROVIDER` /
`OPENCODE_MODEL` env vars. A job may override it via the `model` request field,
which the agent validates against `available_models()` (read from the opencode
config) before running.

## Data / mount points

| path | owner | purpose |
| --- | --- | --- |
| `workspaces/<org>/<repo>` | agent | checked-out repos opencode edits |
| `artifacts/<timestamp>-<job_id>/` | agent | `prompt.txt`, `output.txt` per job |
| `datasets/` | agent | mounted for future dataset work |
| `logs/` | agent | mounted for agent logging |
| `models/ollama/` | ollama | Ollama model storage |

## How to run a job

```
curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{"type": "adHoc", "repo": "example/foobar", "prompt": "Write a hello world script", "model": "deepseek/deepseek-v4-pro"}'

curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{"type": "issueResolver", "repo": "example/foobar", "issueNumber": 42}'

curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{"repo": "example/foobar", "issueNumber": 42, "type": "issueArchitect"}'

curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{"type": "planner", "repo": "example/foobar", "prompt": "Build a static site generator"}'
```

Then poll `curl http://localhost:8000/jobs/{job_id}` until `status` becomes
`completed` (or `failed`). For planner jobs, also poll
`curl http://localhost:8000/jobs/{job_id}/tasks` to see each task's progress.
