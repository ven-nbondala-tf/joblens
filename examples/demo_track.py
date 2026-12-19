"""Time the steps of a task, so a slow run can be traced to one of them."""

import joblens

# The ids come from job parameters: {{job.id}} and {{job.run_id}}.
joblens.set_run(job_id=123, run_id=456, task_key="etl")

with joblens.track("load_orders"):
    orders = spark.table("main.sales.orders")  # noqa: F821


@joblens.track("transform")
def transform(df):
    return df.groupBy("customer_id").count()


result = transform(orders)

with joblens.track("write"):
    result.write.mode("overwrite").saveAsTable("main.sales.order_counts")

joblens.flush()  # one table write for all steps, at the end of the task
