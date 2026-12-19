# PC work and monitoring

Follow the [assignment rules](COORDINATOR.md). Use Remote Control for PC work. Keep the private ledger,
meter, logs and score comparisons on the PC. If disconnected, preserve progress and wait for access.

For an authorized [review](../REVIEW.md), run the launcher on the designated PC. It checks availability
and records the reviewer selection under the PR number. No task registration, usage estimate or exception
is needed. Check the review report and PR for completion. A launch record alone proves only selection.

The service samples usage every 15 minutes. Run `python tools/usage_meter.py report` from the main
checkout for account-wide usage, whether a reviewer of each provider may start, and recent reviews.
Other sessions may contribute to the totals. Each provider's `available` and `why` in the status
apply the reviewer check. The pace and allowances under `schedule` belong to the disabled scheduled
dispatch and do not govern assignments or reviews.

Use `python tools/coordinator.py status` for the PC pause, provider availability and legacy task records. The commands
`pause` and `resume` control the PC pause separately from Claude's cloud project. Keep recurring
development disabled. Leave scheduled dispatch commands unused.

Existing tasks may still use `--interactive <task>` as a label. Close your own open record with
`python tools/coordinator.py interactive-finish <task> done` or use `cancelled` for abandoned work.
Leave other sessions' records alone. Job notes are optional and never block a stop.
