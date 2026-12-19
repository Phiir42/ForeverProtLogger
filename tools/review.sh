#!/bin/sh
# Launch the independent review of one pull request on Chris's PC and post its report on the pull request.
# Usage (Git Bash, from the checkout root):
#   sh tools/review.sh <codex|claude> <number> (--autonomous <task> | --interactive <task>) [--no-fallback]
#   sh tools/review.sh <codex|claude> <number> (--autonomous <task> | --interactive <task>) --fallback "<reason>"
#   sh tools/review.sh --cleanup <pull request number>
# codex: Codex CLI, GPT-6.3 Astra at medium effort, reviews a pull request Claude wrote.
# claude: Claude Code CLI, Opus 5.5 at medium effort, reviews a pull request Codex wrote.
# --autonomous <task>: the review belongs to the coordinator's assignment <task> (tools/coordinator.py claim or
# delegate). --interactive <task>: it belongs to a task Chris asked for (tools/coordinator.py interactive). Before
# anything else the launcher asks `tools/coordinator.py review-check`, which applies the budget checks for that kind
# of work (REVIEW.md, "Budget check"). When the named reviewer fails them and the author's provider passes, the
# check picks the author's provider as the fallback reviewer and gives the reason; --no-fallback refuses instead.
# --fallback: the named reviewer is already the fallback from the author's own provider, because the other one is
# unavailable for a reason the check cannot see, such as an outage (REVIEW.md, "Fallback reviewer"). The reason goes
# into the posted report's first line with the reviewer's model. The review itself is the same: a new session that
# inherits nothing from the author.
# The reviewer works in its own worktree at the pull request's head ($HOME/CharacterExport-files/Reviews/pr-<N>), so the PC
# service's checkout is never changed. The prompt is REVIEW.md's, the report goes to inputs/review/pr-<N>.md (ignored
# by git), and gh posts it as a comment when gh is installed and signed in.
# Why Codex resumes: in `codex exec` a reviewer can end its first turn with a partial report although nothing is near
# a limit (Chris's FireRed walkthrough, 27 October 2026). Resuming the same session with a "continue" prompt makes it
# finish, so the launcher loops until the last message starts with DONE or BLOCKED (at most MAX_ROUNDS turns).
USAGE="usage: sh tools/review.sh <codex|claude> <pull request number> (--autonomous <task> | --interactive <task>)
       [--no-fallback | --fallback \"<reason>\"], or sh tools/review.sh --cleanup <pull request number>"
usage() { echo "$USAGE${1:+ ($1)}"; exit 2; }
case "$2" in ''|*[!0-9]*) usage;; esac
AGENT=$1; PR=$2; MAX_ROUNDS=${MAX_ROUNDS:-5}
case "$AGENT" in codex|claude|--cleanup) ;; *) usage;; esac
shift 2
KIND=; TASK=; FALLBACK=; NO_FALLBACK=
while [ $# -gt 0 ]; do
  case "$1" in
    --autonomous|--interactive)
      [ -z "$KIND" ] && [ $# -ge 2 ] || usage
      KIND=${1#--}; TASK=$2; shift 2;;
    --fallback)
      [ -z "$FALLBACK" ] && [ $# -ge 2 ] || usage
      FALLBACK=$(printf '%s' "$2" | tr -s '\r\n\t' '   ')
      [ -n "$(printf '%s' "$FALLBACK" | tr -d ' ')" ] || usage "the fallback needs a reason"
      shift 2;;
    --no-fallback) NO_FALLBACK=1; shift;;
    *) usage;;
  esac
done
if [ "$AGENT" = --cleanup ]; then
  [ -z "$KIND$FALLBACK$NO_FALLBACK" ] || usage
else
  [ -n "$KIND" ] || usage "name the kind of work: --autonomous <task> or --interactive <task>"
  [ -z "$FALLBACK" ] || [ -z "$NO_FALLBACK" ] || usage
