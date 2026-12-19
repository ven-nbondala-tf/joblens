# joblens

Explain why a Databricks job run got slower or more expensive.

Most debugging tools look at failed jobs. `joblens` looks at jobs that **succeed but quietly get
slower**. It compares a run with that job's own recent history and tells you, in plain English,
what changed, with the numbers behind it and what to try.

```text
joblens | job 1 nightly | run 100 | adhoc
[REGRESSED] +100% runtime (40 min vs a usual 20 min)

This run took 40 min against a usual 20 min (+100%). The most likely cause: The code changed
and the run got slower (confidence 60%). The commit changed from aaa111 to bbb222. Slower
tasks: load (+1198 s). It explains about 100% of the extra time.

Suspects (most likely first)
  1. The code changed and the run got slower  [confidence 60%, explains 100%]
       - Look first at task 'load', which added 1198s.
       - Review the diff between the two commits, starting with the regressed tasks.
       - Re-run the previous commit to confirm the change is the cause.

Changed metrics
  exec_total_s                                   20 min -> 40 min     +102%
  git.commit                                 aaa111 -> bbb222
  tasks_total_s                                  20 min -> 40 min     +100%
  wall_s                                         20 min -> 40 min     +100%
  task.load.duration_s                           20 min -> 40 min     +100%

Cost: Cost not available

Limitations
  - No input size data was available, so data growth and file counts could not be checked.

Run: https://<workspace>/#job/1/run/100
```

## Status

Version 0.1.0. The test suite (about 190 tests, 94% coverage) runs against fixtures built with
the Databricks SDK's own types, not against a live workspace. Several assumptions about real API
behaviour are not yet confirmed. They are listed one by one in [docs/VERIFY.md](docs/VERIFY.md)
with how to check each. Read that file before relying on joblens in production.

What it does:

- Explains one run against the job's own recent history (median and MAD, robust z-score), on
  classic, serverless and mixed jobs, from a notebook, as the last task of a job, or from the
  command line. `compare()` explains two chosen runs. `sweep()` checks many jobs.
- Ranks likely causes with a confidence, the share of the slowdown each explains, the evidence,
  and what to try.
- Outputs: an HTML card (light and dark safe), plain text, Markdown for PR comments and Slack,
  JSON, a Delta history table, and a Slack or generic webhook.
- Every data source is optional. A denied or failed call is listed under limitations and the
  report still comes out. In `in_job` mode joblens never raises.

## Rules

| Rule | Fires when | Needs |
|---|---|---|
| `code_change` | the Git commit changed and the run got slower | Jobs API |
| `cluster_config_change` | node type, worker count, Photon or spot setting changed | Jobs API |
| `queue_or_compute_wait` | start-up or queue time grew while execution did not | Jobs API |
| `runtime_change` | the Databricks Runtime or serverless environment version changed | Jobs API |
| `performance_mode_change` | serverless performance mode changed | Jobs API |
| `data_growth` | input size grew in proportion to the runtime | table history |
| `small_files` | the input has many more files for about the same bytes | table history |
| `spot_instability` | nodes were lost, preempted or failed to start | cluster events |
| `statement_regression` | a SQL statement got slower than its own history | query history |
| `new_statement` | a SQL statement appeared that earlier runs did not have | query history |
| `step_regression` | a step you timed with `track()` got slower | steps table |
| `data_skew` | one task took far longer than the typical task in a stage | event logs |
| `spill` | much more data spilled to disk than usual | event logs or query history |

Only rules whose data was available can fire, and the report says which sources it lacked.
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how rules are scored and how to add one, and
[docs/ADMIN.md](docs/ADMIN.md) for the permissions each source needs.

## Install

joblens is not on PyPI yet. Install it from GitHub or from a wheel you build:

```bash
pip install "git+https://github.com/ven-nbondala-tf/joblens.git"     # from GitHub
python -m build --wheel && pip install dist/joblens-0.1.0-py3-none-any.whl   # from a clone
```

In Databricks, upload the wheel to a Unity Catalog volume and add it as a task library, or on
serverless as an environment dependency (`/Volumes/<catalog>/<schema>/<volume>/joblens-0.1.0-py3-none-any.whl`).

