**orders\_daily** · job 4182, run 9120455
**Slower than usual**: 38 min instead of the usual 21 min \(\+82%\)

This run took 38 min, 17 min longer than the usual 21 min. The most likely reason is a compute change: the worker count on 3 tasks went from fixed 8 to fixed 4. Also possible: input grew 59%, close to the 82% runtime increase.

**Most likely cause**: Worker count changed from fixed 8 to fixed 4
_High confidence · accounts for nearly all of the slowdown_
- Revert the cluster setting to the earlier value and compare a run.
- Or right-size on purpose: pick the node type and worker count from the cluster's utilization, not from a default.

**Other possible causes**
- Input grew 59%, close to the 82% runtime increase (High confidence · accounts for most of the slowdown)

**What changed**
| Metric | Usual | This run | Change |
|---|---:|---:|---:|
| Run duration | 21 min | 38 min | \+82% |
| Task time, all tasks | 21 min | 38 min | \+82% |
| Execution time | 19 min | 36 min | \+89% |
| transform\_orders: duration | 12 min | 28 min | \+133% |
| Input size | 183.1 GiB | 291.2 GiB | \+59% |
| Input files | 2,314 | 3,680 | \+59% |
| Input rows | 1,418,812,500 | 2,256,000,000 | \+59% |
| Workers \(3 tasks\) | fixed 8 | fixed 4 | changed |

Cost: 3.1 node-hours \(\+1% vs the usual\). This is compute used, not dollars. Pass a rates file for a dollar estimate.

[Open run](https://example.cloud.databricks.com/#job/4182/run/9120455)
