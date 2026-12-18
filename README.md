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

Milestone 1 of 8 is done. What works today:

- `diagnose(job_id=...)` and `diagnose(run_id=...)`, on classic, serverless and mixed jobs.
- Comparison against the previous successful runs (median, MAD, robust z-score).
- Four rules: `code_change`, `data_growth`, `cluster_config_change`, `queue_or_compute_wait`.
- A plain-text report. Every data source is optional and a failed call is listed under
  limitations instead of stopping the report.

Not built yet (see the milestone list in the project brief): HTML card, `save()`, `notify()`,
`track()`, `sweep()`, the CLI, query history, cost estimates, event logs and LLM narration.

## Install

```bash
pip install -e .          # from a clone
```

Python 3.10 or newer. Dependencies: `databricks-sdk`, `pyyaml`.

## Use

```python
from joblens import diagnose

diagnose(job_id=123).show()                  # latest completed run vs the previous 10 successful runs
diagnose(run_id=98765, baseline=20).show()   # a specific run, 20 runs of history
```

Authentication uses the Databricks SDK default: it works as is inside a notebook or a job, and
on a laptop it reads your profile or `DATABRICKS_*` environment variables.

### As the last task of a job

```python
r = diagnose(job_id=..., run_id=..., mode="in_job", self_task_key="joblens_report")
r.show()
```

In `in_job` mode the target run is still going. Only finished tasks are compared, and joblens
never raises, so it cannot fail your run.

## What each data source needs

| Source | Needs | If missing |
|---|---|---|
| Jobs API | Can View on the job | The report says which call was denied. |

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
pytest --cov=joblens
ruff check . && mypy joblens
```

See `docs/VERIFY.md` for what has not been confirmed against a real workspace.