Python 3.10 or newer. Dependencies: `databricks-sdk` 0.55 or newer and `pyyaml`. `pyspark` is not
required. It is only used, when present, for the table, steps, billing and `save()` features.

## Use

```python
from joblens import diagnose

diagnose(job_id=123).show()  # latest completed run vs the previous 10 successful runs
diagnose(run_id=98765, baseline=20).show()  # a specific run, 20 runs of history
```

Authentication uses the Databricks SDK default: it works as is inside a notebook or a job, and
on a laptop it reads your profile or `DATABRICKS_*` environment variables.

### The report object

```python
r = diagnose(job_id=123)
r.show()  # HTML card in a notebook, text elsewhere
r.show(all_metrics=True)  # include every compared metric
r.to_markdown()  # GitHub flavour; r.to_markdown("slack") for Slack
r.to_html()
r.to_json()
r.to_dict()
r.save("team_ops.joblens_runs")  # append one row, creates the table
r.notify(slack_webhook="https://hooks.slack.com/services/...", only_if_regressed=True)
```

![The report card in a light notebook theme](docs/images/card-light.png)

![The same card in a dark theme](docs/images/card-dark.png)

Several suspects can each explain most of the slowdown, so their shares may overlap. Confidence
tells you how much to trust each one.

### As the last task of a job

Add `notebooks/report.py` as the last task, with `run_if: ALL_DONE`:

```yaml
- task_key: joblens_report
  depends_on: [{task_key: load}, {task_key: transform}]
  run_if: ALL_DONE
  notebook_task:
    notebook_path: /Shared/joblens/report
    base_parameters:
      job_id: "{{job.id}}"
      run_id: "{{job.run_id}}"
      self_task_key: "{{task.name}}"
      warn_if_slower_pct: "50"
      history_table: team_ops.joblens_runs
      slack_secret: team-ops/joblens-slack-webhook    # <secret scope>/<key>
```

Or in code:

```python
r = diagnose(
    job_id=..., run_id=..., mode="in_job", self_task_key="joblens_report", warn_if_slower_pct=50
)
r.show()
r.save("team_ops.joblens_runs")
r.notify(slack_webhook=..., only_if_regressed=True)
```

In `in_job` mode:

- The run is still going, so only finished tasks are compared, against the same tasks in earlier
  runs. The joblens task itself is left out.
- `diagnose`, `save` and `notify` never raise. A failure is listed under limitations, so joblens
  cannot fail your run.
- Cost is not shown yet, because billing data lags by hours. Cost estimates arrive in a later
  milestone and will be labelled as estimates.
- To fail the task on purpose, call `r.raise_if_slower(50)` (50 means 50 percent slower). The
  notebook does this when you set the `fail_if_slower_pct` widget. It is off by default.
- Keep the Slack webhook in a secret scope and pass `slack_secret`, so the URL never sits in the
  job configuration. joblens never logs or stores the URL.

### The history table

`save()` appends one row per report: `generated_at, job_id, job_name, run_id, mode,
compute_type, status, headline, summary, top_cause, top_confidence, duration_s,
baseline_median_duration_s, duration_change_pct, cost_value, cost_kind, cost_change_pct,
suspects_json, metrics_json, limitations_json, baseline_run_ids, joblens_version`. The default
table is `joblens_runs` in the current catalog and schema (`JOBLENS_HISTORY_TABLE` or
`joblens.configure(history_table=...)` to change it). `metrics_json` keeps only flagged metrics.

### Input tables and cost

```python
r = diagnose(job_id=123, inputs=["main.sales.orders"])  # exact; needs SELECT and a Spark session
```

Without `inputs`, joblens looks for a task parameter such as `input_table`, then reads the
notebook source for `FROM`/`JOIN` and `spark.read.table(...)`. Tables found that way are marked
as guesses in the limitations. File and byte counts for earlier runs are rebuilt from the table
history, so they can be approximate when a table was overwritten.

Cost is shown in node-hours (workers plus driver, times task time), which is enough to see that a
run used more compute than usual. For dollars, give a rates file with your own prices:

