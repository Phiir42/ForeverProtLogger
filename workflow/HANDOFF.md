# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Open work

The 0.3.2 release on local `master` uses archived combat and SavedVariables to
calibrate Holy crit, Righteous Fury mitigation and the Krol'dok four-piece bonus. The
[changelog](../CHANGELOG.md) lists the changes and the
[archive checks](../docs/parser-validation.md) give the combat log evidence.

- **Next dungeon recording.** The saved data checked on 9 December has
  24 pulls from addon 0.2.0. Check `/fpl threat` before a run with 0.3.2,
  then save the run with `/reload`. With the matching native log, run
  `scripts/threat_join.py --summary-only` to compare the two Righteous Fury
  predictions. Verify the observed target aggro losses and whether the client
  exposes live Holy spell power at pull start. The [README](../README.md)
  describes the fields and the fit.
- **Krol'dok spell power.** In the 6 December log Holy spell power rose from
  67 to 89 after Shadow Oil had expired. The later boss gear records show no
  temporary weapon enchant. The source of the extra 22 points is still unknown.
  Future exports pair the addon's Holy reading with the native log reading.
- **Bank gear.** The current SavedVariables have no bank scan. Open the bank
  once with the addon loaded and save the session before evaluating bank gear.
- **Krol'dok five-piece.** The latest level-48 sheet has five pieces. The Zul'Farrak
  pulls were at level 47 with four pieces. A level-48 run can measure the uptime
  of the stacking Stamina proc and the amount of additional health it supplies.