fi
# Reports and the shared virtual environment belong to the main checkout even from a linked worktree.
COMMON=$(git -C "$(dirname "$0")" rev-parse --path-format=absolute --git-common-dir) || exit 1
REPO=$(cd "$(dirname "$COMMON")" && (pwd -W 2>/dev/null || pwd)) || exit 1
ROOT="${HOME:?HOME must point to your user profile}/CharacterExport-files/Reviews"
WT="$ROOT/pr-$PR"

REVIEW_HEAD=
cleanup() {
  # Windows cannot remove the shell's working directory. Git refuses dirty or locked worktrees.
  cd "$REPO" || return 1
  # Git considers a detached checkout clean even after a reviewer makes a local commit.
  if [ -n "$REVIEW_HEAD" ] && [ "$(git -C "$WT" rev-parse HEAD)" != "$REVIEW_HEAD" ]; then
    echo "Kept $WT because its commit changed. Save the commit before cleanup." >&2
    return 1
  fi
  if ! git worktree remove "$WT"; then
    echo "Kept $WT. Check for edits, then run sh tools/review.sh --cleanup $PR." >&2
    return 1
  fi
}

if [ "$AGENT" = "--cleanup" ]; then
  [ -e "$WT" ] || exit 0
  cleanup
  exit $?
fi
# The budget check runs before anything is created, so a refused review leaves nothing behind. It reads the PC's
# private meter and ledger, which belong to the main checkout.
PY="$REPO/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="$REPO/.venv/bin/python"
[ -x "$PY" ] || PY=$(command -v python3 || command -v python) || { echo "Python not found for the budget check"; exit 1; }
CHECK_FALLBACK=--fallback-ok
[ -z "$FALLBACK$NO_FALLBACK" ] || CHECK_FALLBACK=
DECISION=$("$PY" "$REPO/tools/coordinator.py" review-check "$AGENT" "$PR" "--$KIND" "$TASK" $CHECK_FALLBACK) || {
  echo "The review was not started: the budget check refused it (reason above)."; exit 3; }
DECISION=$(printf '%s\n' "$DECISION" | tr -d '\r')
CHOSEN=$(printf '%s\n' "$DECISION" | sed -n 1p)
case "$CHOSEN" in codex|claude) ;; *) echo "Unexpected answer from the budget check: $DECISION"; exit 1;; esac
if [ "$CHOSEN" != "$AGENT" ]; then
  FALLBACK="the preferred reviewer may not start ($(printf '%s\n' "$DECISION" | sed -n 2p))"
  echo "The budget check chose the fallback reviewer $CHOSEN: $FALLBACK"
  AGENT=$CHOSEN
fi
OUT="$REPO/inputs/review"
mkdir -p "$ROOT" "$OUT" || exit 1
REPORT="$OUT/pr-$PR.md"; LOG="$OUT/pr-$PR.log"
# Only the run that created this directory may remove it on exit.
if [ -e "$WT" ]; then
  echo "$WT already exists. Check the earlier review before running sh tools/review.sh --cleanup $PR." >&2
  exit 1
fi
git -C "$REPO" worktree add -q --detach "$WT" HEAD || exit 1
trap 'cleanup' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
# FETCH_HEAD belongs to this worktree. Concurrent reviews need no temporary branches.
git -C "$WT" fetch -q origin "refs/pull/$PR/head" master || exit 1
git -C "$WT" checkout -q --detach FETCH_HEAD || exit 1
REVIEW_HEAD=$(git -C "$WT" rev-parse HEAD) || exit 1
HEAD=$(git -C "$WT" rev-parse --short HEAD); BASE=$(git -C "$WT" merge-base HEAD origin/master | cut -c1-7)
# Earlier reviews of this pull request, so the reviewer can say which failures a later fix caused (REVIEW.md).
EARLIER="${REPORT%.md}-earlier.md"
if gh api --paginate "repos/Phiir42/ForeverProtLogger/issues/$PR/comments?per_page=100" \
  --jq '.[] | select(.body | startswith("Independent review of")) | .body + "\n\n---\n"' > "$EARLIER"; then
  if [ -s "$EARLIER" ]; then
    SEEN="The earlier reviews of this pull request are in $EARLIER."
  else
    SEEN="This pull request has no earlier review."
  fi
