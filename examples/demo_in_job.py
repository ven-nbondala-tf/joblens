"""The same thing as notebooks/report.py, written as plain code."""

from joblens import diagnose

r = diagnose(job_id=123, run_id=456, mode="in_job", self_task_key="joblens_report",
             warn_if_slower_pct=50)
r.show()
r.save("team_ops.joblens_runs")
r.notify(slack_webhook="https://hooks.slack.com/services/<your-webhook>", only_if_regressed=True)
