from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app import config

REPO_PATTERN = r"^[\w.-]+/[\w.-]+$"
MODEL_PATTERN = r"^[\w.-]+/[\w.:-]+$"
BRANCH_PATTERN = r"^[\w][\w.-]*(/[\w][\w.-]*)*$"


class CreateJobRequest(BaseModel):
    repo: str = Field(pattern=REPO_PATTERN)
    prompt: Optional[str] = None
    issueNumber: Optional[int] = Field(default=None, gt=0)
    model: Optional[str] = Field(default=None, pattern=MODEL_PATTERN)
    branch: Optional[str] = Field(default=None, pattern=BRANCH_PATTERN)
    type: Literal["adHoc", "issueResolver", "issueArchitect", "planner"]

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not config.model_is_available(value):
            raise ValueError(f"model is unavailable: {value}")
        return value

    @field_validator("branch")
    @classmethod
    def validate_branch(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and (".." in value or "//" in value):
            raise ValueError("branch must not contain '..' or '//'")
        return value

    @model_validator(mode="after")
    def validate_type_and_fields(self):
        if self.type in ("adHoc", "planner"):
            if self.prompt is None:
                raise ValueError(f"{self.type} job requires a 'prompt'")
            if self.issueNumber is not None:
                raise ValueError(f"{self.type} job must not have an 'issueNumber'")
        elif self.type in ("issueResolver", "issueArchitect"):
            if self.issueNumber is None:
                raise ValueError(f"{self.type} job requires an 'issueNumber'")
            if self.prompt is not None:
                raise ValueError(f"{self.type} job must not have a 'prompt'")

        return self


class StatusResponse(BaseModel):
    status: str


class HealthResponse(BaseModel):
    postgres: str
    redis: bool


class CreateJobResponse(BaseModel):
    job_id: str
    status: str


class JobResponse(BaseModel):
    id: str
    prompt: Optional[str] = None
    status: str
    artifact_path: Optional[str] = None
    error: Optional[str] = None
    pr_number: Optional[int] = None
    issue_number: Optional[int] = None
    repo: str
    model: Optional[str] = None
    branch: Optional[str] = None
    type: str
    parent_job_id: Optional[str] = None
    task_index: Optional[int] = None


class JobNotFoundResponse(BaseModel):
    error: str


class JobTaskResponse(BaseModel):
    id: str
    prompt: Optional[str] = None
    status: str
    artifact_path: Optional[str] = None
    error: Optional[str] = None
    parent_job_id: Optional[str] = None
    task_index: Optional[int] = None
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class JobTasksResponse(BaseModel):
    tasks: list[JobTaskResponse]
