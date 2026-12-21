# Verify against a real workspace

joblens was built against `databricks-sdk` 0.178.0 and tested on fixtures. One real workspace
check has been done so far (2026-12-19, a Databricks Free Edition workspace, which
has serverless compute only, with demo jobs that each had many runs). This page records what that
check confirmed, what it refuted, and what is still unchecked. The tables further down list every
assumption by milestone, with how to check each. Where a row below contradicts a row further down,
this section is newer.

## Checked on a real workspace

**Confirmed**

- `diagnose`, `compare` and `sweep` run end to end from the CLI against the real Jobs API. A sweep
  of every job in the workspace took about 40 seconds with 3 workers and none failed.
- Serverless tasks are detected, and `effective_performance_target` and the job environment
  version (`environment_spec.environment_version`) are read correctly.
- Task `run_id`, `start_time` and the setup, execution and cleanup durations are present and
  consistent: a run's `run_duration` was within 1.5 s of their sum.
- `system.query.history` is readable and holds the SQL of serverless jobs, with
  `query_source.job_info.job_run_id` equal to the Jobs API run id (the parent run id). The column
  names and types in `collectors/queries.py` match the real table.
- The billing SQL is valid as written: the join to `system.billing.list_prices` and
  `usage_metadata.job_run_id` return DBUs and a list-price cost for a real run (0.15 DBU, $0.0535,
  which is $0.35 per DBU).
- Reading system tables through a SQL warehouse with `statement_execution` works, with values
  returned as strings.
- A two-task serverless job (a work task using `track()`, `set_run()` and `flush()`, then the
  unmodified report notebook with `run_if: ALL_DONE`) ran five times. `{{job.run_id}}` is the
  parent run id, `flush()` wrote steps under that id, and `save()` wrote one history row per run.
  The first run reported `insufficient_history`, the next two had low-confidence limitations, and
  baselines grew to the five earlier runs. The report task was excluded from the run's own timing.
- On a run with one step slowed on purpose (about 45 s), the result was `regressed` with top cause
  `step_regression` ("Step 'transform' went from 1s to 46s", 90% confidence, about 100% of the
  extra time explained), and the four normal runs were reported normal or improved.
- Rankings, thresholds and wording behaved sensibly on real data: runs within normal range were
  reported normal, a job whose latest run took 156 s against 7 s was reported regressed with
  "No single cause found" and a low-confidence limitation, and a job with a single run was
  reported as having no history.

- Run from PyPI in a serverless notebook, the report card renders with `displayHTML`, reads
  `system.query.history` through Spark, and shows tracked steps, input table statistics and the
  Git commit (`git_snapshot.used_commit`) that changed between two runs. The Jobs API puts
  `git_source` on each task for multi-task runs; joblens reads it from there.
- Cause names matched the change that was made for a slower step, a slower SQL statement and a new
  commit. For a 2.5 times larger input the slower step was named first, and the input growth shows
  in the table of changes.

**Refuted, and fixed**

- The query history REST API does **not** list SQL issued by serverless notebook tasks. For a
  serverless job whose runs each issued 9 statements (confirmed in `system.query.history`), the
  API returned none in the run's time window, and over 30 days none of the 47 job ids it showed
  belonged to a job in the workspace. Statement checks therefore needed `system.query.history`.
  Fixed: it is now the primary source, read with Spark in a job or a SQL warehouse (`warehouse_id`)
  elsewhere, with the REST API as the fallback.
- REST query history rows carry `job_task_run_id` but `job_run_id` is empty. The matcher already
  accepted the task run id, so it worked, but the earlier assumption was wrong.
- One warehouse round trip per run made a diagnosis take 50 seconds. It is now one query for the
  target and all baseline runs (6 seconds).
- The "no cause found" advice mentioned cluster log delivery for serverless jobs, where it does
  not apply.

**Still not checked** (this workspace could not test them)

- Anything on classic compute: cluster events, event logs for `data_skew` and `spill`, spot
  preemption, node-hours cost.
- Queue time semantics: no run had a queue duration.
- System table lag: the statements of the run being diagnosed were not yet in
  `system.query.history` when the report task ran, so the report notes it and skips statement
  checks. Rerun `diagnose` later for those.
- The language model summary, the webhook, and the permission levels in the docs.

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
| Retried tasks | A task that was retried appears once in `tasks`, with `attempt_number` set. If each attempt appears as its own entry, joblens adds all attempts to the total task time and keeps the last one per task key. | Make a task fail once with `max_retries: 1`, then read `get-run`. |
| Repaired runs | A run repaired after a failure counts as a successful baseline run, and its `run_duration` includes the time before the repair. Such a run can make "usual" look slower. | Repair a failed run and compare its `run_duration` with the sum of its task durations. |
| Resolved parameters | `get_run(include_resolved_values=True)` returns `resolved_values.notebook_task.base_parameters` with `{{...}}` references filled in. | Read a run whose task parameters use `{{job.start_time.iso_date}}`. |
| Permissions | "Can View" on the job is enough for `jobs.get`, `jobs.get_run` and `jobs.list_runs`. | Run `diagnose()` as a user with only Can View. Any denied call shows up under limitations. |

