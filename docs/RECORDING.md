# Recording the demo video and screenshots

This is the script for a short demo of joblens in a real Databricks workspace, and for the
screenshots in the README. It covers every way to call `diagnose`. Follow it step by step, or
hand the [agent prompt](#prompt-for-a-browser-agent) at the end to a browser agent (for example
Claude in Chrome) and screen-record while it clicks.

What you end up with:

| File | What | Where it goes |
|---|---|---|
| `joblens-demo.mp4` | The full walkthrough, 5 to 7 minutes | GitHub release asset, linked from the README |
| `docs/media/01-quick-start.gif` … `docs/media/08-cli.gif` | One short clip per way of calling it, 10 to 20 seconds each | In the repo, shown in the README |
| `docs/images/*.png` | Real screenshots of the report card | In the repo, replacing the rendered samples |

## 1. Prepare a demo job (once, about 30 minutes)

A demo only works if there is something to find. Make a job that has a clean history and one slow
run with a known cause.

1. Create a small repo (or a folder in an existing one) with a notebook `transform_orders` that
   reads `samples.tpch.orders`, aggregates by customer and writes to
   `main.joblens_demo.order_totals`.
2. Create a job `joblens_demo` with three tasks (`ingest_orders`, `transform_orders`,
   `publish_marts`) that runs that notebook **from the Git source** on a job cluster with 2
   workers. Git matters: without it the code-change cause cannot be found.
3. Run it 10 times (Run now, or a schedule every 15 minutes for a few hours). These are the
   baseline runs.
4. Make one run slower **on purpose**, and write down which cause you used, so you can check that
   joblens names it:
   - **Code change**: commit a change to `transform_orders` that adds a cross join or a
     `.repartition(1)`, push, run once.
   - **Compute change**: set workers from 2 to 1, run once (then set it back).
   - **Serverless SQL**: a second job on serverless that runs a `MERGE`; make the merge
     condition non-selective for one run.
5. Add the joblens report task to the job (see the README) so the last runs also show the in-job
   card.
6. Create `main.tools` (or use any schema you can write to) for `joblens_runs` and
   `joblens_steps`.

Install the wheel in a volume and import `examples/walkthrough.py` as a notebook. Fill in its
widgets: the job id, the slow run id, a normal run id and one input table.

## 2. Recording settings

- 1920×1080, 30 fps. Browser zoom 110 percent so code and the card are readable on a phone.
- Light theme for the main video. Record one dark-theme screenshot separately.
- Close other tabs, turn off notifications, use a clean browser profile.
- Hide or blur anything private: workspace URL, your email, other users' names, real table
  names. Use a demo workspace if you can.
- Record each scene as a separate clip. It is much easier to re-record one scene than the whole
  video.
- Keep the mouse still while the narration explains; move it only to point at what is described.

## 3. Scene-by-scene script

Each scene lists what to do on screen and what to say. The narration is a guide, not a script to
read word for word. Times are targets.

| # | On screen | Narration | Clip |
|---|---|---|---|
| 0 | The Jobs UI: `joblens_demo` run history, one bar much taller than the rest. (10 s) | "This job usually takes about 4 minutes. Last night it took 11, and it still succeeded, so nobody got an alert." | — |
| 1 | Walkthrough notebook, run the `%pip install` cell, then cell 1: `diagnose(job_id=job_id).show()`. Scroll slowly through the card. (45 s) | "joblens compares the latest run with the job's last 10 successful runs. It says the run was slower than usual, by how much, and the most likely reason: a code change in one commit, with the task that slowed down and the diff link." | `01-quick-start.gif` (only the call and the top of the card) |
| 2 | Click **view diff** in the card. The GitHub compare page opens. Point at the added line. (15 s) | "The diff link goes straight to the change between the last good commit and this one." | — |
| 3 | Cell 2: `diagnose(run_id=slow_run_id, baseline=20)`. (15 s) | "You can point it at a specific run, and compare with more history." | `02-run-id-baseline.gif` |
| 4 | Cell 3: `baseline_since="14d", match_params=True`. (15 s) | "If the job runs with different parameters, only compare with runs that had the same ones, and only recent history." | `03-since-match-params.gif` |
| 5 | Cell 4: `inputs=[input_table]`. Point at **Input size** in What changed. (20 s) | "Tell it which tables the job reads and it also checks input size and file counts, so it can tell more data apart from slower code." | `04-inputs.gif` |
| 6 | Cell 5: `joblens.compare(baseline_run_id=..., run_id=...)`. (15 s) | "Or compare with one run you know was fine." | `05-compare.gif` |
| 7 | Cell 6: `warn_if_slower_pct=20` and `show(all_metrics=True)`. Expand **All compared metrics**. (20 s) | "A stricter threshold, and every metric it compared, not only the ones that changed." | — |
| 8 | Cell 7: `collectors=False`. Then cell 8 with the rates file. Point at the cost line. (25 s) | "Jobs API only, for the fewest permissions. And with your own prices it estimates the cost in dollars, labelled as an estimate." | `06-cost.gif` |
| 9 | Open **What joblens could not check**. (15 s) | "When it cannot read a source, it says so here, so you know what it could not rule out." | — |
| 10 | Cell 9: `print(r.to_text())`, then `print(r.to_markdown())`. (20 s) | "The same report as text, or Markdown for a pull request or Slack." | — |
| 11 | Cell 10: `r.save(...)` and the `display` of the history table. (15 s) | "Save every report to a Delta table to track regressions over time." | — |
| 12 | Jobs UI: the job's tasks, with `joblens_report` last. Open a run, click the `joblens_report` task, show the card in its output. Then the Slack message. (40 s) | "Add it as the last task of the job and every run checks itself. It never fails your job, and it can post to Slack when a run is slower." | `07-in-job.gif` |
| 13 | A notebook with `joblens.track(...)` around two steps. Run the job, then `diagnose` and point at **Tracked steps**. (30 s) | "To see which step inside a task got slower, time the steps. joblens picks them up on the next run." | — |
| 14 | Terminal: `joblens diagnose --job-id <id>`, then `--format markdown`, then `joblens sweep --since 1d --only-regressed`. (30 s) | "The same from a laptop or in CI, and a sweep across all your jobs." | `08-cli.gif` |
| 15 | Back to the card. (10 s) | "That's joblens: why a job got slower, with the evidence and what to try next." | — |

