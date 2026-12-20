# Refreshing the screenshots

The images in `docs/images` are cards from real runs on Databricks serverless compute. To retake
them after a release:

1. Create one serverless job per scenario with a final `joblens_report` task, run it ten times
   one at a time, then run it once with the slowdown. Runs started together compete for compute and
   make the baseline noisy. The scenarios are a normal run, a slower `track()` step, the same SQL
   getting slower, a new Git commit that adds work, and an input table 2.5 times larger.
2. In a serverless notebook run `%pip install joblens==<version>` from PyPI, then
   `diagnose(run_id=...).show()` for each slow run.
3. Save the card HTML from each output, replace job and run ids with placeholders, and render it
   at a width of 980 pixels with a device scale factor of 2. Take the dark image with host colors
   set, because the card inherits its colors from the notebook.
4. Open every image before committing. Check the whole card is visible and nothing private is in
   it: no workspace URL, ids, email addresses or user names.
