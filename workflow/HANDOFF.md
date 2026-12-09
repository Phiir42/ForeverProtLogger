# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Open work

- **Righteous Fury threat verification.** At `b2d2fb2` on `master`, the
  threat fit was implemented. It still needs dungeon threat samples from
  addon 0.3.0 and the matching combat log. When a recording is available,
  run `scripts/threat_join.py` on it. Compare physical and Holy threat to
  determine whether the Holy bonus adds to or multiplies the all-threat bonus. The
  [changelog](../CHANGELOG.md) records the fit and the evidence so far.
