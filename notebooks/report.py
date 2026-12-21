# Databricks notebook source
# MAGIC %md
# MAGIC # joblens report
# MAGIC Add this notebook as the **last task** of a job. It explains whether this run is slower than
# MAGIC usual and why. It never fails the job unless you set `fail_if_slower_pct`.
# MAGIC
# MAGIC The next cell installs joblens from PyPI. On classic compute you can instead add
# MAGIC `joblens>=0.1.7,<0.2` as a PyPI library of this task and delete the cell. Without access
# MAGIC to PyPI, change it to the path of the wheel in a Unity Catalog volume.

# COMMAND ----------

# MAGIC %pip install "joblens>=0.1.7,<0.2"

# COMMAND ----------

dbutils.widgets.text("job_id", "")
dbutils.widgets.text("run_id", "")
dbutils.widgets.text("self_task_key", "joblens_report")
dbutils.widgets.text("warn_if_slower_pct", "")
dbutils.widgets.text("fail_if_slower_pct", "")
dbutils.widgets.text("baseline", "10")
dbutils.widgets.text("history_table", "")  # for example team_ops.joblens_runs
dbutils.widgets.text("slack_secret", "")  # "<secret scope>/<key>" holding the webhook URL

# COMMAND ----------

from joblens.notebook import run_report

w = dbutils.widgets.get
report = run_report(
    job_id=w("job_id"),
    run_id=w("run_id"),
    self_task_key=w("self_task_key"),
    warn_if_slower_pct=w("warn_if_slower_pct"),
    baseline=w("baseline"),
    history_table=w("history_table"),
    slack_secret=w("slack_secret"),
    get_secret=dbutils.secrets.get,
)

# COMMAND ----------

# Opt-in only: fail this task when the run is slower than the limit. Leave empty to never fail.
limit = w("fail_if_slower_pct").strip()
if limit:
    report.raise_if_slower(float(limit))
