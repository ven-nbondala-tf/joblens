# Verify against a real workspace

joblens was built against `databricks-sdk` 0.178.0 and tested on recorded JSON fixtures. The
items below could not be confirmed without a live workspace. Each says how to check it.

## Jobs API (milestone 1)

| Item | Assumption in the code | How to check |
|---|---|---|
| Run duration fields | `run_duration` is the whole-run time in milliseconds. For multi-task runs the `setup_`, `execution_` and `cleanup_duration` fields on the run are 0, and the same fields on each task carry the time. | `databricks jobs get-run <run_id> -o json` on a multi-task run. Compare `run_duration` with `end_time - start_time`. |
| Queue time and run duration | `queue_duration` is counted on top of the setup, execution and cleanup times. joblens adds it to waiting time and does not subtract it from `run_duration`. | Find a run that queued (set `max_concurrent_runs` to 1 and start two). Check whether `run_duration` includes the queued time. |
| Commit actually used | `git_source.git_snapshot.used_commit` holds the commit that ran. If absent, joblens falls back to `git_source.git_commit`. | Run a job from a Git source on a branch and read `git_source` in `get-run`. Jobs that run notebooks from the workspace have no git source, so the `code_change` rule cannot fire for them. |
| Serverless detection | A notebook, Python or wheel task with no `new_cluster`, `job_cluster_key` or `existing_cluster_id` runs on serverless compute. SQL tasks are reported as `warehouse` and counted as serverless at report level. | Compare a serverless task's JSON with a classic one. |
| Serverless environment version | Read from the job definition: `environments[].spec.environment_version`, matched through the task's `environment_key`. | `databricks jobs get <job_id> -o json`. |
| Performance target | `effective_performance_target` on the run or task holds `STANDARD` or `PERFORMANCE_OPTIMIZED`. | Check a serverless run's JSON. |
| `list_runs` filters | `completed_only=True` and `start_time_from` are honoured, and `limit` is the page size. joblens drops runs whose result is not `SUCCESS` on the client. | Call `jobs.list_runs(job_id=..., completed_only=True)` and compare with the UI. |
| Run history window | Baseline runs older than the Jobs API retention window cannot be read. | Ask for `baseline=50` on a job with long history and count what comes back. |
| Task `completed` | A task is finished when its `life_cycle_state` is `TERMINATED`. | Inspect a run in progress with `get-run`. |
| Permissions | "Can View" on the job is enough for `jobs.get`, `jobs.get_run` and `jobs.list_runs`. | Run `diagnose()` as a user with only Can View. Any denied call shows up under limitations. |

## Cost (milestone 3 onward)

Not started in this milestone. Items are added here as each collector is built.
