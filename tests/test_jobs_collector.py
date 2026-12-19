from databricks.sdk.service import jobs

from joblens.collectors import jobs as jc

from .conftest import load_fixture, run_dict, task_dict


def test_realistic_classic_and_serverless_mixed_run():
    snap = jc.snapshot_run(jobs.Run.from_dict(load_fixture("classic_run.json")), "nightly-etl")
    assert snap.run_id == 9001 and snap.job_id == 777
    assert snap.git_commit == "f00dbabe" and snap.git_branch == "main"
    assert snap.wall_s == 3600 and snap.queue_s == 4
    load = snap.task("load")
    assert load is not None
    assert load.compute_kind == "classic"
    assert load.compute["workers"] == "autoscale 2-8"
    assert load.compute["photon"] == "true"
    assert load.compute["availability"] == "SPOT_WITH_FALLBACK"
    assert load.duration_s == 1165  # setup + execution + cleanup
    assert load.params == {"date": "2023-11-14"}
    assert load.cluster_id == "1114-abc"
    transform = snap.task("transform")
    assert transform is not None and transform.compute_kind == "serverless"
    assert transform.task_type == "spark_python"
    assert transform.completed


def test_missing_optional_fields_never_raise():
    run = jobs.Run.from_dict({"run_id": 5, "tasks": [{"task_key": "t"}]})
    snap = jc.snapshot_run(run)
    assert snap.run_id == 5 and snap.job_id is None
    assert snap.git_commit is None and snap.wall_s is None
    t = snap.tasks[0]
    assert t.duration_s is None and t.compute_kind == "serverless" and not t.completed


def test_sql_task_is_warehouse_and_existing_cluster_is_classic():
    d = run_dict(
        1,
        tasks=[
            task_dict("q", sql_warehouse="abc123"),
            {"task_key": "e", "existing_cluster_id": "c-1"},
        ],
    )
    snap = jc.snapshot_run(jobs.Run.from_dict(d))
    assert snap.task("q").compute_kind == "warehouse"
    assert snap.task("e").compute_kind == "classic"
    assert snap.task("e").compute == {"existing_cluster_id": "c-1"}


def test_in_progress_run_flags():
    d = run_dict(
        2,
        life_cycle="RUNNING",
        result=None,
        tasks=[task_dict("a"), task_dict("b", state="RUNNING")],
    )
    snap = jc.snapshot_run(jobs.Run.from_dict(d))
    assert snap.in_progress
    assert [t.completed for t in snap.tasks] == [True, False]


def test_environment_version_from_job_definition():
    d = run_dict(3, tasks=[task_dict("s", serverless=True, env_key="e1")])
    snap = jc.snapshot_run(jobs.Run.from_dict(d))
    job = jobs.Job.from_dict(
        {
            "job_id": 1,
            "settings": {
                "name": "x",
                "environments": [{"environment_key": "e1", "spec": {"environment_version": "4"}}],
                "tasks": [{"task_key": "s", "environment_key": "e1"}],
            },
        }
    )
    jc._apply_job_environments(snap, job)
    assert snap.task("s").compute["environment_version"] == "4"


def test_collectors_report_limitations_instead_of_raising():
    class Boom:
        class jobs:  # noqa: N801
            @staticmethod
            def get(**_):
                raise PermissionError("PERMISSION_DENIED")

            get_run = list_runs = get

    job, lim = jc.get_job(Boom, 1)
    assert job is None and "PermissionError" in lim[0]
    snap, lim = jc.get_run(Boom, 1)
    assert snap is None and lim
    ids, lim = jc.list_run_ids(Boom, 1, limit=3)
    assert ids == [] and lim
