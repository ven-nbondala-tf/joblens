# Changelog

## 0.1.0 (unreleased)

- Report redesign: plain-language summary, "most likely cause" with confidence in words, readable
  metric names, repeated task settings grouped into one row, cost shown in plain units, and
  limitations collapsed under "What joblens could not check". Text and Markdown follow the same
  layout. `Report.to_text()` added. `scripts/render_samples.py` renders the README images.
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
