import os
import tempfile
from pathlib import Path

from app import config
from app.command_runner import CommandRunner
from app.db import Db
from app.GithubClient import GithubClient
from app.GitClient import GitClient
from app.JobStrategy import (
    AdHocPromptStrategy,
    IssueArchitectStrategy,
    IssueResolveStrategy,
    JobStrategy,
    PlannerStrategy,
    TaskStrategy,
)
from app.models import Job
from app.queue_redis import Queue

class JobItem:
    def __init__(self, job: Job, gh=None, git=None, command_runner=None, db=None, queue=None):
        self.job = job

        if job.model is not None and not config.model_is_available(job.model):
            raise Exception(f"model is unavailable: {job.model}")

        self.workspace_dir = self._validate_repo(job.repo)
        self.command_runner = command_runner or CommandRunner(str(self.workspace_dir))
        self.command_runner.working_dir = str(self.workspace_dir)
        self.gh = gh or GithubClient(self.command_runner)
        self.git = git or GitClient(self.command_runner)
        self.db = db or Db()
        self.queue = queue or Queue()

        self.strategy = self._build_strategy()

    @property
    def model(self) -> str:
        return self.job.model or config.opencode_model()

    def _build_strategy(self) -> JobStrategy:
        if self.job.type == "adHoc":
            return AdHocPromptStrategy(self)
        if self.job.type == "issueResolver":
            return IssueResolveStrategy(self, gh=self.gh, git=self.git, db=self.db)
        if self.job.type == "issueArchitect":
            return IssueArchitectStrategy(self, gh=self.gh, git=self.git, db=self.db)
        if self.job.type == "planner":
            return PlannerStrategy(self, db=self.db, queue=self.queue)
        if self.job.type == "task":
            return TaskStrategy(self)
        raise Exception(f"unknown job type: {self.job.type}")

    def try_stage_changes(self) -> bool:
        return self.git.try_stage_changes()

    def commit_changes(self):
        self.git.commit_changes()

    def run_prompt(self, prompt: str, agent: str = "build"):
        fd, prompt_path = tempfile.mkstemp(prefix="opencode-prompt-", suffix=".md")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as prompt_file:
                prompt_file.write(prompt)

            result = self.command_runner.run(
                [
                    "opencode",
                    "--dir", self.command_runner.working_dir,
                    "--model", self.model,
                    "run",
                    "--agent", agent,
                    "Follow the instructions in the attached prompt file.",
                    "-f", prompt_path,
                ]
            )
            return result.stdout if result is not None else None
        finally:
            try:
                os.unlink(prompt_path)
            except OSError:
                pass

    def run(self):
        self.strategy.setup_item_run()
        prompt = self.strategy.build_prompt()
        self.command_runner.output_file.write(f"****\nPrompt: {prompt}\n****\n")

        output = self.run_prompt(prompt, agent=self.strategy.agent_name())

        if self.strategy.commits_changes():
            if self.try_stage_changes():
                self.commit_changes()
                self.strategy.close_item_run(output)
            else:
                # TODO: proper logging framework, this access pattern kind of sucks
                self.command_runner.output_file.write("No changes staged; skipping commit and pull request.\n")
        else:
            self.strategy.close_item_run(output)

        self.strategy.reset_workspace()

    @staticmethod
    def _workspace_dir(repo: str) -> Path:
        return config.WORKSPACES_ROOT / repo

    @classmethod
    def _validate_repo(cls, repo: str) -> Path:
        if not repo:
            raise Exception("repo is required")
        workspace_dir = cls._workspace_dir(repo)
        if not workspace_dir.is_dir():
            raise Exception(f"repo directory not found on disk: {workspace_dir}")
        return workspace_dir
