**orders\_daily** · job 4182, run 9120455
**Slower than usual**: 39 min instead of the usual 21 min \(\+88%\)

This run took 39 min, 18 min longer than the usual 21 min. The most likely reason is a slower SQL statement: a MERGE statement went from 10 min to 30 min. Also possible: much more data spilled from memory to disk than usual.

**Most likely cause**: A SQL statement went from 10 min to 30 min
_High confidence · accounts for nearly all of the slowdown_
- Open the slowest statement in query history and compare its query profile with an earlier run.
- Check the tables it reads for more files or a changed layout \(OPTIMIZE, clustering\).
- Look for a changed join order or a missing filter after a code change.

**Other possible causes**
- Much more data spilled from memory to disk than usual (Medium confidence)

**What changed**
| Metric | Usual | This run | Change |
|---|---:|---:|---:|
| Run duration | 21 min | 39 min | \+88% |
| Task time, all tasks | 21 min | 39 min | \+88% |
| Execution time | 19 min | 37 min | \+95% |
| transform\_orders: duration | 12 min | 31 min | \+155% |
| SQL compute time | 70 min | 3.1 h | \+167% |
| SQL spill to disk | 0 B | 38.0 GiB | new |
| SQL time | 12 min | 31 min | \+167% |

Cost: 3.1 h of SQL compute \(\+167% vs the usual\). This is compute used, not dollars.

**What joblens could not check**
- Could not read the source of /Repos/team/ingest\_orders and 2 more to find input tables.
- No input tables found. Pass inputs=\[...\] or name them in a task parameter such as input\_table.
- No input size data was available, so data growth and file counts could not be checked.

[Open run](https://example.cloud.databricks.com/#job/4182/run/9120455)
