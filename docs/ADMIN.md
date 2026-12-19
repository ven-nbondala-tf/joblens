# Administrator guide

What joblens needs, what it reads, what it writes, and how to turn each source off. Nothing here
is required: with only read access to the Jobs API joblens still produces a report.

## What it reads and writes

joblens reads. It writes only when you ask: `report.save()` appends to the history table,
`joblens.flush()` appends to the steps table, and `report.notify()` posts to a webhook. It never
changes a job, a cluster, a table you read, or a permission.

## Permissions by source

| Source | Needs | Without it |
|---|---|---|
| Jobs API (required) | Can View on the jobs to diagnose | Nothing to report |
| Table statistics | SELECT on each input table, and a Spark session | Tables skipped |
| Notebook source (to guess input tables) | Read on the notebook | Pass `inputs=[...]` instead |
| Cluster events | Can Attach To or Can Manage on the cluster | Events skipped |
| SQL statements | SELECT on `system.query.history`, and Spark or a SQL warehouse you can use | Falls back to the query history API (Can View on the warehouse), which lists warehouse statements only |
| Tracked steps | SELECT on the steps table | Steps skipped |
| Billing | SELECT on `system.billing.usage` (or your view) and `system.billing.list_prices` | Cost is an estimate |
| Spark event logs | Read on the cluster log destination (a Volume or DBFS path) | Skew and spill skipped |
| Model summary | CAN QUERY on the serving endpoint | Template summary |
| `save()`, `flush()` | CREATE TABLE and MODIFY on the target schema | The call raises, or in `in_job` mode adds a limitation |

A user sees only what their own permissions allow, so two people can get different reports for
the same run. Give a shared service principal the access above if you want one consistent view,
for example for `sweep` in a scheduled job.

## Setting it up for a team

1. **History table.** Pick a schema, for example `team_ops.joblens_runs`. Grant the principals
   that run joblens MODIFY on it, and your analysts SELECT. The first `save()` creates it.
2. **Steps table.** The same for `joblens_steps`, if you use `track()`.
3. **Webhook.** Store the Slack URL in a secret scope. Pass `slack_secret="<scope>/<key>"` to the
   report notebook. The URL is never written to job settings, logs or reports.
4. **Billing.** Grant SELECT on the system billing tables. Billing rows arrive hours after a run
   ends, so a cost shown right after a run is an estimate.
5. **Event logs.** Set `cluster_log_conf` to a Volume path on the job clusters you want skew and
   spill for. Logs can be large, so joblens reads at most 200 MB compressed and 1 GiB
   decompressed per cluster.
6. **Model summary.** Set `llm_endpoint` to a serving endpoint in your workspace. See what is sent
   in the README. Leave it unset to send nothing.

## Cost of running it

- Reading system tables from outside a job uses a SQL warehouse (`warehouse_id`). A stopped
  warehouse starts, and a serverless one bills for the seconds it runs. joblens sends two queries
  per diagnosis (statements and, if `billing_view` is set, billing), each covering the run and its
  baseline, limited to the time range of those runs, with a 30 second wait.

- `diagnose` makes one run read, one job read, and up to 10 more run reads for the baseline.
- `sweep` multiplies that by the number of jobs. The defaults (50 jobs, 4 parallel) are meant to
  stay under API rate limits. Raise them only after checking your limits.
- Table statistics run `DESCRIBE HISTORY` and `DESCRIBE DETAIL` once per input table. Query
  history reads up to 8 pages of 250 statements per run.

## Privacy

- SQL text is not stored or shown. The default preview is the statement type and a fingerprint.
  With `store_sql_text=True` it is the normalized text with literals removed, and nothing at all
  if a literal might remain.
- The history table stores headlines, summaries, suspects and flagged metrics. These contain task
  keys, setting values and commit hashes. They do not contain parameter values or SQL.
- The model endpoint receives only the facts described in the README.

## Turning sources off

`diagnose(..., collectors=False)` and `joblens ... --no-collectors` skip every optional source.
Billing, event logs and the model are off until you configure them. Environment variables
(`JOBLENS_HISTORY_TABLE`, `JOBLENS_STEPS_TABLE`, `JOBLENS_BILLING_VIEW`, `JOBLENS_LLM_ENDPOINT`,
`JOBLENS_RATES_FILE`, `JOBLENS_BASELINE`, `JOBLENS_WARN_IF_SLOWER_PCT` and the others in the
README) set organisation defaults. Explicit arguments beat `configure()`, which beats the
environment.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| "Could not list runs" or "Could not read run" | No Can View on the job, or wrong workspace profile |
| Report says "No input tables found" | Pass `inputs=[...]` or name them in a task parameter such as `input_table` |
| Cost is "relative" instead of dollars | No billing view and no rates file configured |
| "No billing rows exist for this run yet" | The run is too recent. Billing lags by hours |
| No statements from query history | The API may list warehouse queries only. See docs/VERIFY.md |
| Table and step features say there is no Spark session | You are running from a laptop. Run in a notebook or job |
