# Changelog

## 0.1.7

- More input data leads the report when a step, SQL statement or task slowed by about as much as
  the input grew, even when fixed time elsewhere keeps the whole run's change small. In the growth
  demo the input grew 152% and the step reading it 140%, but the run only 37%, so 0.1.6 named the
  step as the cause and did not list the growth. The slower step is then described as how the
  growth showed up, not as a second cause.
- The table of metrics says "same" for a setting that did not change and "no change" for a
  value that stayed at zero, instead of "changed" and "n/a".
- With a single input table, its rows are not repeated under the table's own name.
- "Also possible: A SQL statement ..." reads "a SQL statement" mid-sentence.

## 0.1.6

- Input growth now counts as a cause, with lower confidence, when fixed start-up time makes the
  runtime rise by less than the input, and file counts are left to the small files rule. The
  0.1.1 notes listed this change, but it had stayed on a branch and was not in 0.1.1 to 0.1.5.
  When the runtime did not rise in proportion, the title says so ("Input grew 150%, while the
  runtime rose 50%") instead of calling them close.
- The last "(s)" plurals are gone: sweep summaries read "3 jobs checked", and a change to several
  settings reads "and 2 other settings".

## 0.1.5

- SQL compute is no longer shown next to the run's duration when it is a small part of the run.
  A mostly Python run that was twice as slow showed "Compute used -2%" at the top of the card. The
  cost line now says that most of the run's time was spent outside SQL.
- The command line screenshot and GIF are rendered in a font that shows `--run-id` as two
  hyphens.

## 0.1.4

- Increases switch from percent to a multiple at 1000 percent instead of 300, so one table no
  longer mixes "+293%" with "4x".
- Durations under half a second read "under 1 s" instead of "0 s".
- A slower tracked step reads as a sentence in the summary: "the step 'transform', which went
  from under 1 s to 1 min 3 s".
- Missing cost says what to do ("Set billing_view to see billed cost") instead of "Cost: Cost not
  available".
- Counts read "1 earlier successful run" and "10 earlier successful runs", not "run(s)".
- README: offline install includes `databricks-sdk`, and the version pin advice says what fix
  releases do.

## 0.1.3

- The summary reads "took 2 min, which is 43 s longer than the usual 1 min 16 s", so the two
  numbers cannot be read as one duration.
- A Python import such as `from joblens.notebook import run_report` in a notebook's source is no
  longer guessed as an input table.
- Screenshots come from 0.1.3.

## 0.1.2

- README images and the text sample now come from real runs on Databricks. The rendered samples,
  `scripts/render_samples.py` and three duplicate example scripts were removed, and test files are
  named by topic.
- Durations under 10 minutes keep their seconds ("1 min 59 s instead of the usual 1 min 16 s",
  not "2 min instead of the usual 76 s"). Increases of 300 percent or more read as multiples
  ("46x", not "+4491%").
- When a new or slower SQL statement or step appears in the same run as a new Git commit, the
  summary says the commit probably caused it, instead of listing them as unrelated causes.
- Statement evidence reads "New statement, 54 s" or "Slower statement, 10 min to 29 min".
  Negative durations use a plain hyphen.
- Tables read in the report notebook's own source (the history and steps tables) are no longer
  guessed as job inputs.
- Install instructions use PyPI, with version pins for jobs and an offline wheel option.
  `notebooks/report.py` installs joblens in its first cell.

## 0.1.1

- The Git commit is now read from task-level `git_source`, which the Jobs API uses for multi-task
  runs, so the code change cause works for jobs that run from Git.
- Python imports such as `from pkg.mod import x` in a notebook are no longer read as tables.
- joblens's own history and steps tables are no longer counted as job inputs.
- Input growth counts as a cause, with lower confidence, when fixed start-up time makes the runtime
  rise by less than the input. File counts are left to the small files rule.
- Durations that round to the same text ("2 min to 2 min") are shown to the second.
- System table queries for statements and billing are limited to the time range of the runs, and
  the note about statement lag names the exact rerun command.
- Apache License 2.0 added, and PyPI publishing from a GitHub release.

## 0.1.0

- Report redesign: plain-language summary, "most likely cause" with confidence in words, readable
  metric names, repeated task settings grouped into one row, cost shown in plain units, and
  limitations collapsed under "What joblens could not check". Text and Markdown follow the same
  layout. `Report.to_text()` added.
- README rewritten for first-time users; recording guide and walkthrough notebook added.
- Milestone 1: package skeleton, Jobs API collector, robust comparison against a baseline,
  four rules (`code_change`, `data_growth`, `cluster_config_change`, `queue_or_compute_wait`),
  template summary, text output, tests.
- Milestone 2: HTML card (inline CSS, no scripts, light and dark safe), `to_markdown` (GitHub and
  Slack), `save()` to a Delta history table, `notify()` for Slack and generic webhooks,
  `raise_if_slower()`, in_job mode never raises from outputs, `joblens.notebook.run_report`, and
  `notebooks/report.py`.
- Milestone 3: Delta table statistics, cluster events, node-hour and rate-file cost, and the
  `small_files`, `runtime_change` and `spot_instability` rules.
- Milestone 4: query history collector, SQL fingerprints, compute-seconds, statement diffs, and the
  `statement_regression`, `new_statement` and `performance_mode_change` rules.
- Milestone 5: `joblens.track`, `set_run`, `flush`, the steps collector and `step_regression`.
  Literal redaction in statement previews now covers double quotes and backslash escapes, and
  shows nothing when a quote survives.
- Milestone 6: `sweep()`, `compare()`, `baseline_run_ids`, and the `joblens` command line
  (`diagnose`, `compare`, `sweep`) with documented exit codes.
- Milestone 7: billed cost from system tables, Spark event log reading, `data_skew` and `spill`
  rules, spill from query history, and optional language model summaries with every number
  verified against the analysis.
- Milestone 8: rule scenario matrix (every rule is the top cause on its own scenario), a test that
  every optional source can be denied, packaging metadata, `databricks-sdk>=0.55` (verified, was
  a guess of 0.40), coverage gate at 90 percent, CI, docs/ARCHITECTURE.md, docs/ADMIN.md and an
  example rates file. Install instructions no longer claim a PyPI release.
- Real workspace check: statements now come from `system.query.history` (Spark or a SQL
  warehouse), because the REST API lists none for serverless notebook tasks. Statements and billing
  are each read in one query for all runs. Billing works through a warehouse. New settings
  `warehouse_id` and `query_history_view`, and CLI flags `--warehouse-id` and `--billing-view`.
  The no-cause advice no longer mentions cluster logs for serverless jobs.