## Outputs and job wiring (milestone 2)

| Item | Assumption in the code | How to check |
|---|---|---|
| `displayHTML` lookup | In a Databricks notebook, `displayHTML` is in the IPython user namespace, so `get_ipython().user_ns["displayHTML"]` finds it. If it is not found, `show()` prints text. | Call `r.show()` in a classic and a serverless notebook. You should see the card, not text. |
| Dynamic values | `{{job.id}}` is the job id, `{{job.run_id}}` is the id of the whole job run, and `{{task.name}}` is the current task's key. | Print the widgets in a test run of the report notebook. |
| Task finished state | While the report task runs, the other tasks are `TERMINATED` and the report task itself is still running, so it is never in the comparison even without `self_task_key`. | Run the job once and print `get-run` for the in-progress run. |
| `createDataFrame` with a DDL schema string | `spark.createDataFrame([row], "col type, ...")` and `.write.mode("append").saveAsTable(...)` work on serverless and classic compute. | Call `r.save("<catalog>.<schema>.joblens_runs")` in both. |
| Array column | `baseline_run_ids` is written as `array<bigint>`. | `DESCRIBE <table>` after the first save. |
| Secret scope | `dbutils.secrets.get(scope, key)` returns the webhook URL inside a job. | Create a scope and run the notebook with `slack_secret` set. |
| Slack webhook | An incoming webhook accepts `{"text": ...}` with Slack's `*bold*` and `<url|label>` markup. | Post to a test channel. |

## Tables, events and cost (milestone 3)

| Item | Assumption in the code | How to check |
|---|---|---|
| DESCRIBE HISTORY columns | `version`, `timestamp`, `operation`, `operationParameters`, `operationMetrics` with `numAddedFiles`, `numAddedBytes`, `numRemovedFiles`, `numRemovedBytes`, `numOutputRows`. Metric names differ per operation (MERGE, OPTIMIZE, DELETE) and the map holds strings. | Run `DESCRIBE HISTORY` on a table with each operation and compare the file count rebuilt for an old version with `DESCRIBE DETAIL ... VERSION AS OF`. |
| History timestamps | Naive timestamps are UTC. | Check `spark.conf.get("spark.sql.session.timeZone")`. |
| Cluster events | `clusters.events` accepts the event types listed in `collectors/clusters.py`, and a lost spot node shows up as `NODES_LOST` or `DECOMMISSION_STARTED`. The reason text matching "spot" or "preempt" is a guess. | Run a spot job, force a loss, print the events for its cluster. |
| Job cluster id | A task's `cluster_instance.cluster_id` stays readable after the job cluster terminates, and events remain queryable. | Query events for a finished job run. |
| Autoscale workers | Average workers while a task ran comes from RESIZING and UPSIZE_COMPLETED events. | Compare with the Spark UI executor timeline. |
| Workspace export | `workspace.export(path, SOURCE)` returns base64 content for notebooks, and Git-folder notebooks are exportable. | Run discovery on a task with no `inputs`. |
| Cost | Node-hours are a relative measure only, and ignore DBUs, photon and discounts. | Compare with the billing system table. |

## Query history (milestone 4)

| Item | Assumption in the code | How to check |
|---|---|---|
| Which statements the API lists | `query_history.list` returns statements run by jobs on serverless compute (notebook SQL, `spark.sql`) as well as on SQL warehouses. This is the biggest unknown: it may list warehouse queries only. | Run a serverless notebook job that executes `spark.sql`, then call `w.query_history.list` for that time window and look for it. If missing, the system table `system.query.history` is the source to use instead. |
| Run matching | `query_source.job_info.job_run_id` or `job_task_run_id` equals the job run id or the task run id of the run. | Print `query_source` for a statement of a known run. |
| Metrics | `task_total_time_ms` is filled when `include_metrics=True`, and is a fair proxy for compute used. | Compare with the query profile. |
| Visibility | A user sees only their own statements unless they have Can View on the warehouse. | Run as a non-owner. |
| Page size | 250 per page, at most 8 pages per run. | Run a job with more than 2000 statements. |
| Fingerprints | Dropping literals and collapsing lists is enough to match the same statement across runs. Statements that embed generated names (for example a temp view per run) still differ, and show up as new. | Diagnose a job with dynamic table names. |

## Step tracking (milestone 5)

