"""Jobs API collector (Tier 0): runs, tasks, compute, git commit, parameters.

Every field access is defensive: older or newer SDK versions may not have a field, and the
API leaves many fields unset. A missing field becomes a default, never an exception.
"""

from __future__ import annotations

import logging
from typing import Any

from ..models import RunSnapshot, TaskSnapshot

log = logging.getLogger("joblens")

Limitations = list[str]

_TASK_TYPES = (
    "notebook_task",
    "spark_python_task",
    "python_wheel_task",
    "spark_jar_task",
    "spark_submit_task",
    "sql_task",
    "dbt_task",
    "pipeline_task",
    "run_job_task",
    "condition_task",
    "for_each_task",
)


def _val(x: Any) -> str | None:
    """Enum or plain value to a string."""
    if x is None:
        return None
    v = getattr(x, "value", x)
    return str(v)


def _ms_to_s(x: Any) -> float | None:
    if x is None:
        return None
    try:
        return float(x) / 1000.0
    except (TypeError, ValueError):
        return None


def _get(obj: Any, *path: str) -> Any:
    cur = obj
    for p in path:
        if cur is None:
            return None
        cur = getattr(cur, p, None)
    return cur


def _str_map(m: Any) -> dict[str, str]:
    if not isinstance(m, dict):
        return {}
    return {str(k): str(v) for k, v in m.items()}


def _task_type(task: Any) -> tuple[str, str | None]:
    for t in _TASK_TYPES:
        sub = getattr(task, t, None)
        if sub is not None:
            path = (
                getattr(sub, "notebook_path", None)
                or getattr(sub, "python_file", None)
                or getattr(sub, "package_name", None)
            )
            return t.removesuffix("_task"), (str(path) if path else None)
    return "unknown", None


def _availability(spec: Any) -> str | None:
    for attr in ("aws_attributes", "azure_attributes", "gcp_attributes"):
        a = getattr(spec, attr, None)
        if a is not None and getattr(a, "availability", None) is not None:
            return _val(a.availability)
    return None


def cluster_attrs(spec: Any) -> dict[str, str]:
    """Comparable attributes of a new_cluster spec."""
    out: dict[str, str] = {}
    if spec is None:
        return out
    if getattr(spec, "node_type_id", None):
        out["node_type"] = str(spec.node_type_id)
    driver = getattr(spec, "driver_node_type_id", None) or getattr(spec, "node_type_id", None)
    if driver:
        out["driver_node_type"] = str(driver)
    auto = getattr(spec, "autoscale", None)
    if auto is not None:
        out["workers"] = f"autoscale {auto.min_workers}-{auto.max_workers}"
    elif getattr(spec, "num_workers", None) is not None:
        out["workers"] = f"fixed {spec.num_workers}"
    if getattr(spec, "spark_version", None):
        out["spark_version"] = str(spec.spark_version)
    engine = _val(getattr(spec, "runtime_engine", None))
    if engine:
        out["photon"] = "true" if engine.upper() == "PHOTON" else "false"
    elif out.get("spark_version", "").endswith("photon-scala2.12"):
        out["photon"] = "true"
    avail = _availability(spec)
    if avail:
        out["availability"] = avail
    return out


def _log_dest(spec: Any) -> str | None:
    """Cluster log delivery destination (Volumes or DBFS), or None."""
    conf = getattr(spec, "cluster_log_conf", None)
    for kind in ("volumes", "dbfs"):
        dest = _val(_get(conf, kind, "destination"))
        if dest:
            return dest
    return None


def _resolve_task_compute(
    task: Any, job_clusters: dict[str, Any], environments: dict[str, Any], run_perf: str | None
) -> tuple[str, dict[str, str], str | None, str | None]:
    """Return (compute_kind, attrs, cluster_id, log_dest) for one task."""
    cluster_id = _get(task, "cluster_instance", "cluster_id")
    new_cluster = getattr(task, "new_cluster", None)
    jc_key = getattr(task, "job_cluster_key", None)
    if new_cluster is None and jc_key and jc_key in job_clusters:
        new_cluster = job_clusters[jc_key]
    if new_cluster is not None:
        return "classic", cluster_attrs(new_cluster), cluster_id, _log_dest(new_cluster)
    existing = getattr(task, "existing_cluster_id", None)
    if existing:
        return (
            "classic",
            {"existing_cluster_id": str(existing)},
            cluster_id or str(existing),
            None,
        )
    if getattr(task, "sql_task", None) is not None:
        wh = _get(task, "sql_task", "warehouse_id")
        return "warehouse", ({"warehouse_id": str(wh)} if wh else {}), None, None
    attrs: dict[str, str] = {}
    env_key = getattr(task, "environment_key", None)
    if env_key and env_key in environments:
        ver = _get(environments[env_key], "environment_version")
        if ver:
            attrs["environment_version"] = str(ver)
    perf = _val(getattr(task, "effective_performance_target", None)) or run_perf
    if perf:
        attrs["performance_target"] = perf
    # No cluster of any kind on a notebook, Python or wheel task means serverless compute.
    return "serverless", attrs, cluster_id, None


