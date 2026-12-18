"""Diagnose the latest completed run of a job (run this in a notebook or a terminal)."""

from joblens import diagnose

report = diagnose(job_id=123)  # latest completed run versus the previous 10 successful runs
report.show()

# A specific run, with a longer baseline:
# diagnose(run_id=98765, baseline=20).show()