| Item | Assumption in the code | How to check |
|---|---|---|
| Run id | `{{job.run_id}}` is the parent job run id, equal to the `run_id` that `diagnose` reads for the same run. If it is a task run id, steps will never match. | Run a job, write a step, compare the stored `run_id` with `jobs.get_run`. |
| Missing table detection | A missing table raises an error whose text contains `TABLE_OR_VIEW_NOT_FOUND` or "cannot be found". | Call `diagnose` before any step was written. There must be no limitation. |
| Append on serverless | `createDataFrame(..., ddl).write.mode("append").saveAsTable` works in a serverless task. | Call `joblens.flush()` in a serverless job. |
| Retries | A retried task records its steps twice under one run id, and the collector sums them. | Retry a task and look at the step total. |
| Timestamps | `started_at` is naive UTC. | Compare with the run start. |

## Sweep and CLI (milestone 6)

| Item | Assumption in the code | How to check |
|---|---|---|
| `jobs.list()` | Returns the jobs the caller can see, with `job_id`. A workspace with thousands of jobs lists slowly, so the default stops at 50. | Run `joblens sweep` on a workspace with many jobs and time it. |
| Rate limits | 4 parallel diagnoses stay under the Jobs API and query history limits. | Run a sweep of 50 jobs and look for 429 errors. They would show up as failed jobs. |
| Window | `list_runs(start_time_from=...)` returns runs that started in the window, so a run that started before the window but is still running is missed. | Start a long job and sweep. |
| Auth | `WorkspaceClient(profile=...)` and default auth work the same as the Databricks CLI. | Run with `--profile`. |
| Laptop use | Without Spark, table statistics and steps are skipped with a limitation, not an error. | Run `diagnose` locally. Check the limitations. |

## Billing, event logs and the model summary (milestone 7)

| Item | Assumption in the code | How to check |
|---|---|---|
| Billing join | `usage_metadata.job_run_id` equals the job run id as a string, the price join on `sku_name`, `cloud`, `usage_unit` and the usage end time returns one price per usage row, and `pricing.default` is the list price. | Compare the cost joblens shows with a manual query on `system.billing.usage` for one run. |
| Billing lag | Rows for a run appear within hours, not days. | Diagnose a run right after it ends, then again later. |
| Serverless job billing | Serverless job usage carries `job_run_id` too. | Check a serverless run. |
| Log layout | Delivered logs sit at `<destination>/<cluster id>/eventlog/<cluster id>/<context id>/eventlog*`, rotated files may end in `.gz`. | List the destination after a classic run with log delivery on. |
| Event fields | `SparkListenerTaskEnd` has `Stage ID`, `Task Info` (`Launch Time`, `Finish Time`, `Failed`, `Killed`) and `Task Metrics` (`Memory Bytes Spilled`, `Disk Bytes Spilled`). | Open one log and compare. |
| Log reading | `files.download(...).contents` and `dbfs.open(..., read=True)` stream large files without loading them whole. | Read a log of several hundred MB. |
| Skew thresholds | A stage needs 8 tasks and a median of 0.5 s. The rule needs a ratio of 5 and a lost time of 30 s. Spill needs 256 MiB. These are my choices. | Run on jobs you know are skewed or spilling and tune. |
| Serving endpoint | `serving_endpoints.query(name, messages=...)` works with chat endpoints and returns `choices[0].message.content`. | Point `llm_endpoint` at a chat endpoint and print the summary. |
| Prompt injection | A task key or setting value written by someone else cannot make an answer pass the number, link and length checks with a harmful claim. It could still bend the wording. | Name a task with instruction text and read the summary. |

## Packaging and permissions (milestone 8)

| Item | Status | How to check |
|---|---|---|
| Wheel installs in a clean environment | Checked: built with `python -m build`, installed into a new venv outside the source tree, imported with `python -I`, ran `joblens --version` and a full `diagnose` with every optional source denied. | CI repeats it on every push. |
| Oldest supported SDK | Checked: the tests pass on `databricks-sdk` 0.55.0 and later, and fail on 0.50 and earlier (job environments and performance targets are not parsed). The tests use the SDK's own types built from dictionaries, not a live API. | CI runs the tests against 0.55.0. |
| Python 3.10, 3.11, 3.12 | Not run locally. Only 3.13 was available. Type checking with `mypy --python-version 3.10` passes and no newer syntax is used. | The CI matrix runs them. |
| Permission levels in the README and docs/ADMIN.md | Written from Databricks documentation, not tested. In particular the cluster events and query history permission names. | Run as a user with only the stated permission. |
| Unity Catalog volume wheel on serverless | Not tried. | Add the wheel as an environment dependency and import it. |

## Cost (milestone 3 onward)

Not started in this milestone. Items are added here as each collector is built.