```yaml
node_types:
  i3.xlarge: 0.50     # dollars per node hour, your number
```

`diagnose(..., rates_file="rates.yaml")` then reports an estimate, labelled as an estimate.
Pass `collectors=False` to skip all optional sources.

### SQL statements

For tasks on serverless compute or a SQL warehouse, joblens lists the statements the run issued
and fingerprints them: case, whitespace, comments, literals and `IN (...)` or `VALUES` lists are
ignored, so `WHERE d = '2026-01-01'` and `WHERE d = '2026-01-02'` are the same statement. Each
statement is compared with the same statement in earlier runs. The report shows regressed and new
statements, and total compute-seconds and spill.

Where the statements come from:

1. **`system.query.history`** (preferred). Inside a notebook or job joblens reads it with Spark. From
   a laptop or CI, pass a SQL warehouse: `warehouse_id="<id>"` or `--warehouse-id <id>`. This is the
   only source that includes SQL run by serverless notebook tasks. The warehouse starts if it is
   stopped, and one query covers the run and its whole baseline. Needs SELECT on the table.
2. **The query history API** (fallback, no setup). It lists warehouse statements only. It returns
   nothing for serverless notebook tasks, and the report says so.

The statement text is not stored or shown unless you set `store_sql_text=True`. Even then it is
the normalized text with literals removed.

### Timing steps in your code

When the report says a task got slower but not why, time the steps inside it:

```python
import joblens

joblens.set_run(job_id=dbutils.widgets.get("job_id"), run_id=dbutils.widgets.get("run_id"))

with joblens.track("load_orders"):
    df = spark.table("main.sales.orders")


@joblens.track("transform")
def transform(df): ...


joblens.flush()  # one write to the steps table, at the end of the task
```

- `run_id` is the id of the whole job run (`{{job.run_id}}`), the same one `diagnose` uses. Without
  it, steps cannot be matched to a run and `flush()` skips them.
- Timings stay in memory until `flush()`, so a step costs no table write. Call `flush()` at the
  end of the task, or use `track(..., flush=True)` for a step you must not lose.
- `track` never fails your code. An exception inside the block passes through unchanged and the
  step is recorded as failed.
- The steps table is `joblens_steps` (`steps_table=` or `JOBLENS_STEPS_TABLE` to change it). If it
  does not exist, `diagnose` skips steps quietly.
- A step is flagged when it takes at least 1.5 times its earlier median and 5 seconds longer.

### Compare two runs

```python
joblens.compare(baseline_run_id=111, run_id=222)  # bad run against one good run
joblens.compare([111, 112, 113], 222)  # against a set you choose
```

With a single baseline run, confidence is capped, because one run says nothing about normal
variation. Use `diagnose` when you want the job's own recent history.

### Sweep

```python
res = joblens.sweep(since="1d")  # latest run of each job you can see, started in the last day
res = joblens.sweep([123, 456], only_regressed=True)
print(res.to_text())  # worst first
res.regressed
res.skipped
res.errors  # reports, jobs with no recent run, jobs that failed
```

One job failing never stops the others. Each job costs one run read plus its baseline, so keep
`max_jobs` (default 50) and `workers` (default 4) modest to stay under API rate limits.

### Command line

```bash
joblens diagnose --job-id 123                       # latest completed run
joblens diagnose --run-id 456 --format markdown     # text, json, markdown or html
joblens diagnose --run-id 456 --fail-if-slower 50   # exit code 2 if 50 percent slower or more
joblens compare 111 222
joblens sweep --since 1d --only-regressed --fail-on-regression
joblens diagnose --job-id 123 --profile prod -o report.md --format markdown
```

Authentication is the standard Databricks one (environment variables, `~/.databrickscfg`, or
`--profile`). Exit codes: 0 success, 1 error (no auth, unknown run), 2 a threshold you set was
exceeded, 64 bad usage. From a laptop there is no Spark session, so table statistics, tracked steps
and `save()` are unavailable there. Everything from the Jobs API, cluster events and query history
still works.

### Billed cost

```python
joblens.configure(billing_view="system.billing.usage")  # or your own view with the same columns
```

