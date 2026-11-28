import os
from typing import Union
from uuid import uuid4

import redis
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.db_layer import get_conn
from app.queue_redis import enqueue_job
from app.models import (
    CreateJobRequest,
    CreateJobResponse,
    HealthResponse,
    JobNotFoundResponse,
    JobResponse,
    JobTasksResponse,
    StatusResponse,
)

app = FastAPI()

redis_client = redis.Redis.from_url(os.environ["REDIS_URL"])


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    for err in errors:
        ctx = err.get("ctx")
        if ctx and "error" in ctx:
            ctx["error"] = str(ctx["error"])
    return JSONResponse(
        status_code=400,
        content={"detail": errors},
    )

@app.get("/", response_model=StatusResponse)
def root():
    return {"status": "ok"}


@app.get("/health", response_model=HealthResponse)
def health():
    return {
        "postgres": "configured",
        "redis": redis_client.ping(),
    }


@app.post("/jobs", response_model=CreateJobResponse)
def create_job(req: CreateJobRequest):
    job_id = str(uuid4())

    conn = get_conn()
    cur = conn.cursor()

    cur.execute(
        """
        INSERT INTO jobs (id, prompt, issue_number, repo, model, branch, type, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued')
        """,
        (job_id, req.prompt, req.issueNumber, req.repo, req.model, req.branch, req.type),
    )

    conn.commit()

    enqueue_job(job_id)

    return {
        "job_id": job_id,
        "status": "queued",
    }

@app.get("/jobs/{job_id}", response_model=Union[JobResponse, JobNotFoundResponse])
def get_job(job_id: str):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute(
        """
        SELECT
            id,
            prompt,
            status,
            artifact_path,
            error,
            pr_number,
            issue_number,
            repo,
            model,
            branch,
            type,
            parent_job_id,
            task_index
        FROM jobs
        WHERE id = %s
        """,
        (job_id,),
    )

    row = cur.fetchone()

    if not row:
        return {"error": "not found"}

    return {
        "id": row[0],
        "prompt": row[1],
        "status": row[2],
        "artifact_path": row[3],
        "error": row[4],
        "pr_number": row[5],
        "issue_number": row[6],
        "repo": row[7],
        "model": row[8],
        "branch": row[9],
        "type": row[10],
        "parent_job_id": row[11],
        "task_index": row[12],
    }


@app.get("/jobs/{job_id}/tasks", response_model=JobTasksResponse)
def get_job_tasks(job_id: str):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute(
        """
        SELECT
            id,
            prompt,
            status,
            artifact_path,
            error,
            parent_job_id,
            task_index,
            created_at,
            started_at,
            completed_at
        FROM jobs
        WHERE parent_job_id = %s
        ORDER BY task_index NULLS LAST, created_at
        """,
        (job_id,),
    )

    rows = cur.fetchall()

    return {
        "tasks": [
            {
                "id": row[0],
                "prompt": row[1],
                "status": row[2],
                "artifact_path": row[3],
                "error": row[4],
                "parent_job_id": row[5],
                "task_index": row[6],
                "created_at": row[7],
                "started_at": row[8],
                "completed_at": row[9],
            }
            for row in rows
        ]
    }
