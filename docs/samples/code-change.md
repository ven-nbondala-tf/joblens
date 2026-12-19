**orders\_daily** · job 4182, run 9120455
**Slower than usual**: 44 min instead of the usual 21 min \(\+114%\)

This run took 44 min, 24 min longer than the usual 21 min. The most likely reason is a code change: task transform\_orders became 24 min slower after the commit changed from 4e1c2a9 to b93d07e.

**Most likely cause**: Code change in commit b93d07e
_High confidence · accounts for nearly all of the slowdown_
- Start with task transform\_orders, which took 24 min longer.
- Review the diff between the two commits, starting with the code those tasks run.
- Re-run the previous commit on the same input to confirm the change is the cause.

**What changed**
| Metric | Usual | This run | Change |
|---|---:|---:|---:|
| Run duration | 21 min | 44 min | \+114% |
| Task time, all tasks | 21 min | 44 min | \+114% |
| Execution time | 19 min | 43 min | \+123% |
| transform\_orders: duration | 12 min | 36 min | \+199% |
| Git commit | 4e1c2a9 | b93d07e | changed |
| Compute \(node-hours\) | 3.1 | 6.6 | \+114% |

Cost: 6.6 node-hours \(\+114% vs the usual\). This is compute used, not dollars. Pass a rates file for a dollar estimate.

[Open run](https://example.cloud.databricks.com/#job/4182/run/9120455)
