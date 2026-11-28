import json
import re
from typing import Optional, Tuple

from app.queue_redis import Queue


class JobStrategy:
    def __init__(self, job_item):
        self.job_item = job_item
        self.git = job_item.git

    def setup_item_run(self):
        pass

    def build_prompt(self) -> str:
        return None

    def agent_name(self) -> str:
        return "build"

    def commits_changes(self) -> bool:
        return True

    def close_item_run(self, output: Optional[str] = None):
        pass

    def checkout_workspace_branch(self):
        branch = self.git.resolve_branch(self.job_item.job.branch)
        self.git.checkout_branch(branch)

    def reset_workspace(self):
        self.checkout_workspace_branch()


class AdHocPromptStrategy(JobStrategy):
    def setup_item_run(self):
        self.checkout_workspace_branch()

    def build_prompt(self) -> str:
        return self.job_item.job.prompt


class TaskStrategy(AdHocPromptStrategy):
    pass


class PlannerStrategy(JobStrategy):
    def __init__(self, job_item, db=None, queue=None):
        super().__init__(job_item)
        self.db = db if db is not None else job_item.db
        self.queue = queue if queue is not None else getattr(job_item, "queue", None)
        if self.queue is None:
            self.queue = Queue()

    @property
    def _job(self):
        return self.job_item.job

    def setup_item_run(self):
        self.checkout_workspace_branch()

    def agent_name(self) -> str:
        return "plan"

    def commits_changes(self) -> bool:
        return False

    def build_prompt(self) -> str:
        return (
            "You are planning a software engineering job. Do not write, modify, or commit any "
            "code, but inspect the repository as needed to understand the work. "
            "Break the job below into an ordered list of smaller, self-contained tasks, deciding "
            "how many tasks are needed and exactly what each task should do. Each task will be "
            "executed later, one at a time, by another agent, so include enough context for each "
            "task to be understood on its own.\n\n"
            'Respond with ONLY valid JSON in the form {"tasks": ["task 1", "task 2"]}. '
            "Do not include markdown fences, commentary, or any other text.\n\n"
            f"# Job\n\n{self._job.prompt}"
        )

    def close_item_run(self, output: Optional[str] = None):
        tasks = self.parse_tasks(output)
        if not tasks:
            raise Exception("planner produced no tasks")

        job = self._job
        for index, task_prompt in enumerate(tasks):
            task_id = self.db.create_task(
                parent_job_id=job.job_id,
                prompt=task_prompt,
                repo=job.repo,
                model=job.model,
                branch=job.branch,
                task_index=index,
            )
            self.queue.enqueue(task_id)

    @staticmethod
    def parse_tasks(output: Optional[str]):
        if not output or not output.strip():
            return []

        text = output.strip()
        fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.IGNORECASE | re.DOTALL)
        if fenced:
            text = fenced.group(1).strip()

        candidates = [text]
        for pattern in (r"\[.*\]", r"\{.*\}"):
            match = re.search(pattern, text, re.DOTALL)
            if match:
                candidates.append(match.group(0))

        for candidate in candidates:
            try:
                data = json.loads(candidate)
            except (TypeError, ValueError):
                continue
            tasks = PlannerStrategy._coerce_tasks(data)
            if tasks:
                return tasks

        tasks = []
        for line in text.splitlines():
            match = re.match(r"^\s*(?:[-*]|\d+[.)])\s+(.+?)\s*$", line)
            if match:
                tasks.append(match.group(1))
        return tasks

    @staticmethod
    def _coerce_tasks(data):
        if isinstance(data, dict):
            data = data.get("tasks") or data.get("plan") or data.get("task")

        if isinstance(data, str):
            value = data.strip()
            return [value] if value else []

        if not isinstance(data, list):
            return []

        tasks = []
        for item in data:
            if isinstance(item, str):
                value = item.strip()
            elif isinstance(item, dict):
                value = item.get("task") or item.get("prompt") or item.get("description") or ""
                value = str(value).strip()
            else:
                continue
            if value:
                tasks.append(value)
        return tasks


