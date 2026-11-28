import pytest

from app.models import Job
from app.JobStrategy import (
    AdHocPromptStrategy,
    IssueArchitectStrategy,
    IssueResolveStrategy,
    PlannerStrategy,
    TaskStrategy,
)

from tests.conftest import make_db, make_gh, make_git


def make_job(**overrides):
    defaults = dict(job_id="abc-123", prompt=None, issue_number=42, type="issueResolver")
    defaults.update(overrides)
    return Job(**defaults)


def make_job_item(mocker, job, gh=None, git=None, db=None):
    job_item = mocker.Mock()
    job_item.job = job
    job_item.gh = gh if gh is not None else make_gh(mocker)
    job_item.git = git if git is not None else make_git(mocker)
    job_item.db = db if db is not None else make_db(mocker)
    return job_item


def make_strategy(mocker, job=None, gh=None, git=None, db=None):
    job_item = make_job_item(mocker, job if job is not None else make_job(), gh=gh, git=git, db=db)
    return IssueResolveStrategy(job_item)


def make_architect_strategy(mocker, job=None, gh=None, git=None, db=None):
    job_item = make_job_item(
        mocker,
        job if job is not None else make_job(type="issueArchitect"),
        gh=gh,
        git=git,
        db=db,
    )
    return IssueArchitectStrategy(job_item)


def test_build_prompt():
    prompt = IssueResolveStrategy._build_prompt(42, "the body")
    assert "# GitHub Issue #42" in prompt
    assert "the body" in prompt


def test_format_issue_text():
    issue = {
        "number": 42,
        "title": "Refactor things",
        "body": "Please refactor.",
        "comments": [{"body": "First comment"}, {"body": "Second comment"}],
    }

    text = IssueResolveStrategy._format_issue_text(issue)

    assert "Title: Refactor things" in text
    assert "Body: Please refactor." in text
    assert "Comments" in text
    assert "First comment" in text
    assert "Second comment" in text


def test_format_issue_text_without_comments():
    issue = {"number": 42, "title": "Refactor things", "body": "Please refactor.", "comments": []}

    text = IssueResolveStrategy._format_issue_text(issue)

    assert "Title: Refactor things" in text
    assert "Body: Please refactor." in text
    assert "Comments" not in text


def test_branch_name_for_issue():
    assert IssueResolveStrategy.branch_name_for_issue("Add the Bitter Lesson") == "feature/add-the-bitter-lesson"
    assert IssueResolveStrategy.branch_name_for_issue("  Fix  This   Bug  ") == "feature/fix-this-bug"
    assert IssueResolveStrategy.branch_name_for_issue("Needs: Proper Casing!") == "feature/needs-proper-casing"


def test_adhoc_prompt_strategy_checks_out_workspace_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    job = make_job(prompt="write hello world", type="adHoc", issue_number=None)
    job_item = make_job_item(mocker, job, gh=gh, git=git)

    strategy = AdHocPromptStrategy(job_item)

    strategy.setup_item_run()
    assert strategy.build_prompt() == "write hello world"
    assert strategy.commits_changes()

    git.resolve_branch.assert_called_once_with(None)
    git.checkout_branch.assert_called_once_with("main")
    gh.fetch_issue.assert_not_called()
    git.create_branch.assert_not_called()
    git.push_to_origin.assert_not_called()
    gh.create_pull_request.assert_not_called()


def test_adhoc_prompt_strategy_checks_out_requested_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    job = make_job(prompt="write hello world", type="adHoc", issue_number=None, branch="develop")
    job_item = make_job_item(mocker, job, gh=gh, git=git)

    strategy = AdHocPromptStrategy(job_item)

    strategy.setup_item_run()

    git.resolve_branch.assert_called_once_with("develop")
    git.checkout_branch.assert_called_once_with("develop")


def test_adhoc_prompt_strategy_reset_checks_out_workspace_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    job = make_job(prompt="write hello world", type="adHoc", issue_number=None)
    job_item = make_job_item(mocker, job, gh=gh, git=git)

    strategy = AdHocPromptStrategy(job_item)

    strategy.reset_workspace()

    git.resolve_branch.assert_called_once_with(None)
    git.checkout_branch.assert_called_once_with("main")


def test_fetch_issue_delegates_to_gh(mocker):
    gh = make_gh(mocker)
    strategy = make_strategy(mocker, gh=gh)

    issue = strategy.fetch_issue(42)

    gh.fetch_issue.assert_called_once_with(42)
    assert issue is gh.fetch_issue.return_value


def test_create_branch_delegates_to_git(mocker):
    git = make_git(mocker)
    strategy = make_strategy(mocker, git=git)

    result = strategy.create_branch("feature/x", "main")

    git.create_branch.assert_called_once_with("feature/x", "main")
    assert result is git.create_branch.return_value


def test_push_to_origin_delegates_to_git(mocker):
    git = make_git(mocker)
    strategy = make_strategy(mocker, git=git)

    strategy.push_to_origin("feature/x")

    git.push_to_origin.assert_called_once_with("feature/x")


