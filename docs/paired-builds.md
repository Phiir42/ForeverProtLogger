# Paired table builds

Each PC keeps its own service, checkout and game installation. The player sends a stable save, its snapshot and
text archives, Auctionator save for prices when present, combat logs and selected calibration files to the builder.
The player also sends kept exports, references, and earlier run reports and measurements. The builder returns
changed exports, run records, plans and calibrations. It runs the installed table code
in an isolated folder and returns tables before starting the after-run reports. It uses the configured number of
simulation workers. The update tests still run on both PCs.

The player sends its last rotation as a separate input for the whole-run comparison. A first build without
a rotation skips that comparison. Only a newly generated rotation and scores can complete a table build.

For changes limited to the after-run scripts in `pipeline/build_revision.py`, the builder runs the reports
against the player's rotation. The player checks the pairing, save, table revision and installed table contents
against the last successful installation before requesting reports alone. Missing evidence requires a full build.
The builder keeps the same step cache across these report edits. Each cached step verifies its inputs before use.

The player keeps its previous advice if only the advice step fails. New scores and rotation install together.
If the player saves again during a build, the builder still sends the tables it finishes, and the player installs them.
The builder then skips that save's reports and starts on the latest save. Tables built before an explicit history
recovery or by other table code are not installed.
The builder checks for newly finished runs every five minutes while idle. A new save can wait for a running
report. A new pairing passphrase starts a separate transfer folder.

## Setup

Wait for both services to install the reviewed change. Check inputs/auto/last-update.md on each PC.
Create a private ForeverProtLogger Builds folder in personal OneDrive. Verify a small test file arrives on both PCs.
Keep this folder private. It holds compressed game data in readable form. The pairing key authenticates messages.
It does not encrypt the files.

From each installed checkout, run the following with the other computer's Windows name in place of PEER.
Use the same new random passphrase on both PCs. Keep it out of chat, shell history and OneDrive.

1. On the idle PC run `.venv\Scripts\python.exe tools\pair_build.py builder PEER`. The default uses the
   logical CPU count. Use `--workers N` to reduce it.
2. On the gaming PC run `.venv\Scripts\python.exe tools\pair_build.py player PEER`.
3. Check inputs/auto/paired-status.txt on each machine. The watcher picks up settings between jobs.
   A missing reply leaves the previous tables installed. Check the builder's inputs/paired/build folder
   for the individual step logs. Compare against the same staged inputs before relying on the first build.

## Switching PCs

Wait for the current job to finish. Transfer the latest saves, log history, kept exports, snapshot and text
archives, and after-run records before switching where you play.
This exchange never overwrites the other game's saves. Run the two commands again with roles reversed, setting
the new builder first. Only a PC named as builder accepts the matching player's request.
To stop pairing run `.venv\Scripts\python.exe tools\pair_build.py local` on each PC.
This removes the local pairing settings. The watcher resumes local builds after its current job ends.
Each new manifest removes the compressed objects its previous version no longer uses. Interrupted transfers
can leave unused objects. Only clear the folder after both services are back in local mode.

The builder works in one folder per table revision under inputs/paired/build, about 1 GB each, mostly a copy of the
player's logs. Once the installed revision has sent its tables and reports, the builder removes the folders of other
revisions at its five-minute check. While a new revision's build fails, the folders before it stay for comparison. After a
rollback the first build therefore runs every step again. A folder stays when it holds a combat log, history entry or
saved history copy that the current folder lacks, for example of a log the game has deleted. inputs/auto/watcher.log says
what was removed and what was kept and why. A PC that no longer builds keeps its last folder.