class IssueResolveStrategy(JobStrategy):
    def __init__(self, job_item, gh=None, git=None, db=None):
        super().__init__(job_item)
        self.gh = gh if gh is not None else job_item.gh
        self.git = git if git is not None else job_item.git
        self.db = db if db is not None else job_item.db
        self.issue = None
        self.branch = None
        self.base_branch = None

    @property
    def _job(self):
        return self.job_item.job

    @property
    def _issue(self):
        if self.issue is None:
            self.issue = self.fetch_issue(self._job.issue_number)
        return self.issue

    def fetch_issue(self, issue_number: int) -> dict:
        return self.gh.fetch_issue(issue_number)

    def create_branch(self, branch: str, base: str) -> Tuple[str, str]:
        return self.git.create_branch(branch, base)

    def push_to_origin(self, branch: str):
        self.git.push_to_origin(branch)

    def checkout_branch(self, branch: str):
        self.git.checkout_branch(branch)

    def create_pull_request(
        self,
        branch: str,
        base_branch: str,
        title: str,
        issue_number: Optional[int],
    ) -> Optional[int]:
        return self.gh.create_pull_request(branch, base_branch, title, issue_number)

    def record_pr_number(self, pr_number: int):
        self.db.record_pr_number(self._job.job_id, pr_number)

    def setup_item_run(self):
        base = self.git.resolve_branch(self._job.branch)
        branch = self.branch_name_for_issue(self._issue["title"])
        (self.base_branch, self.branch) = self.create_branch(branch, base)

    def build_prompt(self) -> str:
        return (
            "A GitHub issue has been filed against this repository - the body and comments are below. "
            "Please resolve it by making the necessary changes to the code. "
            "The changes will be committed and a pull request will be created for them.\n\n"
            f"# GitHub Issue #{self._job.issue_number}\n\n"
            f"{self._format_issue_text(self._issue)}"
        )

    def close_item_run(self, output: Optional[str] = None):
        self.push_to_origin(self.branch)

        title = self._issue["title"]
        pr_number = self.create_pull_request(
            self.branch, self.base_branch, title, self._job.issue_number
        )
        if pr_number is not None:
            self.record_pr_number(pr_number)

    @staticmethod
    def _format_issue_text(issue: dict) -> str:
        output = ""
        output += f"Title: {issue['title']}\n"
        output += f"Body: {issue['body']}\n"

        if issue["comments"]:
            output += "Comments\n"
            for comment in issue["comments"]:
                output += comment["body"]

        return output

    @staticmethod
    def _build_prompt(issue_number: int, issue_text: str) -> str:
        return (
            "A GitHub issue has been filed against this repository - the body and comments are below. "
            "Please resolve it by making the necessary changes to the code. "
            "The changes will be committed and a pull request will be created for them.\n\n"
            f"# GitHub Issue #{issue_number}\n\n"
            f"{issue_text}"
        )

    @staticmethod
    def branch_name_for_issue(issue_title: str) -> str:
        kebab = re.sub(r"[^a-z0-9]+", "-", issue_title.lower()).strip("-")
        return f"feature/{kebab}"


class IssueArchitectStrategy(JobStrategy):
    def __init__(self, job_item, gh=None, git=None, db=None):
        super().__init__(job_item)
        self.gh = gh if gh is not None else job_item.gh
        self.git = git if git is not None else job_item.git
        self.db = db if db is not None else job_item.db
        self.issue = None

    @property
    def _job(self):
        return self.job_item.job

    @property
    def _issue(self):
        if self.issue is None:
            self.issue = self.gh.fetch_issue(self._job.issue_number)
        return self.issue

    def setup_item_run(self):
        self.checkout_workspace_branch()

    def commits_changes(self) -> bool:
        return False

    def build_prompt(self) -> str:
        return (
            "A GitHub issue has been filed against this repository - the body and comments are below. "
            "Research the codebase and propose an implementation approach to resolve it. "
            "Do not write or commit any code. Instead, describe the approach you would take, "
            "the files you would modify, and any trade-offs to consider.\n\n"
            f"# GitHub Issue #{self._job.issue_number}\n\n"
            f"{IssueResolveStrategy._format_issue_text(self._issue)}"
        )

    def close_item_run(self, output: Optional[str] = None):
        if output:
            self.gh.create_issue_comment(self._job.issue_number, output)