else
  : > "$EARLIER"
  SEEN="The earlier reviews of this pull request could not be read from GitHub; treat every failure as new."
fi
PROMPT="Review pull request #$PR of Phiir42/ForeverProtLogger: the changes from $BASE (master) to $HEAD, checked out
in the current folder (git diff $BASE...HEAD). $SEEN Read REVIEW.md and AGENTS.md first. Report failures as REVIEW.md
defines them, each with file:line, the triggering input and the effect, then suggestions, then the checks you ran with
their results and what you could not check. Run Python with $REPO/.venv/Scripts/python.exe. Do not edit tracked files,
commit or push. This run is unattended and has no time limit: a partial report is a failed run. Begin your final
message with DONE, or BLOCKED: <reason> only if a file you must read or a command you must run is unavailable."
cd "$WT" || exit 1
rm -f "$REPORT" "$REPORT.post"   # a report left from an earlier run must never be posted for this one
if [ "$AGENT" = codex ]; then
  MODEL=gpt-6.3-astra; EFFORT=medium
  echo "$PROMPT" | codex exec -m $MODEL -c model_reasoning_effort="$EFFORT" -s workspace-write -C "$WT" \
    -o "$REPORT" - > "$LOG" 2>&1 || { echo "codex exec failed; see $LOG"; exit 1; }
  SID=$(grep -m1 "session id:" "$LOG" | awk '{print $3}'); ROUND=1
  while [ $ROUND -lt "$MAX_ROUNDS" ] && [ -n "$SID" ]; do
    case "$(head -c 10 "$REPORT" 2>/dev/null)" in DONE*|BLOCKED*) break;; esac
    ROUND=$((ROUND + 1)); echo "round $ROUND (session $SID)" >> "$LOG"
    # resume falls back to the configured model unless the model and effort are passed again.
    codex exec resume "$SID" -m $MODEL -c model_reasoning_effort="$EFFORT" -c sandbox_mode="workspace-write" \
      -o "$REPORT" "You stopped before the review was done. Continue and finish the whole review now. Begin your final message with DONE, or BLOCKED: <reason>." >> "$LOG" 2>&1 \
      || { echo "codex exec resume failed; see $LOG"; exit 1; }
  done
  WHO="Codex CLI ($MODEL, $EFFORT effort, $ROUND round(s))"
else
  MODEL=claude-opus-5-5; EFFORT=medium
  claude --print "$PROMPT" --model $MODEL --effort $EFFORT --permission-mode bypassPermissions \
    --no-session-persistence --output-format text > "$REPORT" 2> "$LOG" || {
    echo "claude failed; its output is in $REPORT and $LOG"; mv "$REPORT" "$REPORT.failed"; exit 1; }
  WHO="Claude Code CLI ($MODEL, $EFFORT effort)"
fi
[ -s "$REPORT" ] || { echo "the reviewer wrote no report; see $LOG"; exit 1; }
# The prompt asks the reviewer to begin its final message with DONE or BLOCKED; anything else is an unfinished review.
case "$(head -c 10 "$REPORT")" in DONE*|BLOCKED*) ;; *) echo "the review did not finish; see $REPORT and $LOG"; exit 1;; esac
if [ -n "$FALLBACK" ]; then
  FIRST="Independent review of $HEAD by $WHO, a fallback reviewer from the author's provider (reason: $FALLBACK), launched by tools/review.sh."
else
  FIRST="Independent review of $HEAD by $WHO, launched by tools/review.sh."
fi
{ echo "$FIRST"; echo; cat "$REPORT"; } > "$REPORT.post"
if ! { command -v gh >/dev/null 2>&1 && gh pr comment "$PR" --repo Phiir42/ForeverProtLogger --body-file "$REPORT.post"; }
then
  echo "gh did not post the review; post $REPORT.post on pull request $PR"; exit 1
fi
echo "posted the review on pull request $PR; report: $REPORT"
