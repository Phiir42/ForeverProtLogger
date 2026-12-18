# Check of a1b4ac8..be14061

Claude Code checked its own fixes for the [review of `b2d2fb2..3b7cd22`](review-b2d2fb2-3b7cd22.md), the commits
`a1b4ac8..be14061` on `claude/head-review`, on 9 December 2026.

Method: four reviewers, one per area (threat, export snapshots, export values, documentation), read the commits and
ran them on the Forever client's SavedVariables and combat logs of 9 December. A verifier per area then tried to
refute each finding. They confirmed 24 findings and refuted 1. The IDs restart in each area (`threat-1`, `docs-1`)
and don't continue the earlier review's. Each fix went in its own commit, except where the table groups findings,
with a test that fails without it where the change is in code. Each was checked with the full suite and a comparison
of the default, Zul'Farrak `--snapshot 9`, `--snapshot 11` and `--snapshot 12` exports and `--list-snapshots` with
those of `be14061`. The three threat fixes were made by a subagent on the branch `claude/threat-fixes` (`a2a9b06`,
`26de4af`, `a38ea66`, which their messages name), checked there by one refuter each, and cherry-picked. Then an
independent refuter checked each of the other commits; see [Verification](#verification).

## Addressed on `claude/head-review`

| Finding | Commit | Change |
|---|---|---|
| threat-1 | `20d4553` | The interval after a first reading that moved off 0 after more than one event of yours on the mob is marked late and left out |
| threat-2 | `31122c7` | A cached buff read at a pull's start widens only the log lines the Righteous Fury replay reads, not those behind the pull's targets and intervals |
| threat-5 | `40d4fbd` | The printout notes late rows, and the CSV has a `late` column |
| threat-3, threat-6, docs-2, docs-3 | `ecbcdb1` | The README gives the time-shift scan's result instead of "every shift scores alike", and no longer counts #107's reading of 400 as one after a single hit: it came from the corpse after a killing white swing |
| export-snapshots-1, -5 | `59beaf4` | A return to an earlier stat value with a different result is a step, and a repeated snapshot keeps its place in the changes. A conversion whose changes are all next to steps keeps its constants.yaml value with a note naming them |
| export-snapshots-2, -3 | `c5ab05c` | The unread-aura evidence counts your own stat buffs, and not resistances, periodic mana, or an oil on the snapshot's own weapon |
| export-snapshots-4, docs-5, docs-11 | `f3a9f7c` | The exporter stops on a slimmed default snapshot, names the slimmed snapshots in effect for pulls and counts the hits it leaves out by reason; `--list-snapshots` says what slimming removes |
| export-values-2, -3 | `585ed86` | Negative and "to All" resistance lines are listed outside the score; `--gear` doesn't score a shield when no shield is worn |
| docs-4 | `56f2c75` | The README says the bank was scanned and the addon switched logging on |
| export-values-1, docs-1, -6, -7, -8, -9, -10 | `2fb35aa` | Corrections to the earlier record and the handoff; the deferred login snapshot (export-2's remainder) is a handoff item |
| docs-6 | `dab4f94` | The design doc moves what the 0.3.0 and 0.4.0 data show out of its assumed list (the earlier review's addon-6) |

Found while testing these fixes, not by the check: a snapshot that lists no aura while its stats show buffs entered
the conversion fits as buff-free. Snapshot #12 has Warchief's Blessing's 300 health in its stats without listing it.
Over every subset of the eleven level-48 snapshots, 62 subsets with #12 gave a wrong health per Stamina. Such a
snapshot is left out of the fits since `b7f8754`, and the notes name it. That costs #12's sound Agility point: 14 more
subsets give a wrong Agility per crit, each the same as without #12, where a skill-up hides between two snapshots.

Refuted: threat-4. `threat_join.py` counts a cast on another mob as threat spread over every mob, so a row paired
across a target change with such a cast is left out. That is the documented, conservative rule: it gives fewer rows,
never a wrong number, and no Durotar row is lost to it. Whether such a cast adds threat on the engaged mob hasn't
been seen in game; the handoff's dungeon-recording item asks for that check.

Not done:

- threat-3's optional change: scoring every shift on one set of intervals (the union over the shifts of the died,
  stale and late marks), so that the scan compares shifts on the same intervals.
- export-values-1's optional guard: a check in `fpl_export.logv` against non-finite values. `rnd` already writes
  `NaN` as null, and `d9acd4b` keeps the model's value for a rate without a denominator.
- export-snapshots-4's remainder: reading a slimmed snapshot's texts back from `DB.texts`, a handoff item. From the
  21st snapshot (#1 slimmed) the Zul'Farrak recipe changes 4 values slightly; from the 22nd (#1 and #2), 13, five of
  them to the model's values. `2fb35aa`'s message says 13 from the 21st.
- docs-7: export-2's remainder, the login snapshot the addon deferred past pull #1, is a handoff item.

## Verification

Six refuters tried to break the commits other than the threat fixes: `59beaf4`, `c5ab05c`, `f3a9f7c`, `585ed86`,
`b7f8754` and the records (`56f2c75`, `2fb35aa`, `dab4f94`), each on an archive copy, with the 9 December data and
hand-built snapshots. `585ed86` held. The others found 5 medium and 17 low problems. None changes a value of the
9 December exports; each needs a subset of the snapshots, slimmed copies or hand-built ones.

| Commit | Problem | Outcome |
|---|---|---|
| `59beaf4` | Medium: a step clears the values remembered before it, so a later return to one of them isn't compared. A hand-built #16 at Agility 60 after #13's crit step gives `AGI_PER_CRIT` 16.399 against 15.823 | Not done, below |
| `59beaf4` | A stat that never changed got the step as its reason; a return step was worded "unchanged between" | `a886639` |
| `59beaf4` | A return step's span also leaves out changes between snapshots that repeat earlier results | Not done |
| `59beaf4` | The README missed cases the fit can't see; the CHANGELOG lacked "since the last step"; Spirit regeneration is fitted over one snapshot per state | `15509ac` |
| `59beaf4` | A snapshot left out for an unknown buff went unnamed, and the change across it still counts | Named in `a886639`; the change still counts |
| `c5ab05c` | Medium: a snapshot whose stats no other snapshot shares isn't checked (#13 with its aura list emptied exports with `KINGS` 1.0); a twin that also lists an unknown aura was skipped | Twin: `a886639`. No twin: stated in `15509ac`, handoff item |
| `c5ab05c` | Blessing of Wisdom's mana arrives as periodic energize, like Mana Spring's, so your own Wisdom may cause false stops, and `buff_independent` subtracts its mp5 | Handoff, for Codex (the buff table); needs a snapshot taken under Wisdom |
| `f3a9f7c` | Medium: the JSON didn't name slimmed snapshots, whose loss also changes the tooltip bases and level shifts (12 values of the default export with #1 to #4 slimmed) | `a886639`: `checks.slimmed_snapshots` and a wider note. Notes per value wait for reading `DB.texts` back |
| `f3a9f7c` | "its weapon ... gone", though the addon keeps the weapon; the rank reasons didn't add up | `a886639` |
| `b7f8754` | Medium: Spirit regeneration and its intercept got the generic note when leaving #12 out left one Spirit value | `a886639` |
| `b7f8754` | A `"<secret>"` rating on another snapshot raised `TypeError` | `a886639` |
| `b7f8754` | The message's counts, and the cost of leaving #12 out | Below; the CHANGELOG states the cost (`15509ac`) |
| records | Medium: `2fb35aa` links this record, which wasn't committed | Committed with this record |
| records | The bank's "first scan" (an earlier scan at 13:37:58 was overwritten); "15 consumable stacks" (the scan keeps 15 item IDs, 35 items) | `15509ac` and the handoff |
| records | The read counts show `UNIT_THREAT_LIST_UPDATE` firing in combat | `15509ac` |
| records | The queued login snapshot's wording; addon-6 still open in the committed record | The handoff and the earlier record, committed with this one |

Corrections to commit messages, which can't change without changing the hashes cited here:

- `b7f8754`: "the other counts drop by one" holds for `MANA_PER_INT` and `INT_PER_SPELL_CRIT` (n 7 to 6) and
  `SPI_REGEN` and `REGEN_BASE` (10 to 9); `AP_PER_STR`, `AGI_PER_CRIT` and `AGI_PER_DODGE` keep theirs, and the crit
  step is now named between #11 and #13. Over the 2036 subsets of two or more level-48 snapshots, leaving #12 out
  fixes `HP_PER_STA` in 62 (48 measured right, 14 to constants.yaml's 15) and adds 14 wrong `AGI_PER_CRIT` values,
  but also replaces measured values with constants.yaml's: `INT_PER_SPELL_CRIT` in 256 (48.077 to 54),
  `AGI_PER_CRIT` in 72 and `AGI_PER_DODGE` in 2 (15.823 to 20), and `MANA_PER_INT` (256) and `AP_PER_STR` (8) with the
  same value. `SPI_REGEN` and `REGEN_BASE` lost their value in 32; since `a886639` they keep constants.yaml's.
- `2fb35aa`: see export-snapshots-4 above. addon-6's threat reads through whole pulls come from 0.3.0 pulls but for
  2 of 64.
- `c5ab05c`: your own Blessing of Kings, alone, is caught only when another snapshot has the same stats.

Not done from this round:

- Shifting the remembered values by each step instead of clearing them (the first `59beaf4` problem). Tried: it
  changes no value in any of the 2036 subsets. In 20,000 simulated series per mix of lasting steps and one-snapshot
  offsets, it cut wrong values by 20–33%, but with one-snapshot offsets alone it turned 627 right values into
  constants.yaml's against 360 wrong ones removed, and that value is off itself (`AGI_PER_CRIT` 20). The rule stays;
  the README states its limits.
- Narrowing a return step's span by repeated results, and treating a left-out snapshot as a break in the changes.

Final checks at `15509ac`: the full suite ran 538 tests, OK, with 1 skipped (the Zul'Farrak rotation comparison,
which needs local exports). The default, Zul'Farrak `--snapshot 9` and `--snapshot 11` exports keep every value of
`be14061`'s; sample counts, notes and the null `checks.slimmed_snapshots` differ. `--snapshot 12` stops as before,
now naming Blessing of Kings, and `--list-snapshots` is unchanged. The branch `claude/threat-fixes` is kept because
the threat commits' messages name its hashes.