def _git_of(run: Any) -> tuple[Any, Any]:
    """The Git source of a run and the commit it used.

    A single-task run carries ``git_source`` itself. In a multi-task run the Jobs API puts it on
    each task instead, and only the tasks that ran from Git have a ``git_snapshot``.
    """
    candidates = [getattr(run, "git_source", None)] + [
        getattr(t, "git_source", None) for t in (getattr(run, "tasks", None) or [])
    ]
    first = next((g for g in candidates if g is not None), None)
    for g in candidates:
        commit = _get(g, "git_snapshot", "used_commit") or getattr(g, "git_commit", None)
        if commit:
            return g, commit
    return first, None


def _task_snapshot(
    task: Any, job_clusters: dict[str, Any], environments: dict[str, Any], run_perf: str | None
) -> TaskSnapshot:
    ttype, path = _task_type(task)
    state = getattr(task, "state", None)
    lcs = _val(_get(state, "life_cycle_state"))
    rs = _val(_get(state, "result_state"))
    setup = _ms_to_s(getattr(task, "setup_duration", None)) or 0.0
    execu = _ms_to_s(getattr(task, "execution_duration", None)) or 0.0
    clean = _ms_to_s(getattr(task, "cleanup_duration", None)) or 0.0
    dur: float | None = setup + execu + clean
    if not dur:
        dur = _ms_to_s(getattr(task, "run_duration", None))
    start, end = getattr(task, "start_time", None), getattr(task, "end_time", None)
    if not dur and start and end and end > start:
        dur = (end - start) / 1000.0
    kind, attrs, cid, log_dest = _resolve_task_compute(task, job_clusters, environments, run_perf)
    params: dict[str, str] = {}
    params.update(_str_map(_get(task, "notebook_task", "base_parameters")))
    rv = _get(task, "resolved_values", "notebook_task", "base_parameters")
    params.update(_str_map(rv))
    return TaskSnapshot(
        task_key=str(task.task_key),
        run_id=getattr(task, "run_id", None),
        task_type=ttype,
        source_path=path,
        life_cycle_state=lcs,
        result_state=rs,
        start_ms=start or None,
        end_ms=end or None,
        duration_s=dur or None,
        queue_s=_ms_to_s(getattr(task, "queue_duration", None)) or 0.0,
        setup_s=setup,
        compute_kind=kind,
        compute=attrs,
        cluster_id=str(cid) if cid else None,
        log_dest=log_dest,
        attempt=int(getattr(task, "attempt_number", 0) or 0),
        params=params,
        completed=(lcs == "TERMINATED"),
    )


def snapshot_run(run: Any, job_name: str = "") -> RunSnapshot:
    """Reduce an SDK Run (or BaseRun) to a RunSnapshot. Never raises on missing fields."""
    job_clusters = {
        jc.job_cluster_key: jc.new_cluster
        for jc in (getattr(run, "job_clusters", None) or [])
        if getattr(jc, "new_cluster", None) is not None
    }
    environments: dict[str, Any] = {}
    run_perf = _val(getattr(run, "effective_performance_target", None))
    state = getattr(run, "state", None)
    lcs = _val(_get(state, "life_cycle_state"))
    rs = _val(_get(state, "result_state"))
    start, end = getattr(run, "start_time", None), getattr(run, "end_time", None)
    wall = _ms_to_s(getattr(run, "run_duration", None))
    if not wall and start and end and end > start:
        wall = (end - start) / 1000.0
    git, commit = _git_of(run)
    params = {
        str(getattr(p, "name", "")): str(getattr(p, "value", None) or getattr(p, "default", ""))
        for p in (getattr(run, "job_parameters", None) or [])
        if getattr(p, "name", None)
    }
    tasks = [
        _task_snapshot(t, job_clusters, environments, run_perf)
        for t in (getattr(run, "tasks", None) or [])
    ]
    return RunSnapshot(
        run_id=int(run.run_id),
        job_id=getattr(run, "job_id", None),
        job_name=job_name or str(getattr(run, "run_name", "") or ""),
        life_cycle_state=lcs,
        result_state=rs,
        in_progress=(lcs not in (None, "TERMINATED", "SKIPPED", "INTERNAL_ERROR")),
        start_ms=start or None,
        end_ms=end or None,
        wall_s=wall or None,
        queue_s=_ms_to_s(getattr(run, "queue_duration", None)) or 0.0,
        setup_s=_ms_to_s(getattr(run, "setup_duration", None)) or 0.0,
        tasks=tasks,
        git_commit=str(commit) if commit else None,
        git_url=_get(git, "git_url"),
        git_branch=_get(git, "git_branch"),
        job_params=params,
        performance_target=run_perf,
        run_page_url=getattr(run, "run_page_url", None),
    )


