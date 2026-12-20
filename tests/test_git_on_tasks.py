"""Multi-task runs carry git_source on each task, not on the run."""

from databricks.sdk.service import jobs

from joblens.collectors.jobs import snapshot_run

from .conftest import run_dict, task_dict


def moved_to_tasks(commit="abc123"):
    d = run_dict(1, tasks=[task_dict("report"), task_dict("work")], commit=commit)
    git = d.pop("git_source")
    plain = {k: v for k, v in git.items() if k != "git_snapshot"}
    d["tasks"][0]["git_source"] = plain  # a task that ran from Git without a snapshot
    d["tasks"][1]["git_source"] = git
    return d


def test_commit_is_read_from_the_task_that_has_a_snapshot():
    s = snapshot_run(jobs.Run.from_dict(moved_to_tasks()))
    assert s.git_commit == "abc123"
    assert s.git_branch == "main" and s.git_url == "https://github.com/acme/etl"


def test_no_commit_when_no_task_has_one():
    d = moved_to_tasks()
    d["tasks"][1]["git_source"].pop("git_snapshot")
    s = snapshot_run(jobs.Run.from_dict(d))
    assert s.git_commit is None and s.git_branch == "main"


def test_run_level_git_source_still_works():
    s = snapshot_run(jobs.Run.from_dict(run_dict(1, commit="zzz999")))
    assert s.git_commit == "zzz999"