The cost then comes from the billing table for this run: DBUs times the list price, shown as
"Billed cost at list price". It does not include discounts or cloud infrastructure cost. Billing
rows arrive hours after a run ends, so a recent run falls back to the estimate and the report says
so. Needs SELECT on the billing view and `system.billing.list_prices`. It is read with Spark in a job, or through a SQL warehouse (`warehouse_id`, `--billing-view system.billing.usage`) elsewhere.

### Skew and spill

- **Spark event logs.** If the job cluster delivers logs to a Volume or DBFS path
  (`cluster_log_conf`), joblens reads the event logs and measures, per stage, how much slower the
  slowest task was than the typical task (`data_skew`) and how much was spilled to disk (`spill`).
  Reading stops at 200 MB of logs per cluster and the report says so. S3 and other destinations
  are not read.
- **Statements.** For SQL on serverless or a warehouse, spill comes from `system.query.history`
  (see SQL statements above). No cluster log delivery is needed.

### Language model summary (optional, off by default)

```python
joblens.configure(
    llm_endpoint="databricks-meta-llama-3-3-70b-instruct"
)  # a serving endpoint in your workspace
```

- The model receives only facts joblens computed: status, durations, the top three causes with
  their confidence and evidence line. It never receives SQL text, parameter values, the job name or
  ids, or links. Task keys and setting values from your job can appear in the evidence, so treat
  them as part of what the endpoint sees.
- The answer replaces the template summary only if every number in it appears in the facts, it has
  no link or code, and it is under 700 characters. Otherwise the template stays and the report lists
  why. The numbers therefore always come from the analysis.
- This check does not catch a wrong claim made without numbers, such as the wrong cause named in
  words. Read the ranked causes, not only the summary.
- A call that takes longer than 30 seconds or fails is skipped. The default is no model.

## What each data source needs

| Source | Needs | If missing |
|---|---|---|
| Jobs API | Can View on the job | The report says which call was denied. |
| Table history | SELECT on the input tables, Spark session | Table skipped, limitation added. |
| Statements | SELECT on `system.query.history`, with Spark or a `warehouse_id` | Falls back to the query history API (warehouse statements only), limitation added. |
| Steps table | SELECT on the steps table, Spark session | Steps skipped. Silent if the table does not exist. |
| Billing | SELECT on the billing view and `system.billing.list_prices`, Spark session | Estimate used, limitation added. |
| Spark event logs | Read access to the cluster log destination | Skew and spill skipped. |
| Model summary | CAN QUERY on the serving endpoint | Template summary used. |
| Cluster events | Can Attach To or Can Manage on the cluster, classic tasks only | Events skipped, limitation added. |
| `save()` | Permission to create or append to the table, and a Spark session | Raises, or in `in_job` mode adds a limitation. |
| `notify()` | An https webhook URL | Raises, or in `in_job` mode adds a limitation. |

More sources are added in later milestones.

## Configuration

`joblens.configure(...)` and `JOBLENS_*` environment variables. Explicit arguments win, then
`configure()`, then environment variables. Thresholds you can set: `z_threshold` (default 3),
`ratio_threshold` (1.5), `min_abs_change_s` (5), `min_pct_change` (10), `baseline` (10),
`warn_if_slower_pct`.

## How it decides

1. The baseline is the previous successful runs of the same job (`baseline=10`).
2. Each metric (durations, queue and setup time, compute settings, commit, ...) is compared with
   the baseline median. A metric is flagged when its robust z-score is above 3 or it changed by
   more than 1.5 times, and the change is also at least 5 seconds and 10 percent.
3. Rules turn flagged metrics into ranked suspects, each with evidence and fixes.
4. Fewer than 3 baseline runs still gives a report, with lower confidence and a note.

## Develop

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest --cov                       # fails under 90 percent coverage
ruff check . && mypy joblens
python -m build --wheel            # then install dist/*.whl in a fresh venv and run `joblens --version`
```

CI runs the tests on Python 3.10 to 3.13, on the oldest supported SDK, and installs the built
wheel into a clean environment. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) before adding a
rule or a data source, and [docs/VERIFY.md](docs/VERIFY.md) for what has not been confirmed
against a real workspace.
