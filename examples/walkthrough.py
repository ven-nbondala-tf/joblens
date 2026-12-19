# Databricks notebook source
# MAGIC %md
# MAGIC # joblens walkthrough
# MAGIC
# MAGIC One cell per way of calling joblens. Use it to try the tool on your own jobs, and as the
# MAGIC script for the demo recording (see `docs/RECORDING.md`).
# MAGIC
# MAGIC Fill in the widgets at the top with a job you can view. The best demo job runs from a Git
# MAGIC source, has at least 10 successful runs, and has one recent run that was slower.

# COMMAND ----------

# MAGIC %pip install /Volumes/main/tools/wheels/joblens-0.1.0-py3-none-any.whl

# COMMAND ----------

dbutils.widgets.text("job_id", "", "Job id")
dbutils.widgets.text("slow_run_id", "", "A slow run of that job")
dbutils.widgets.text("good_run_id", "", "A normal run of that job")
dbutils.widgets.text("input_table", "", "A table the job reads (catalog.schema.table)")

job_id = int(dbutils.widgets.get("job_id"))
slow_run_id = int(dbutils.widgets.get("slow_run_id"))
good_run_id = int(dbutils.widgets.get("good_run_id"))
input_table = dbutils.widgets.get("input_table").strip()

# COMMAND ----------

# MAGIC %md ## 1. The latest run of a job

# COMMAND ----------

from joblens import diagnose

diagnose(job_id=job_id).show()

# COMMAND ----------

# MAGIC %md ## 2. A specific run, with more history

# COMMAND ----------

diagnose(run_id=slow_run_id, baseline=20).show()

# COMMAND ----------

# MAGIC %md ## 3. Only recent history, only runs with the same parameters

# COMMAND ----------

diagnose(run_id=slow_run_id, baseline_since="14d", match_params=True).show()

# COMMAND ----------

# MAGIC %md ## 4. Tell joblens which tables the job reads (input size and file counts)

# COMMAND ----------

if input_table:
    diagnose(run_id=slow_run_id, inputs=[input_table]).show()

# COMMAND ----------

# MAGIC %md ## 5. Compare with one run you know was fine

# COMMAND ----------

import joblens

joblens.compare(baseline_run_id=good_run_id, run_id=slow_run_id).show()

# COMMAND ----------

# MAGIC %md ## 6. A stricter threshold, and every compared metric

# COMMAND ----------

diagnose(run_id=slow_run_id, warn_if_slower_pct=20).show(all_metrics=True)

# COMMAND ----------

# MAGIC %md ## 7. Jobs API only (fast, fewest permissions)

# COMMAND ----------

diagnose(run_id=slow_run_id, collectors=False).show()

# COMMAND ----------

# MAGIC %md ## 8. Dollar estimate from your own rates

# COMMAND ----------

rates = "/tmp/joblens_rates.yaml"
with open(rates, "w") as f:
    f.write("node_types:\n  i3.xlarge: 0.50\n  i3.2xlarge: 1.00\n")  # your prices per node-hour
diagnose(run_id=slow_run_id, rates_file=rates).show()

# COMMAND ----------

# MAGIC %md ## 9. Other outputs: text, Markdown for Slack or a pull request, JSON

# COMMAND ----------

r = diagnose(run_id=slow_run_id)
print(r.to_text())

# COMMAND ----------

print(r.to_markdown())

# COMMAND ----------

r.to_dict()["suspects"][:1]

# COMMAND ----------

# MAGIC %md ## 10. Save to a history table

# COMMAND ----------

r.save("main.tools.joblens_runs")
display(spark.table("main.tools.joblens_runs").orderBy("generated_at", ascending=False).limit(5))

# COMMAND ----------

# MAGIC %md ## 11. Check many jobs at once

# COMMAND ----------

res = joblens.sweep([job_id], since="7d")
print(res.to_text())

# COMMAND ----------

# MAGIC %md ## 12. Time the steps inside a task (run this in the job's own task, not here)
# MAGIC
# MAGIC `track()` records how long each step takes, so a later report can name the slow one.

# COMMAND ----------

# The ids come from job parameters: {{job.id}} and {{job.run_id}}.
joblens.set_run(job_id=123, run_id=456, task_key="etl")

with joblens.track("load_orders"):
    orders = spark.table("main.sales.orders")


@joblens.track("transform")
def transform(df):
    return df.groupBy("customer_id").count()


result = transform(orders)

with joblens.track("write"):
    result.write.mode("overwrite").saveAsTable("main.sales.order_counts")

joblens.flush()  # one table write for all steps, at the end of the task
