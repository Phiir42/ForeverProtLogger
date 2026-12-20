# PC work and monitoring

Follow the [assignment rules](COORDINATOR.md). Use Remote Control for PC work. Keep the meter readings, logs,
review reports and score comparisons on the PC. If disconnected, preserve progress and wait for access.

For an authorized [review](../REVIEW.md), run the launcher on the designated PC. It checks availability
and records the reviewer selection under the PR number. No task registration or usage estimate is needed.
Check the review report and PR for completion. A launch record alone proves only selection.

The service samples usage every 15 minutes. Run `python tools/usage_meter.py report` from the main
checkout for account-wide usage, whether a reviewer of each provider may start, and the last day's review
launches. Other sessions contribute to the totals.

`python tools/coordinator.py status` prints the PC pause and each provider's `available` and `why`, which
apply the reviewer check. `pause` and `resume` control the PC pause separately from Claude's cloud project.
Review launches append to `inputs/auto/usage/periods.jsonl`, which `report` reads. Its older rows from the
retired scheduled work stay unchanged as history, and so does the task ledger in `.git/fpl-coordinator/`,
which no command reads.