def test_checkout_branch_delegates_to_git(mocker):
    git = make_git(mocker)
    strategy = make_strategy(mocker, git=git)

    strategy.checkout_branch("main")

    git.checkout_branch.assert_called_once_with("main")


def test_create_pull_request_delegates_to_gh(mocker):
    gh = make_gh(mocker)
    strategy = make_strategy(mocker, gh=gh)

    pr_number = strategy.create_pull_request("feature/x", "main", "title", 42)

    gh.create_pull_request.assert_called_once_with("feature/x", "main", "title", 42)
    assert pr_number is gh.create_pull_request.return_value


def test_record_pr_number_delegates_to_db(mocker):
    db = make_db(mocker)
    strategy = make_strategy(mocker, db=db)

    strategy.record_pr_number(99)

    db.record_pr_number.assert_called_once_with("abc-123", 99)


def test_issue_resolve_setup_item_run_creates_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    strategy = make_strategy(mocker, gh=gh, git=git)

    strategy.setup_item_run()

    gh.fetch_issue.assert_called_once_with(42)
    git.create_branch.assert_called_once_with("feature/fix-the-bug", "main")
    assert strategy.base_branch == "main"
    assert strategy.branch == "feature/fix-the-bug"


def test_issue_resolve_setup_item_run_uses_requested_branch_as_base(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    git.create_branch.side_effect = lambda branch, base: (base, branch)
    job = make_job(branch="develop")
    strategy = make_strategy(mocker, gh=gh, git=git, job=job)

    strategy.setup_item_run()

    gh.fetch_issue.assert_called_once_with(42)
    git.create_branch.assert_called_once_with("feature/fix-the-bug", "develop")
    assert strategy.base_branch == "develop"
    assert strategy.branch == "feature/fix-the-bug"


def test_issue_resolve_build_prompt_from_issue(mocker):
    gh = make_gh(mocker)
    strategy = make_strategy(mocker, gh=gh)

    prompt = strategy.build_prompt()

    gh.fetch_issue.assert_called_once_with(42)
    assert "# GitHub Issue #42" in prompt
    assert "Title: Fix the bug" in prompt
    assert "the issue" in prompt


def test_issue_resolve_close_item_run_creates_pr(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    db = make_db(mocker)
    strategy = make_strategy(mocker, gh=gh, git=git, db=db)

    strategy.setup_item_run()
    strategy.close_item_run()

    git.push_to_origin.assert_called_once_with("feature/fix-the-bug")
    gh.create_pull_request.assert_called_once_with("feature/fix-the-bug", "main", "Fix the bug", 42)
    db.record_pr_number.assert_called_once_with("abc-123", 99)
    git.checkout_branch.assert_not_called()


def test_issue_resolve_reset_workspace_checks_out_base_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    strategy = make_strategy(mocker, gh=gh, git=git)

    strategy.setup_item_run()
    strategy.reset_workspace()

    git.checkout_branch.assert_called_once_with("main")


def test_issue_resolve_reset_workspace_checks_out_requested_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    job = make_job(branch="develop")
    strategy = make_strategy(mocker, gh=gh, git=git, job=job)

    strategy.setup_item_run()
    strategy.reset_workspace()

    git.checkout_branch.assert_called_once_with("develop")


def test_issue_architect_setup_item_run_checks_out_workspace_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    strategy = make_architect_strategy(mocker, gh=gh, git=git)

    strategy.setup_item_run()

    gh.fetch_issue.assert_not_called()
    git.create_branch.assert_not_called()
    git.checkout_branch.assert_called_once_with("main")


def test_issue_architect_setup_item_run_checks_out_requested_branch(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    job = make_job(type="issueArchitect", branch="develop")
    strategy = make_architect_strategy(mocker, gh=gh, git=git, job=job)

    strategy.setup_item_run()

    git.resolve_branch.assert_called_once_with("develop")
    git.checkout_branch.assert_called_once_with("develop")


def test_issue_architect_does_not_commit_changes(mocker):
    strategy = make_architect_strategy(mocker)

    assert strategy.commits_changes() is False


def test_issue_architect_build_prompt_from_issue(mocker):
    gh = make_gh(mocker)
    strategy = make_architect_strategy(mocker, gh=gh)

    prompt = strategy.build_prompt()

    gh.fetch_issue.assert_called_once_with(42)
    assert "# GitHub Issue #42" in prompt
    assert "Title: Fix the bug" in prompt
    assert "the issue" in prompt
    assert "Do not write or commit any code" in prompt


def test_issue_architect_close_item_run_posts_comment_with_output(mocker):
    gh = make_gh(mocker)
    git = make_git(mocker)
    strategy = make_architect_strategy(mocker, gh=gh, git=git)

    strategy.close_item_run(output="Proposed approach: refactor the parser.")

    gh.create_issue_comment.assert_called_once_with(
        42, "Proposed approach: refactor the parser."
    )
    git.push_to_origin.assert_not_called()
    gh.create_pull_request.assert_not_called()


def test_issue_architect_close_item_run_skips_comment_when_no_output(mocker):
    gh = make_gh(mocker)
    strategy = make_architect_strategy(mocker, gh=gh)

    strategy.close_item_run(output=None)
    strategy.close_item_run(output="")

    gh.create_issue_comment.assert_not_called()


def make_planner_strategy(mocker, job=None, db=None, queue=None):
    job_item = make_job_item(
        mocker,
        job if job is not None else make_job(prompt="build a feature", type="planner", issue_number=None),
        db=db,
    )
    return PlannerStrategy(
        job_item,
        db=db if db is not None else job_item.db,
        queue=queue if queue is not None else mocker.Mock(),
    )


def test_planner_build_prompt_includes_original_prompt(mocker):
    strategy = make_planner_strategy(
        mocker, job=make_job(prompt="add a CLI", type="planner", issue_number=None)
    )

    prompt = strategy.build_prompt()

    assert "add a CLI" in prompt
    assert '{"tasks"' in prompt
    assert "Do not write, modify, or commit any code" in prompt


def test_planner_checks_out_workspace_branch(mocker):
    git = make_git(mocker)
    job = make_job(prompt="build a feature", type="planner", issue_number=None, branch="develop")
    job_item = make_job_item(mocker, job, git=git)

    strategy = PlannerStrategy(job_item, queue=mocker.Mock())
    strategy.setup_item_run()

    git.resolve_branch.assert_called_once_with("develop")
    git.checkout_branch.assert_called_once_with("develop")


def test_planner_does_not_commit_and_uses_plan_agent(mocker):
    strategy = make_planner_strategy(mocker)

    assert strategy.commits_changes() is False
    assert strategy.agent_name() == "plan"


def test_parse_tasks_reads_json_object(mocker):
    output = '{"tasks": ["write the parser", "add tests"]}'

    assert PlannerStrategy.parse_tasks(output) == ["write the parser", "add tests"]


def test_parse_tasks_reads_json_array(mocker):
    assert PlannerStrategy.parse_tasks('["one", "two"]') == ["one", "two"]


def test_parse_tasks_reads_fenced_json(mocker):
    output = 'Here you go:\n```json\n{"tasks": ["one", "two"]}\n```'

    assert PlannerStrategy.parse_tasks(output) == ["one", "two"]


def test_parse_tasks_reads_task_objects(mocker):
    output = '{"tasks": [{"task": "one"}, {"description": "two"}]}'

    assert PlannerStrategy.parse_tasks(output) == ["one", "two"]


def test_parse_tasks_falls_back_to_numbered_list(mocker):
    output = "1. write the parser\n2. add tests"

    assert PlannerStrategy.parse_tasks(output) == ["write the parser", "add tests"]


def test_parse_tasks_returns_empty_for_missing_output(mocker):
    assert PlannerStrategy.parse_tasks(None) == []
    assert PlannerStrategy.parse_tasks("") == []


def test_planner_close_item_run_creates_and_enqueues_tasks_in_order(mocker):
    db = make_db(mocker)
    db.create_task.side_effect = ["task-1", "task-2"]
    queue = mocker.Mock()
    job = make_job(
        prompt="build a feature",
        type="planner",
        issue_number=None,
        repo="shaisachs/laws-of-software",
        model="deepseek/deepseek-v4-pro",
        branch="develop",
    )
    strategy = make_planner_strategy(mocker, job=job, db=db, queue=queue)

    strategy.close_item_run('{"tasks": ["do first", "do second"]}')

    assert db.create_task.call_args_list[0].kwargs == {
        "parent_job_id": "abc-123",
        "prompt": "do first",
        "repo": "shaisachs/laws-of-software",
        "model": "deepseek/deepseek-v4-pro",
        "branch": "develop",
        "task_index": 0,
    }
    assert db.create_task.call_args_list[1].kwargs == {
        "parent_job_id": "abc-123",
        "prompt": "do second",
        "repo": "shaisachs/laws-of-software",
        "model": "deepseek/deepseek-v4-pro",
        "branch": "develop",
        "task_index": 1,
    }
    assert queue.enqueue.call_args_list[0].args == ("task-1",)
    assert queue.enqueue.call_args_list[1].args == ("task-2",)


def test_planner_close_item_run_raises_when_no_tasks(mocker):
    strategy = make_planner_strategy(mocker)

    with pytest.raises(Exception, match="planner produced no tasks"):
        strategy.close_item_run("I could not break this down.")


def test_task_strategy_behaves_like_adhoc_prompt(mocker):
    job = make_job(prompt="do one part", type="task", issue_number=None)
    job_item = make_job_item(mocker, job)
    strategy = TaskStrategy(job_item)

    assert isinstance(strategy, AdHocPromptStrategy)
    assert strategy.build_prompt() == "do one part"
    assert strategy.commits_changes() is True
    assert strategy.agent_name() == "build"
