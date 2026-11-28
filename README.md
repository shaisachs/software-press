# software-press

Containerized agentic system for writing and reviewing software.

See [docs/architecture.md](docs/architecture.md) for an overview of how the system works, the containers involved, and a Mermaid diagram of the architecture.

## API reference

The jobs API is described by the OpenAPI specification committed at
[openapi.json](openapi.json). The specification is generated directly from the
FastAPI application, so it stays in sync with the API code. Regenerate it after
changing the API:

`scripts/generate-openapi.sh`

The running API also serves the specification at
`http://localhost:8000/openapi.json`, with interactive documentation at
`http://localhost:8000/docs`.

## Setup:

* Copy `.env` to `.env.prod`.
* Provide your Docker API key, Git name/email, and Github access token, in `.env`.
* Copy the SSH private key you use to access your git remote server into `services/agent/id_rsa`.
* Clone the repos you want into `workspaces`: `git clone git@github.com:example/foobar.git workspaces/example/foobar`

To start:

`docker compose --env-file .env.prod up`

NB the first `up` command will download a local model (Qwen 2.5 0.5B), which will take a while.

## Usage

### Ad hoc prompts

For an *ad hoc* prompt:

```
curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{
        "type": "adHoc",
        "repo": "example/foobar",
        "branch": "feature/dingbats",
        "prompt": "Write a hello world Python script and save it to helloworld.py",
        "model": "deepseek/deepseek-v4-pro"
    }'
```

The `type` field is required and must be one of `adHoc`, `issueResolver`, `issueArchitect`, or `planner`. `adHoc` and `planner` jobs require a `prompt`; `issueResolver` and `issueArchitect` jobs require an `issueNumber`.

The `branch` field is optional. If omitted, the repo's default branch is used. The agent checks out that branch before doing any work, and checks it back out again when it is done to reset the workspace. If the branch specified can't be checked out, the job will fail before doing any work.

The `model` field is optional and must be in `provider/model` format. If omitted, the default model from the environment is used.

The agent will write and commit code to `workspaces/example/foobar`, in the target branch. It will not push.

### Github issue resolving

To turn a GitHub issue into a pull request:

```
curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{"type": "issueResolver", "repo": "example/foobar", "issueNumber": 42}'
```

The agent uses `gh` to fetch the specified issue, for the Github repository at `workspaces/example/foobar`; it builds a prompt around the issue, and executes the prompt. The resulting code is saved to a new branch, which is pushed and turned into a new pull request.

The `branch` and `model` field are supported as for ad hoc prompts. The requested branch is used as the base of the new pull request.

### Github issue architecting

To research an issue and propose an implementation approach *without* changing any code, use `type: "issueArchitect"`:

```
curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{"type": "issueArchitect", "repo": "example/foobar", "issueNumber": 42}'
```

The agent fetches the issue, researches the codebase, and posts the proposed implementation approach as a new comment on the issue. No code is committed and no pull request is created.

The `branch` and `model` field are supported as for ad hoc prompts.

### Planning a larger job

To have the agent break a prompt into smaller tasks instead of executing it directly, use `type: "planner"`:

```
curl -X POST http://localhost:8000/jobs \
    -H "Content-Type: application/json" \
    -d '{"type": "planner", "repo": "example/foobar", "prompt": "Build a trivial static site generator"}'
```

The planner researches the request and decides how many tasks are needed and what each task should do. It records each task in Postgres as a job of type `task`, linked to the planner job, and enqueues them on the Redis `jobs` queue in the order they should run. Because the worker processes the queue serially, the tasks execute one at a time. Tasks inherit the planner's `repo`, `model`, and `branch`, and commit their changes locally just like ad hoc prompts.

Use `curl http://localhost:8000/jobs/{planner_job_id}/tasks` to see the planned tasks and their current statuses. `GET /jobs/{job_id}` also reports `parent_job_id` and `task_index` for task jobs.

The `branch` and `model` field are supported as for ad hoc prompts.

### Output and debugging

For all of the above requests, the response is:

```
{"job_id":"c733610a-9714-430e-8d07-3941afd8e29c","status":"queued"}
```

When the job completes, you should see:
* Artifacts from the job in `artifacts/{datestamp}-{job_id}` - specifically, log output in `artifacts/20260811180005-c733610a-9714-430e-8d07-3941afd8e29c/output.txt`.
* Files written by the job in `workspaces/`
* All of the above is available by querying `curl http://localhost:8000/jobs/{job_id}`.

## Models in use

We have configured two providers and three models:

* Ollama - Qwen 2.5 0.5B
* Deepseek - Flash v4
* Deepseek - Pro v4

The Qwen model is quite underpowered so it is not recommended for daily coding, but it is suitable for testing Ollama connectivity. With sufficient hardware you can run a more powerful local model.

The Deepseek models require API keys. Flash is recommended for lightweight tasks, Pro for more heavy-duty tasks. Flash is the default.

## Tests

### Unit Tests

Run the unit tests for both services:

`scripts/test-unit.sh`

### Functional tests

Run the functional test suite, which exercises the API against throwaway
Postgres and Redis containers:

`scripts/test-functional.sh`

The script stands up throwaway `postgres-test` and `redis-test` containers,
applies all migrations (via the same `scripts/migrate.sh` path used in
production), boots the real API, and runs a [Karate](https://karate.io) suite
(`services/api/tests/functional/`) against it.

## Debugging

Test ollama connectivity from within the sp-agent container:

```
curl http://ollama:11434/api/generate -d '{
  "model": "qwen2.5:0.5b",
  "prompt": "Write a hello world poem",
  "stream": false
}'
```

Test opencode from within the sp-agent container:

```
opencode --dir /workspaces --model sp-ollama/qwen2.5:0.5b run "Write a poem about penguins to penguins.txt."
```

The poem should appear in `./workspaces/penguins.txt`.

Inspect the database:

```
docker exec -it sp-postgres psql -U sp_user -d software_press
```

Most useful is a query like `select * from jobs where id = '5271916F-456C-43C1-9B30-F85D57F238C6';`.