def _apply_job_environments(snap: RunSnapshot, job: Any) -> None:
    """Fill serverless environment versions from the job definition when the run lacks them."""
    envs = {
        e.environment_key: e
        for e in (_get(job, "settings", "environments") or [])
        if getattr(e, "environment_key", None)
    }
    if not envs:
        return
    tasks_def = {t.task_key: t for t in (_get(job, "settings", "tasks") or [])}
    for t in snap.tasks:
        if t.compute_kind != "serverless" or "environment_version" in t.compute:
            continue
        key = getattr(tasks_def.get(t.task_key), "environment_key", None)
        ver = _get(envs.get(key), "spec", "environment_version") if key else None
        if ver:
            t.compute["environment_version"] = str(ver)


def get_job(w: Any, job_id: int) -> tuple[Any | None, Limitations]:
    try:
        return w.jobs.get(job_id=job_id), []
    except Exception as e:  # noqa: BLE001 - collectors never raise
        return None, [f"Could not read the job definition: {_short(e)}"]


def get_run(w: Any, run_id: int, job: Any | None = None) -> tuple[RunSnapshot | None, Limitations]:
    try:
        # Resolved values carry the task parameters after {{...}} references are filled in.
        run = w.jobs.get_run(run_id=run_id, include_resolved_values=True)
    except TypeError:
        try:
            run = w.jobs.get_run(run_id=run_id)  # an SDK without include_resolved_values
        except Exception as e:  # noqa: BLE001
            return None, [f"Could not read run {run_id}: {_short(e)}"]
    except Exception as e:  # noqa: BLE001
        return None, [f"Could not read run {run_id}: {_short(e)}"]
    name = str(_get(job, "settings", "name") or "")
    try:
        snap = snapshot_run(run, name)
        if job is not None:
            _apply_job_environments(snap, job)
        return snap, []
    except Exception as e:  # noqa: BLE001
        return None, [f"Could not parse run {run_id}: {_short(e)}"]


def list_run_ids(
    w: Any,
    job_id: int,
    *,
    limit: int,
    since_ms: int | None = None,
    exclude: set[int] | None = None,
    only_success: bool = True,
    before_ms: int | None = None,
) -> tuple[list[int], Limitations]:
    """Newest-first run ids for a job. Filters to successful, completed runs by default."""
    exclude = exclude or set()
    ids: list[int] = []
    try:
        for r in w.jobs.list_runs(
            job_id=job_id,
            completed_only=True,
            start_time_from=since_ms,
            limit=25,
        ):
            rid = int(r.run_id)
            if rid in exclude:
                continue
            if before_ms is not None and (getattr(r, "start_time", None) or 0) >= before_ms:
                continue
            if only_success and _val(_get(getattr(r, "state", None), "result_state")) != "SUCCESS":
                continue
            ids.append(rid)
            if len(ids) >= limit:
                break
    except Exception as e:  # noqa: BLE001
        return ids, [f"Could not list runs for job {job_id}: {_short(e)}"]
    return ids, []


def latest_completed_run_id(w: Any, job_id: int) -> tuple[int | None, Limitations]:
    try:
        for r in w.jobs.list_runs(job_id=job_id, completed_only=True, limit=5):
            return int(r.run_id), []
        return None, [f"Job {job_id} has no completed runs."]
    except Exception as e:  # noqa: BLE001
        return None, [f"Could not list runs for job {job_id}: {_short(e)}"]


def _short(e: Exception) -> str:
    msg = str(e).strip().splitlines()[0] if str(e).strip() else ""
    return f"{type(e).__name__}: {msg}"[:200]
