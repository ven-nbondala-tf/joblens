"""Test helpers: API-shaped run dicts, a fake WorkspaceClient, scenario builders."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from databricks.sdk.service import jobs

from joblens import config

FIXTURES = Path(__file__).parent / "fixtures"
T0 = 1_700_000_000_000  # an arbitrary start, in ms
DAY = 86_400_000


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text())


def task_dict(
    key: str,
    *,
    seconds: float = 600,
    queue_s: float = 0,
    setup_s: float = 30,
    state: str = "TERMINATED",
    node_type: str | None = "i3.xlarge",
    workers: int | None = 4,
    autoscale: tuple[int, int] | None = None,
    spark_version: str = "15.4.x-scala2.12",
    engine: str | None = "STANDARD",
    availability: str | None = None,
    serverless: bool = False,
    env_key: str | None = None,
    sql_warehouse: str | None = None,
    start: int = T0,
    log_dest: str | None = None,
) -> dict[str, Any]:
    exec_s = max(seconds - setup_s, 0)
    t: dict[str, Any] = {
        "task_key": key,
        "run_id": abs(hash((key, start))) % 10**9,
        "state": {
            "life_cycle_state": state,
            "result_state": "SUCCESS" if state == "TERMINATED" else None,
        },
        "start_time": start,
        "setup_duration": int(setup_s * 1000),
        "execution_duration": int(exec_s * 1000),
        "cleanup_duration": 0,
        "queue_duration": int(queue_s * 1000),
        "notebook_task": {"notebook_path": f"/Repos/team/{key}"},
        "cluster_instance": {"cluster_id": f"cl-{key}"},
    }
    if state == "TERMINATED":
        t["end_time"] = start + int(seconds * 1000)
    if sql_warehouse:
        t.pop("notebook_task")
        t["sql_task"] = {"warehouse_id": sql_warehouse}
    elif serverless:
        if env_key:
            t["environment_key"] = env_key
    else:
        nc: dict[str, Any] = {"spark_version": spark_version}
        if node_type:
            nc["node_type_id"] = node_type
        if autoscale:
            nc["autoscale"] = {"min_workers": autoscale[0], "max_workers": autoscale[1]}
        elif workers is not None:
            nc["num_workers"] = workers
        if engine:
            nc["runtime_engine"] = engine
        if availability:
            nc["aws_attributes"] = {"availability": availability}
        if log_dest:
            nc["cluster_log_conf"] = {"volumes": {"destination": log_dest}}
        t["new_cluster"] = nc
    return t


def run_dict(
    run_id: int,
    *,
    job_id: int = 1,
    index: int = 0,
    tasks: list[dict[str, Any]] | None = None,
    result: str | None = "SUCCESS",
    life_cycle: str = "TERMINATED",
    commit: str | None = "aaa111",
    git_url: str | None = "https://github.com/acme/etl",
    wall_s: float | None = None,
    queue_s: float = 0,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    start = T0 + index * DAY
    tasks = tasks if tasks is not None else [task_dict("load", start=start)]
    total = (
        wall_s
        if wall_s is not None
        else queue_s
        + sum((t.get("setup_duration", 0) + t.get("execution_duration", 0)) / 1000 for t in tasks)
    )
    d: dict[str, Any] = {
        "run_id": run_id,
        "job_id": job_id,
        "run_name": "nightly",
        "run_page_url": f"https://example.cloud.databricks.com/#job/{job_id}/run/{run_id}",
        "start_time": start,
        "state": {"life_cycle_state": life_cycle, "result_state": result},
        "queue_duration": int(queue_s * 1000),
        "tasks": tasks,
    }
    if life_cycle == "TERMINATED":
        d["end_time"] = start + int(total * 1000)
        d["run_duration"] = int(total * 1000)
    if commit:
        d["git_source"] = {
            "git_url": git_url,
            "git_provider": "gitHub",
            "git_branch": "main",
            "git_snapshot": {"used_commit": commit},
        }
    if params:
        d["job_parameters"] = [{"name": k, "value": v} for k, v in params.items()]
    return d


class FakeJobs:
    def __init__(
        self, runs: list[dict[str, Any]], name: str = "nightly", deny: set[str] | None = None
    ):
        self.runs = {r["run_id"]: r for r in runs}
        self.name = name
        self.deny = deny or set()
        self.calls: list[str] = []

    def _check(self, op: str) -> None:
        self.calls.append(op)
        if op in self.deny:
            raise PermissionError(f"PERMISSION_DENIED: no access for {op}")

    def get(self, job_id: int, **_: Any) -> Any:
        self._check("get")
        return jobs.Job.from_dict({"job_id": job_id, "settings": {"name": self.name}})

    def get_run(self, run_id: int, **_: Any) -> Any:
        self._check("get_run")
        if run_id not in self.runs:
            raise KeyError(f"RESOURCE_DOES_NOT_EXIST: run {run_id}")
        return jobs.Run.from_dict(self.runs[run_id])

    def list_runs(
        self,
        job_id: int | None = None,
        completed_only: bool | None = None,
        start_time_from: int | None = None,
        limit: int | None = None,
        **_: Any,
    ) -> Any:
        self._check("list_runs")
        rows = [r for r in self.runs.values() if job_id is None or r.get("job_id") == job_id]
        if completed_only:
            rows = [r for r in rows if r["state"]["life_cycle_state"] == "TERMINATED"]
        if start_time_from:
            rows = [r for r in rows if r["start_time"] >= start_time_from]
        rows.sort(key=lambda r: r["start_time"], reverse=True)
        return iter(jobs.BaseRun.from_dict(r) for r in rows)


class FakeW:
    def __init__(self, runs: list[dict[str, Any]], **kw: Any):
        self.jobs = FakeJobs(runs, **kw)


def history(
    n: int = 10,
    *,
    base_s: float = 1200,
    jitter: tuple[float, ...] = (-20, 10, 0, 25, -10, 15, -25, 5, 0, 20),
    **kw: Any,
) -> list[dict[str, Any]]:
    """n successful baseline runs (run ids 1..n, oldest first)."""
    out = []
    for i in range(n):
        s = base_s + jitter[i % len(jitter)]
        kw2 = dict(kw)
        tasks = kw2.pop(
            "tasks_fn", lambda i, s: [task_dict("load", seconds=s, start=T0 + i * DAY)]
        )(i, s)
        out.append(run_dict(i + 1, index=i, tasks=tasks, **kw2))
    return out


@pytest.fixture(autouse=True)
def _clean_config(monkeypatch: pytest.MonkeyPatch) -> None:
    config.reset()
    for k in list(__import__("os").environ):
        if k.startswith("JOBLENS_"):
            monkeypatch.delenv(k, raising=False)
