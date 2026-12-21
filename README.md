# joblens

**Find out why a Databricks job run got slower or more expensive.**

A job that fails gets attention. A job that still succeeds but now takes 45 minutes instead of 20
usually doesn't, until someone notices the bill or a downstream dashboard is late. joblens compares
a run with that job's own recent runs and tells you what changed, how sure it is, and what to try
next.

![A joblens report for a serverless job that got slower after a commit added a step](https://raw.githubusercontent.com/ven-nbondala-tf/joblens/main/docs/images/s5-code-change-light.png)

<sub>A report from a real run of a serverless job on Databricks. Job and run ids are masked.
[Dark theme](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s5-code-change-dark.png) · [with the causes expanded](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s5-code-change-expanded-light.png) ·
[more scenarios](#scenarios)</sub>

## Contents

- [Install](#install)
- [Quick start](#quick-start)
- [Five ways to run it](#five-ways-to-run-it)
- [Everything you can pass to `diagnose`](#everything-you-can-pass-to-diagnose)
- [Reading the report](#reading-the-report)
- [Scenarios](#scenarios)
- [Run it as the last task of a job](#run-it-as-the-last-task-of-a-job)
- [Time the steps inside a task](#time-the-steps-inside-a-task)
- [Compare two runs, sweep many jobs, command line](#compare-two-runs)
- [Input tables, cost, SQL statements, skew and spill](#input-tables)
- [What each data source needs](#what-each-data-source-needs)
- [What it can and cannot tell you](#what-it-can-and-cannot-tell-you)
- [Configuration](#configuration)
- [Develop](#develop)
- [License](#license)

## Install

```bash
pip install joblens
```

joblens is on [PyPI](https://pypi.org/project/joblens/). It needs Python 3.10 or newer,
`databricks-sdk` 0.55 or newer and `pyyaml`, which pip installs with it. `pyspark` is optional; it
is only used, when present, for table statistics, tracked steps, billing and `save()`.

Where to put it on Databricks:

| Where | How |
|---|---|
| A notebook | `%pip install joblens` in the first cell. After upgrading a version the notebook already imported, run `dbutils.library.restartPython()`. |
| A job on classic compute | Add a PyPI library to the task: `libraries: [{pypi: {package: "joblens>=0.1.7,<0.2"}}]` |
| A job on serverless compute | `%pip install "joblens>=0.1.7,<0.2"` in the notebook's first cell, or add `joblens` to the notebook's Environment panel |
| A laptop or CI | `pip install joblens`, then use the `joblens` command or the library |

In jobs, pin to the current minor version (`joblens>=0.1.7,<0.2`). Later 0.1 fix releases are
picked up on the next run; 0.2, which may change behavior or the history table, is only used
once you change the pin.

If your compute cannot reach PyPI, download the wheels once and put them in a Unity Catalog
volume. joblens needs `databricks-sdk` 0.55 or newer, which older runtimes do not have, so take it
too. Version 0.55.0 is the oldest joblens supports and needs only `requests` and `google-auth`:

```bash
pip download joblens "databricks-sdk==0.55.0" --no-deps -d joblens-wheels
databricks fs cp -r joblens-wheels dbfs:/Volumes/<catalog>/<schema>/<volume>/joblens-wheels
```

Then install from that folder only:
`%pip install --no-index --find-links /Volumes/<catalog>/<schema>/<volume>/joblens-wheels joblens`.
`requests`, `google-auth` and `pyyaml` are already part of the Databricks runtime. If the runtime
already has `databricks-sdk` 0.55 or newer, pip keeps it.

To try unreleased changes from `main`: `pip install "git+https://github.com/ven-nbondala-tf/joblens.git"`.

## Quick start

In a Databricks notebook:

```python
%pip install joblens
```

```python
from joblens import diagnose

diagnose(job_id=123).show()   # 123 is the job id from the job's URL: .../jobs/123
```

That compares the job's latest completed run with its previous 10 successful runs and shows the
report. Inside Databricks you are already signed in. On a laptop joblens uses your Databricks CLI
profile or `DATABRICKS_HOST` / `DATABRICKS_TOKEN`.

## Five ways to run it

| How | When it fits | Changes to your job |
|---|---|---|
| [In a notebook](#quick-start): `diagnose(job_id=...)` | "Why was last night's run slow?" | None |
| [As the last task of the job](#run-it-as-the-last-task-of-a-job) | Every run checks itself and can post to Slack | One extra task |
| [Inside your code](#time-the-steps-inside-a-task): `joblens.track(...)` | You want to know which step inside a task got slower | A few lines |
| [Sweep](#sweep): `joblens.sweep(...)` | Check all of a team's jobs once a day | None |
| [Command line](#command-line): `joblens diagnose ...` | From a laptop, or as a check in CI | None |

All five produce the same report and can write to the same history table.

## Everything you can pass to `diagnose`

```python
diagnose(job_id=None, run_id=None, *, baseline=None, baseline_since=None, match_params=False,
         mode="adhoc", self_task_key=None, warn_if_slower_pct=None, inputs=None,
         baseline_run_ids=None, collectors=True, client=None, spark=None, **settings)
```

| Argument | What it does | Example |
|---|---|---|
| `job_id` | Check the job's latest completed run. | `diagnose(job_id=123)` |
| `run_id` | Check one specific run. `job_id` is then optional. | `diagnose(run_id=98765)` |
| `baseline` | How many earlier successful runs to compare with (default 10). | `baseline=20` |
| `baseline_since` | Only compare with runs newer than this (`30m`, `24h`, `14d`, `2w`). | `baseline_since="14d"` |
| `match_params` | Only compare with runs that had the same job parameters. Useful when one job runs with different inputs. | `match_params=True` |
| `inputs` | The tables the job reads, for exact input size and file counts. Needs a Spark session. | `inputs=["main.sales.orders"]` |
| `baseline_run_ids` | Compare with runs you pick instead of recent history. Same as `joblens.compare`. | `baseline_run_ids=[111, 112]` |
| `mode` | `"in_job"` when called from inside the run being checked. Never raises in that mode. | `mode="in_job"` |
| `self_task_key` | In `in_job` mode, the joblens task itself, so it is left out. | `self_task_key="joblens_report"` |
| `warn_if_slower_pct` | Call the run slower once it is this many percent slower, even if the change is within normal variation. | `warn_if_slower_pct=30` |
| `collectors` | `False` uses the Jobs API only: faster, fewer permissions, fewer checks. | `collectors=False` |
| `rates_file` | Your prices per node type, for a dollar estimate. | `rates_file="rates.yaml"` |
| `billing_view` | Billing table or view for billed cost. | `billing_view="system.billing.usage"` |
| `store_sql_text` | Show normalized SQL text (literals removed) instead of a statement type and id. | `store_sql_text=True` |
| `llm_endpoint` | Serving endpoint that rewrites the summary. Off by default. | `llm_endpoint="databricks-meta-llama-3-3-70b-instruct"` |
| `warehouse_id` | SQL warehouse used to read system tables when there is no Spark session (a laptop or CI). | `warehouse_id="1234abcd5678ef90"` |
| `query_history_view` | Where to read SQL statements from (default `system.query.history`). | `query_history_view="ops.query_history_v"` |
| `client`, `spark` | Pass your own `WorkspaceClient` or `SparkSession`. Normally not needed. | `client=WorkspaceClient(profile="prod")` |

Any [setting](#configuration) can also be passed this way for one call.

## Reading the report

```text
joblens_demo_git (job 4182, run 9120455, serverless compute)
Slower than usual: 2 min instead of the usual 1 min 16 s (+57%)

This run took 2 min, which is 43 s longer than the usual 1 min 16 s. The most likely reason
is a SQL statement that earlier runs did not have, which added 54 s. The Git commit also changed
in this run (to 22203d0), so that commit probably caused this. Check its diff.

Most likely cause
  A new SQL statement added 54 s
  Medium confidence · accounts for nearly all of the slowdown
    New statement, 54 s  SELECT statement fedb973b26ae
  Next steps
    1. Check whether the new statement is intended. A recent code change often adds one.
    2. If it is, review its cost on its own: filters, joins and the size of its inputs.

Other possible causes
  - Code change in commit 22203d0 (Medium confidence · accounts for nearly all of the
    slowdown)
```

The same report as an [expanded image](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s5-code-change-expanded-light.png). How to read it:

- **Usual** is the median of the earlier runs, not the average, so one bad night does not move it.
- **Slower than usual** means the change is outside the job's normal run-to-run variation, and at
  least 5 seconds and 10 percent. Small wobbles are reported as normal.
- **Confidence** (high, medium, low) is how strongly the data points at that cause. **Accounts
  for** is how much of the extra time it covers. Two causes can each cover most of the slowdown
  (fewer workers *and* more data in the same run), so read them together.
- **What changed** lists only what moved. Expand **All compared metrics** for everything.
- **What joblens could not check** lists the sources it could not read and why. A cause that
  needs a missing source cannot be found, so look here before concluding "nothing changed".

Other outputs of the same report:

```python
r = diagnose(job_id=123)
r.show()                       # card in a notebook, text elsewhere
r.show(all_metrics=True)       # every compared metric
print(r.to_text())             # plain text
r.to_markdown()                # GitHub pull request comment; r.to_markdown("slack") for Slack
r.to_html(); r.to_json(); r.to_dict()
r.save("team_ops.joblens_runs")                     # append to a Delta history table
r.notify(slack_webhook="https://hooks.slack.com/services/...", only_if_regressed=True)
r.raise_if_slower(50)          # raise if 50 percent or more slower
```

## Scenarios

Each of these is a real serverless job with ten normal runs and one run made slower on purpose.
The images are the cards joblens produced for the slow run.
Each one also has a short scrolling GIF: [normal](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/media/s1-normal.gif), [slower step](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/media/s2-step.gif),
[slower SQL statement](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/media/s3-sql.gif), [code change](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/media/s5-code-change.gif),
[more input data](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/media/s6-growth.gif), [in a job's last task](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/media/in-job-task.gif) and
[command line](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/media/cli.gif).

- **Normal run.** An ordinary run is reported as normal, with the numbers it was compared with.
  [Report](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s1-normal-light.png)
- **A slower step.** A step timed with `track()` went from under a second to a minute. joblens names
  the step. [Report](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s2-step-light.png)
- **A slower SQL statement.** The same join, with the same text, became slower because each key
  matched far more rows. joblens names the join step and the statement.
  [Report](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s3-sql-light.png)
- **A code change.** A new commit added a wide cross join. joblens shows the new statement, says
  the commit (from `ab9e21e` to `22203d0`) probably caused it, and links to the diff. [Report](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s5-code-change-light.png)
- **More input data.** The input table grew by 2.5 times. joblens names more input data as the
  most likely cause, and shows that the SQL statement reading it slowed by about as much.
  [Report](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/s6-growth-light.png)

## Run it as the last task of a job

Import [`notebooks/report.py`](https://github.com/ven-nbondala-tf/joblens/blob/main/notebooks/report.py) into your workspace (for example
`/Workspace/Shared/joblens/report`) and add it as the last task, with `run_if: ALL_DONE` so it runs
even when an earlier task fails:

```yaml
- task_key: joblens_report
  depends_on: [{task_key: load}, {task_key: transform}]
  run_if: ALL_DONE
  notebook_task:
    notebook_path: /Workspace/Shared/joblens/report
    base_parameters:
      job_id: "{{job.id}}"
      run_id: "{{job.run_id}}"
      self_task_key: "{{task.name}}"
      warn_if_slower_pct: "50"
      history_table: team_ops.joblens_runs
      slack_secret: team-ops/joblens-slack-webhook    # <secret scope>/<key>
```

A full bundle fragment is in [examples/demo_in_job_task.yml](https://github.com/ven-nbondala-tf/joblens/blob/main/examples/demo_in_job_task.yml). The
same thing in code:

```python
r = diagnose(job_id=..., run_id=..., mode="in_job", self_task_key="joblens_report",
             warn_if_slower_pct=50)
r.show()
r.save("team_ops.joblens_runs")
r.notify(slack_webhook=..., only_if_regressed=True)
```

The report appears in the task's output, as in [this screenshot](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/in-job-task.png) of a run of
the last task. The `history_table` widget also saves each report as a row, so you can query
the job's history ([example](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/history-table.png)).

What to expect:

- The run is still going, so only finished tasks are compared, against the same tasks in earlier
  runs.
- joblens never fails your job. `diagnose`, `save` and `notify` catch their own errors and list
  them in the report. To fail the task on purpose, set the `fail_if_slower_pct` widget (or call
  `r.raise_if_slower(50)`). It is off by default.
- Billing data arrives hours after a run, so a report written during the run shows node-hours or
  an estimate, not billed cost.
- Keep the Slack webhook in a secret scope and pass `slack_secret`. joblens never logs or stores
  the URL.

## Time the steps inside a task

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

- Pass the job's `{{job.id}}` and `{{job.run_id}}` as task parameters. Without the run id, steps
  cannot be matched to a run and `flush()` skips them.
- Timings stay in memory until `flush()`. Use `track(..., flush=True)` for a step you must not lose.
- `track` never breaks your code. An exception inside the block passes through unchanged and the
  step is recorded as failed.
- Steps go to `joblens_steps` (change with `steps_table=` or `JOBLENS_STEPS_TABLE`). The next
  `diagnose` picks them up and reports the steps that got slower.

## Compare two runs

```python
joblens.compare(baseline_run_id=111, run_id=222)  # a bad run against one good run
joblens.compare([111, 112, 113], 222)             # against runs you choose
```

With one baseline run, confidence is capped, because one run says nothing about normal variation.

### Sweep

```python
res = joblens.sweep(since="1d")                     # the latest run of each job you can see
res = joblens.sweep([123, 456], only_regressed=True)
print(res.to_text())                                # worst first
res.regressed, res.skipped, res.errors
```

One job failing never stops the others. Keep `max_jobs` (default 50) and `workers` (default 4)
modest to stay under API rate limits.

### Command line

```bash
joblens diagnose --job-id 123
joblens diagnose --run-id 456 --format markdown -o report.md     # text, json, markdown or html
joblens diagnose --job-id 123 --baseline 20 --baseline-since 14d --match-params
joblens diagnose --job-id 123 --inputs main.sales.orders,main.sales.customers
joblens diagnose --run-id 456 --fail-if-slower 50                # exit code 2 if 50% slower or more
joblens compare 111 222
joblens sweep --since 1d --only-regressed --fail-on-regression
joblens diagnose --job-id 123 --profile prod
joblens diagnose --job-id 123 --warehouse-id <id> --billing-view system.billing.usage
```

The text report in a terminal: [screenshot](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/images/cli.png).

Exit codes: 0 success, 1 error (no auth, unknown run), 2 a threshold you set was exceeded, 64 bad
usage. From a laptop there is no Spark session, so table statistics, tracked steps and `save()`
are skipped. Everything from the Jobs API, cluster events and query history still works.

## Input tables

```python
diagnose(job_id=123, inputs=["main.sales.orders"])   # exact; needs SELECT and a Spark session
```

Without `inputs`, joblens looks for a task parameter such as `input_table`, then reads the notebook
source for `FROM`, `JOIN` and `spark.read.table(...)`. Tables found that way are marked as guesses.
Counts for earlier runs are rebuilt from the table history, so they can be approximate after an
overwrite.

### Cost

- **Node-hours** (default): workers plus driver, times task time. Enough to see that a run used
  more compute than usual. Not dollars.
- **Estimate**: give your own prices and joblens reports dollars, labelled as an estimate:
  ```yaml
  node_types:
    i3.xlarge: 0.50     # dollars per node-hour, your number
  ```
  `diagnose(..., rates_file="rates.yaml")`. joblens ships no prices.
- **Billed**: `joblens.configure(billing_view="system.billing.usage")`, or your own view with the
  same columns. DBUs times list price, without discounts or cloud infrastructure. Needs SELECT on
  the view and `system.billing.list_prices`, and a Spark session. A recent run falls back to the
  estimate until billing rows arrive.
- **Serverless**: there is no cluster to price, so joblens shows SQL compute time from query
  history, or billed cost if a billing view is set.

### SQL statements

For serverless and SQL warehouse tasks joblens reads the statements the run issued and matches each
one with the same statement in earlier runs. Literals, `IN (...)` lists, case and comments are
ignored, so `WHERE d = '2026-01-01'` and `WHERE d = '2026-01-02'` are the same statement. Statement
text is not stored or shown unless you set `store_sql_text=True`, and even then literals are
removed.

Where the statements come from:

1. **`system.query.history`** (preferred). In a notebook or job joblens reads it with Spark. From a
   laptop or CI, pass a SQL warehouse: `warehouse_id="<id>"` or `--warehouse-id <id>`. It is the
   only source that includes SQL run by serverless notebook tasks. Needs SELECT on the table.
   It can lag a few minutes behind a run, so a report written during the run may skip statements;
   run `diagnose(run_id=...)` again later to include them.
2. **The query history API** (fallback). It lists warehouse statements only and returns nothing
   for serverless notebook tasks. The report says so.

### Skew and spill

- **Spark event logs**: if the job cluster delivers logs to a volume or DBFS path
  (`cluster_log_conf`), joblens measures how much slower the slowest task in a stage was than the
  typical task, and how much spilled to disk. It reads at most 200 MB of logs per cluster. S3 and
  other destinations are not read.
- **Query history**: for serverless SQL, spill comes from the statement metrics with no setup.

### Model-written summary (optional)

```python
joblens.configure(llm_endpoint="databricks-meta-llama-3-3-70b-instruct")
```

The model receives only what joblens computed (status, durations, the top three causes with their
evidence). It never receives SQL text, parameter values, job names, ids or links. Its answer is
used only if every number in it appears in those facts, it has no link or code, and it is under 700
characters. It can still name the wrong cause in words, so read the ranked causes too.

## What each data source needs

| Source | Needs | If it is missing |
|---|---|---|
| Jobs API | Can View on the job | The report says which call was denied. |
| Table history | SELECT on the input tables, Spark session | Input checks skipped. |
| Query history | Can View on the warehouse, or your own queries on serverless | Statement checks skipped. |
| Cluster events | Can Attach To or Can Manage on the cluster (classic only) | Spot and scaling checks skipped. |
| Steps table | SELECT on the steps table, Spark session | Steps skipped, silently if the table does not exist. |
| Billing | SELECT on the billing view and `system.billing.list_prices`, Spark session | Node-hours or estimate used. |
| Spark event logs | Read access to the cluster log destination | Skew and spill checks skipped. |
| Model summary | CAN QUERY on the serving endpoint | Template summary used. |
| `save()` | Create or append on the table, Spark session | Raises, or in `in_job` mode is listed in the report. |
| `notify()` | An https webhook URL | Raises, or in `in_job` mode is listed in the report. |

Admins: [docs/ADMIN.md](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/ADMIN.md) has the grants, a billing view and log delivery setup.

## What it can and cannot tell you

- joblens finds causes it has data for. No git source on the job means no `code_change`; no input
  tables means no `data_growth` or `small_files`; no log delivery means no skew. The report lists
  what it could not check.
- It explains the run against the job's own history. A job that has always been slow looks normal.
- Fewer than 3 earlier successful runs still gives a report, with lower confidence and a note.
- It has been tested against recorded API responses, not every workspace setup.
  [docs/VERIFY.md](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/VERIFY.md) lists each assumption about the Databricks APIs and how to check
  it in your workspace. If something looks wrong, please
  [open an issue](https://github.com/ven-nbondala-tf/joblens/issues) with the text output.

### Causes it checks

| Cause | Shows up when | Needs |
|---|---|---|
| Code change | the Git commit changed and the run got slower | Jobs API (job runs from Git) |
| Compute change | node type, worker count, Photon or spot setting changed | Jobs API |
| Waiting for compute | queue or start-up time grew while execution did not | Jobs API |
| Runtime change | Databricks Runtime or serverless environment version changed | Jobs API |
| Performance mode change | serverless performance mode changed | Jobs API |
| More input data | input size grew, and a step, statement or task (or the whole run) slowed with it | table history |
| Small files | many more files for about the same bytes | table history |
| Lost nodes | nodes lost, preempted or failed to start | cluster events |
| Slower SQL statement | a statement got slower than its own history | query history |
| New SQL statement | a statement that earlier runs did not have | query history |
| Slower step | a step timed with `track()` got slower | steps table |
| Data skew | one task far slower than the typical task in a stage | event logs |
| Spill | much more data spilled to disk than usual | event logs or query history |

[docs/ARCHITECTURE.md](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/ARCHITECTURE.md) explains how causes are scored and how to add one.

## Configuration

Set defaults once with `joblens.configure(...)` or `JOBLENS_*` environment variables. An argument
to `diagnose` wins over `configure()`, which wins over environment variables.

| Setting | Default | Meaning |
|---|---|---|
| `baseline` | 10 | Earlier runs to compare with |
| `z_threshold` | 3 | How unusual a change must be (robust z-score) |
| `ratio_threshold` | 1.5 | Or how large (1.5 = 50 percent) |
| `min_abs_change_s` | 5 | Ignore changes smaller than this many seconds |
| `min_pct_change` | 10 | Ignore changes smaller than this percent |
| `warn_if_slower_pct` | none | Call a run slower above this percent regardless |
| `history_table` | `joblens_runs` | Table for `save()` |
| `steps_table` | `joblens_steps` | Table for `track()` |
| `query_history_view` | `system.query.history` | Where SQL statements are read from |
| `warehouse_id`, `rates_file`, `billing_view`, `llm_endpoint`, `slack_webhook`, `store_sql_text` | none | See above |

## Develop

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest --cov                       # fails under 90 percent coverage
ruff check . && ruff format --check joblens tests && mypy joblens
python -m build && twine check --strict dist/*
```

To release: raise `__version__` in `joblens/__init__.py`, add the changes under that version in
`CHANGELOG.md`, merge, then create a GitHub release with the tag `v<version>` (for example
`v0.2.0`). `.github/workflows/publish.yml` builds it, checks that the tag matches the version and
uploads it to PyPI. A draft release, or a tag that does not match the version, publishes nothing.

CI runs the tests on Python 3.10 to 3.13 and on the oldest supported SDK, and installs the built
wheel into a clean environment. See [docs/ARCHITECTURE.md](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/ARCHITECTURE.md) before adding a
cause or a data source, and [docs/RECORDING.md](https://github.com/ven-nbondala-tf/joblens/blob/main/docs/RECORDING.md) for how to retake the screenshots.

## License

Apache License 2.0. See [LICENSE](https://github.com/ven-nbondala-tf/joblens/blob/main/LICENSE).