## 4. Screenshots to take

Take these from the walkthrough notebook at 100 percent zoom, cropped to the card. Save them with
these names in `docs/images/` to replace the rendered samples, and update the caption under the
first image in the README to say they come from a real workspace.

| File | What |
|---|---|
| `code-change-light.png` | Cell 1, light theme, the whole card |
| `code-change-dark.png` | The same, dark theme |
| `mixed-causes-light.png` | A run where workers were reduced and input grew, showing "Other possible causes" |
| `serverless-statement-light.png` | The serverless job's slow MERGE run, showing "SQL statements" |
| `normal-light.png` | A normal run |
| `in-job-task.png` | The `joblens_report` task output in the job run page |
| `slack.png` | The Slack message |

## 5. Edit, compress, publish

Trim each clip and make the GIFs (needs `ffmpeg`):

```bash
# trim a clip: from 3 s, 18 s long
ffmpeg -ss 3 -i scene03.mov -t 18 -c:v libx264 -preset veryfast -crf 23 -an scene03.mp4

# GIF at 960 px wide, 12 fps, good palette, usually 1-4 MB for 15 s
ffmpeg -i scene03.mp4 -vf "fps=12,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse" docs/media/02-run-id-baseline.gif

# join the scenes into the full video
printf "file '%s'\n" scene*.mp4 > list.txt
ffmpeg -f concat -safe 0 -i list.txt -c copy joblens-demo.mp4
```

- Keep each GIF under about 5 MB, or GitHub will not render it inline. Lower `fps` or `scale` if
  it is bigger.
- Do not commit the full MP4 to git: it bloats every clone. Attach it to a GitHub release
  (`gh release create v0.1.0 joblens-demo.mp4`), or edit the README on github.com and drag the
  file into the editor, which uploads it and inserts a link.
- Add a "Demo" section to the README under the first screenshot:

  ```markdown
  ## Demo

  https://github.com/ven-nbondala-tf/joblens/releases/download/v0.1.0/joblens-demo.mp4

  | In a notebook | As the last task of a job | Command line |
  |---|---|---|
  | ![](docs/media/01-quick-start.gif) | ![](docs/media/07-in-job.gif) | ![](docs/media/08-cli.gif) |
  ```

## Prompt for a browser agent

Paste this into a browser agent that can drive your Databricks workspace (for example Claude in
Chrome), fill in the brackets, start your screen recorder, then send it. The agent pauses between
scenes so you can cut cleanly.

```text
You are helping me record a demo of joblens, a Python library that explains why a Databricks job
run got slower. I am screen-recording everything you do, so move deliberately, wait for each
cell to finish, and pause 3 seconds at the end of every step. Do not open anything that is not
listed. Do not type secrets. If a cell fails, stop and tell me the error instead of fixing it.

Workspace: [workspace URL]
Walkthrough notebook: [path, e.g. /Workspace/Users/me/joblens/walkthrough]
Demo job: [job name] (job id [id])
Slow run id: [id]   Normal run id: [id]   Input table: [catalog.schema.table]

Steps:
1. Open Jobs & Pipelines, open the demo job, and show the run history chart for 10 seconds.
2. Open the walkthrough notebook. Set the widgets to the values above.
3. Run the %pip install cell and wait for it to finish.
4. Run the cell under "1. The latest run of a job". When the card appears, scroll down through
   it slowly, about one screen every 4 seconds, then scroll back to the top. Say "scene 1 done".
5. In the card, click "view diff". Wait 8 seconds on the GitHub page, then close that tab.
   Say "scene 2 done".
6. Run each of the cells under headings 2 to 8, one at a time. After each, scroll so the top of
   the card is visible and wait 5 seconds. Say "scene N done" after each.
7. In the last card, click "What joblens could not check" to expand it. Wait 5 seconds.
8. Run the cells under heading 9 one at a time and wait 5 seconds after each.
9. Run the cells under heading 10 and wait until the table shows.
10. Go to the demo job, open its latest run, click the joblens_report task, and scroll through
    its output slowly.
11. Tell me you are finished and list any step that did not go as described.
```

The terminal scene (14) and the `track()` scene (13) are easier to record by hand.
