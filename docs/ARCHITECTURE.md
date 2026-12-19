# Architecture

joblens answers one question: why is this run different from the job's usual runs? It does this
in four steps, and each step is a small module you can read on its own.

```text
collect            compare             rules                narrate and output
Jobs API    -->    median and MAD  --> 13 rules, each   --> template (or verified LLM) summary
+ optional         per metric          returns Suspects     HTML, text, Markdown, JSON, table,
  enrichers                            with confidence      webhook
```

## 1. Collect

`collectors/jobs.py` reads a run and turns it into a `RunSnapshot`: durations, queue and set-up
time, tasks, compute settings per task, the Git commit, job parameters. Every call is wrapped.
A denied or failed call returns a **limitation** string instead of raising.

Optional collectors add numbers to `RunSnapshot.extras` (numeric) and `.attrs` (labels), or to
`.statements` and `.steps`. They run in `api._diagnose` for the target run and each baseline run:

| Module | Adds | Source |
|---|---|---|
| `tables.py` | `input.bytes`, `input.files`, `input.rows_written` | `DESCRIBE HISTORY` and `DESCRIBE DETAIL` |
| `clusters.py` | `cluster.*` counters, `task.<key>.workers_observed` | cluster events |
| `queries.py` | `snap.statements`, `queries.*` totals | query history |
| `steps.py` | `snap.steps` | the table `track()` writes |
| `eventlogs.py` | `spark.skew_ratio`, `spark.straggler_s`, `spark.*_spill_bytes` | Spark event logs |
| `billing.py` | `cost.billed_usd`, `cost.billed_dbus` | billing system tables |
| `cost.py` | `cost.node_hours`, `cost.estimated_usd` | derived from the above and a rates file |

`session.Session` carries state shared by one `diagnose` call: the SDK client, the config, an
optional Spark session and a cache, so a table history is read once, not once per run.

Third parties can register a function in `api.ENRICHERS` with the signature
`(client, snapshot, config) -> list[str]`. It adds extras and returns limitations.

## 2. Compare

`analysis/baseline.py` picks up to `baseline` (default 10) earlier **successful** runs of the same
job, newest first, optionally limited by age or by identical parameters. Fewer than 3 runs adds a
limitation and caps every confidence at 0.6 times its value.

`analysis/compare.py` flattens each run into named metrics (`wall_s`, `task.<key>.duration_s`,
`input.bytes`, `cluster.nodes_lost`, ...) and compares the target with the baseline:

- numeric: median and MAD of the baseline, with a floor on the scale so a flat history does not
  turn noise into a huge score. Flagged when |z| exceeds 3 or the ratio exceeds 1.5, and the
  change is also large in absolute terms (5 seconds, 10 percent, 1 MiB for bytes).
- categorical (node type, commit, runtime): flagged when the target value never appeared in the
  baseline.

`analysis/statements.py` and `analysis/steps.py` do the same per SQL statement (identified by a
fingerprint, see `analysis/fingerprint.py`) and per tracked step.

## 3. Rules

A rule is a function `Ctx -> list[Suspect]` in `rules/`, registered in `rules/__init__.py`. `Ctx`
gives it the target, the baselines, the compared metrics, the statement and step diffs and the
config. A rule reads metrics, decides whether its cause fits, and returns a `Suspect`:

- `confidence`: how sure the rule is. Start from a constant per rule and pass it through
  `ctx.confidence(...)`, which applies the low-history cap.
- `explained_share`: the fraction of the slowdown the cause accounts for, or `None` if unknown.
- `evidence`: the numbers behind it. `fixes`: what to try.

Suspects are ranked by `confidence * (explained_share or 0.5)`. Shares can overlap, because two
causes can each explain most of one slowdown. A rule that raises is isolated: it becomes a
limitation and the other rules still run.

Rules only fire when the run is slower (`ctx.slower`), except where noted in the code.

### Adding a rule

1. Add `rules/my_rule.py` with a function returning `list[Suspect]`.
2. Add it to `RULES` in `rules/__init__.py`.
3. Add a scenario to `tests/test_matrix.py`. A test there fails if a registered rule has no
   scenario, and each scenario must make its rule the top cause.
4. Add a row to the table in the README.

### Adding a data source

1. Write a collector that takes a `Session` and a `RunSnapshot`, adds extras, and returns
   limitations. Never raise for a denied call.
2. Call it in the `steps` list in `api._diagnose`.
3. Keep the source optional: a missing source must change nothing in the report except one
   limitation, and only when the user could reasonably expect it.

## 4. Narrate and output

`narrate.py` writes the headline and summary from a template, so the default needs no model.
`narrate_llm.py` is optional: it sends a small facts payload to a serving endpoint and accepts the
answer only if every number is in the facts (see the README).

`report/` renders the `Report`: `render_text`, `render_html` (inline CSS, no scripts, escaped),
`render_markdown` (GitHub and Slack, escaped for each), `save` (one row per report), `notify`
(webhook, https only, the URL is never logged).

## Design rules

- **Never raise in `in_job` mode.** joblens runs inside the job it observes and must not fail it.
  Outside that mode, unusable input (no auth, unknown run) raises `JoblensError`.
- **Say what is missing.** Every absent source adds a limitation. A report that looks complete
  but silently lacked data would be worse than no report.
- **Numbers come from the analysis.** Cost is labelled exact, estimated or relative, and never
  presented as more than it is. The model summary cannot add numbers.
- **Treat job content as untrusted.** Task keys, parameters and SQL come from other people.
  Everything is escaped on output, SQL text is not stored by default, and literals are removed
  from previews.
- **Secrets never appear in logs, errors or reports.** This covers the webhook URL.
