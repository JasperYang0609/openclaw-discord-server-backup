# Customer Install

## Steps

0. The OpenClaw Git install only adds the skill. Do not reinstall over an existing
   deployment. Preserve the prior skill, config, state, queue, backups and job receipts
   before reviewing an upgrade. If searchable knowledge is required, get separate
   approval and baseline `openclaw-lancedb-knowledge` first.
1. Use `openclaw skills info openclaw-discord-server-backup` to confirm the target
   workspace. From the installed skill directory run `python3 scripts/post_run_check.py`.
   Stop on failure; the runtime manifest and its components must be owner-only (0600).
   Obtain the owner's approval for Discord access, workspace files, backup location,
   schedules and report destination. Never ask for a token in chat.
2. With an authorized Gateway, run the installer from that same directory using Python 3.
   Supply the actual workspace, server display name, guild ID, report target, agent and
   timezone as arguments. Example only (default workspace, placeholder IDs):
   `python3 scripts/install.py --workspace ~/.openclaw/workspace --server-name "範例社群" --guild-id "GUILD_ID" --report-to "channel:REPORT_ID" --agent main --timezone Asia/Taipei`.
   A fresh default install creates the real directory
   `~/Desktop/範例社群資料備份/Discord資料`. For an explicitly approved custom location,
   use `--backup-root /absolute/path`; this prevents creation of a second Desktop root.
3. Let the installer render, stage, canary-test, activate, and exactly verify all 11
   owned declarations (six enabled, five merged daily manual entries disabled). A successful normal run reports `READY`; an identical rerun changes
   nothing. Do not edit generated prompts or create cron jobs manually.
4. Run the installed `scripts/post_run_check.py` and retain the transaction receipt.
5. Confirm the first 07:05 report. Weekly/monthly items remain `尚未到首次驗證`
   until their actual jobs create verified evidence.

The installer creates the root, `Discord資料/` scaffolding, private receipts, and
the owned cron topology. The core-backup cron runs `core_workspace_backup.py` and then creates/verifies
`核心文件/latest/` plus one immutable `核心文件/snapshots/YYYY-MM-DD/` per day.
Do not replace that engine with prompt-written copy commands.

## Required config

- `guildId`
- `backupRoot`
- `statePath`
- `queuePath`
- `reportChannel`
- `timezone`
- read/write limits
- backlog timezone and the night-only schedule `10 0,1,2,3,4,23 * * *`
- `agentId` and private `receiptDir`
- explicit workspace snapshot includes that already exist; missing includes block installation

## Offline and legacy upgrade rules

- `--offline-scaffold` is explicitly incomplete and returns
  `PARTIAL_MANUAL_ACTION`; do not label it ready or enable jobs later without rerunning
  the normal installer.
- Existing configured backup roots are preserved exactly, including legacy
  `頻道紀錄` layouts. Raw customer files are hashed before/after and never migrated
  implicitly.
- Unknown or look-alike cron jobs block the transaction and remain untouched.
- An allowlisted legacy job may be disabled only through an explicit adoption map
  containing its exact job ID and current fingerprint. The manager additionally
  verifies role marker, schedule, timezone, payload kind, and legacy declaration key.
- The transaction receipt contains the complete rollback plan. Any failure after
  cron commit invokes receipt-backed rollback before restoring files.

`backupRoot` in the Discord config is the absolute `.../Discord資料` directory.
The core-backup job separately receives its parent customer root.

## After install

Run healthcheck and confirm:

- state JSON loads
- queue JSON loads
- backup root exists
- the Desktop root is a real directory named `<Discord伺服器名稱>資料備份`
- Discord config `backupRoot` and state `rootPath` are identical absolute
  `<customer root>/Discord資料` paths
- core backup writes under the same customer root at `核心文件/latest/` and
  `核心文件/snapshots/`, with manifest verification and restore canary passing
- active queue count is expected
- no recurring backlog cron runs after 04:10 or during daytime; unfinished debt is
  preserved for the next night's bounded runs
- audit can probe entries
- daily-sync preflight passes with today's deterministic inventory and an available shared lock
- guild inventory reports zero missing state entries (or documents permission warnings)
- raw reconciliation reports zero missing current Discord messages
- LanceDB source map matches the required search depth: summary-only or summary + raw
- LanceDB database, metadata rules, source map, index state, and embedding cache have a verified recovery snapshot
- exactly 11 owned declaration keys exist, with no duplicates, and every job matches name, schedule, timezone, kind, delivery, timeout, alert, and session contract
- the three deterministic daily-sync command jobs share one owner-only file lock
- only the 07:05 health job announces routine output
- a deliberately stale or malformed receipt makes the report non-green

## Missed-cron recovery topology

The 05:10 silent entry and 07:05 announce finalizer share one bounded daily chain.
Finalizer-first admission executes missing predecessors instead of waiting for
a queued cron. Five discovery/daily/audit declarations are retained disabled;
night backlog, weekly jobs and monthly workspace snapshot keep their windows.
Never re-enable the five merged schedules. Gemini remains a separate owner: when
configured, deploy its fixed closeout wrappers and disable only its exact two old
cron IDs separately. Merge dailyChain.gemini enabled/root/snapshotRoot settings;
do not overwrite existing config, provider, source-map or credential settings.
See `scripts/run_daily_chain.py` for the chain and `references/recovery.md` for recovery guidance.
