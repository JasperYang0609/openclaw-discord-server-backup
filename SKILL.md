---
name: openclaw-discord-server-backup
description: OpenClaw-specific Discord server, channel, and thread backup skill with V3 cursor state, backlog queue, deterministic workers, audit probes, optional LanceDB knowledge indexing, recovery workflows, and customer-installable configuration. Use when setting up, running, auditing, migrating, packaging, or troubleshooting OpenClaw Discord backups that must not miss messages, especially high-volume channels, threads over daily limits, queue catch-up, or GitHub/customer deployment.
---

# OpenClaw Discord Server Backup

## Layering

This repo ships the merged customer version of a two-layer design:

- Engine layer (single source of truth): the deterministic scripts under `scripts/`
  (`run_backlog_worker_v3.py`, `migrate_state_v3.py`, `select_backlog_candidates.py`,
  `audit_caught_up_v3.py`, `bootstrap_state.py`, `core_workspace_backup.py`) plus the prompt templates under
  `prompts/`. All state/queue transitions are defined here and only here.
- Install layer: `scripts/install.py`, `scripts/manage_cron_topology.py`, the owned
  manifest, `examples/`, and any
  rendered cron prompts. Install materials must be derived from the engine prompts and
  scripts. Never hand-copy or fork engine logic into install materials; when the engine
  changes, regenerate the install side from it.

## Non-negotiable guarantee

Do not infer completion from dates. `lastBackup` is only a check/report date.

A channel/thread is caught up only when `read after=<lastWrittenMessageId>` returns 0 messages.

## Standard workflow

0. At 05:10, one silent bounded daily chain runs Core Backup → Discovery → daily sync 1/2/3 → caught-up audit → optional Gemini complete index wrapper → verified Gemini snapshot. Every step must close out before its dependent starts.
1. The existing 07:05 health finalizer shares the same OS lock and daily durable closeout. If admitted first after missed cron recovery, it executes missing predecessors itself; it never waits for a queued/unadmitted upstream. It may wait only for an actually held OS lock, within its deadline.
2. Preserve the five old discovery/daily/audit declarations as disabled manual jobs. Do not enable them alongside the two daily chain entries. The backup installer still owns exactly 11 declarations and never adopts Gemini's two declarations.
3. Bounded daily sync still writes verified raw before advancing cursors and queues unfinished work. Execution completion is separate from queue health: lock/inventory skips and failed/unknown work are not completion.
4. Night backlog remains only at schedule 10 0,1,2,3,4,23 * * * (23:10 and 00:10–04:10) in the customer timezone, with existing bounded limits and independent lock. Never add daytime runs.
5. The finalizer refreshes topology evidence and emits at most one plain-language report per exact daily closeout. Reserve output identity durably before emission; unknown delivery is not automatically resent. Failure must remain nonzero and cannot render as all-green.
6. Sunday inventory/raw and the monthly workspace snapshot remain separate with unchanged schedules and locks. Optional Gemini wrappers remain Gemini-owned; deployment disables their exact two former cron entries separately, never through backup ownership.
7. A failed/unknown daily step requires evidence review before operator recovery. Preserve receipts and archives; do not erase state or retry unknown external outcomes blindly.

## Scripts

Use scripts for fragile operations. Do not manually invent state transitions.

- `scripts/core_workspace_backup.py`: deterministic core backup, exact manifest verification, and temporary restore canary.
- `scripts/install.py`: transactionally install/upgrade the skill and its complete owned cron topology; for fresh macOS installs, require the
  Discord server display name and create the real Desktop root
  `<伺服器名稱>資料備份/Discord資料`, with matching absolute config/state paths.
- `scripts/bootstrap_state.py`: create/update entries from discovery inventory.
- `scripts/migrate_state_v3.py`: upgrade existing state and build queue from partial entries.
- `scripts/select_backlog_candidates.py`: choose queue-first backlog candidates.
- `scripts/run_backlog_worker_v3.py`: deterministic Discord API backlog worker. Keep its sibling `backup_report_summary.py` installed with it.
- `scripts/backup_report_summary.py`: preview dated report summary backfill for one channel/thread. Read `references/report-summary.md` first. Never edit Raw, move a cursor, enable Raw indexing, or claim a fresh backup verification from a summary. Confirm the preview and preserve a rollback copy before `--apply`.
- `scripts/audit_caught_up_v3.py`: full live probe and optional requeue.
- `scripts/audit_discord_inventory_v3.py`: compare visible text channels plus active/archived threads against state by stable ID.
- `scripts/check_daily_sync_gate.py`: fail closed when the shared backup lock is busy or today's deterministic inventory report is missing/incomplete.
- `scripts/reconcile_raw_archive_v3.py`: compare every state entry with raw Markdown and optionally re-fetch full Discord history, appending only message IDs not already verifiably archived.
- `scripts/weekly_raw_reconcile_v4.py`: recovery-first weekly repair with targeted append-only writes, full-inventory closeout, local-only classification, and report-channel self-drift protection.
- `scripts/audit_cron_tooling.py`: reject legacy `payload.toolsAllow` with payload-kind-safe remediation. Only `agentTurn` jobs may use `--clear-tools`; command jobs fail closed and require a reviewed transactional rebuild before the isolated canary.
- `scripts/snapshot_deployment_assets.py`: checksum customer adapters, wrappers, classification config, and mapping ledgers, then verify them with an isolated restore canary.
- `scripts/package_skill.py`: build `.skill` artifact.
- `scripts/run_lancedb_incremental.py`: run optional LanceDB incremental indexing after backup.
- `scripts/backup_workspace_assets.py`: checksummed, explicit-scope snapshots for recovery-critical workspace folders and local knowledge indexes.
- `scripts/manage_cron_topology.py`: validate, plan, apply, verify, and receipt-roll back the complete owned cron topology.
- `scripts/run_managed_component.py`: execute deterministic command roles and write private health receipts.
- `scripts/backup_health_report.py`: validate trusted current-period receipts and render one human-readable daily report.

## References

- Use `prompts/core-backup.md` for the customer-safe core workspace backup cron prompt.
- Read `references/architecture.md` for system design.
- Read `references/state-schema.md` before editing state/queue format.
- Read `references/customer-install.md` for installation and cron setup.
- Read `references/recovery.md` for restore/migration.
- Read `references/troubleshooting.md` for known failure modes.
- Read `references/llm-handoff.md` when another model needs to operate this skill.
- Read `references/lancedb-integration.md` when enabling knowledge indexing.

## Exclusion and customer-path rules

- `backupExcluded=true`, `invalidChannel=true`, or `syncStatus=excluded` is terminal. Selector, worker, audit, and raw reconcile skip the entry; active queue items become `invalid` with attempts reset to zero.
- Stable Discord channel/thread ID is the mapping key. Preserve existing customer `relativePath` values. New registration requires a mapping ledger, safe-path validation, and collision resolution before apply.
- Customer adapters and their mapping/classification evidence are recovery assets. Snapshot and restore-canary them before any compatibility migration.

## LLM compatibility rule

This skill must be understandable by Claude Opus, Sonnet, GPT, Gemini, and future OpenClaw-supported models.

Use plain explicit instructions, fixed status/reason enums, exact commands, and deterministic scripts. The LLM should run commands and summarize results, not reason out backup state transitions from scratch.

## Recommended install order

For customers who need searchable project memory, install `openclaw-lancedb-knowledge` first, then install this backup skill. This backup skill can call the existing LanceDB incremental index after backup jobs finish.

Keep core backup, discovery, daily sync, audit, health reporting, and local indexing outside the backlog
window. The default 23:10–04:10 window ends before the 05:10 daily pipeline and is
the production topology unless the customer explicitly approves another low-traffic
window. Manual incident runs remain bounded and do not change the recurring cron.

## Customer backup root rule

- Fresh default install: `~/Desktop/<Discord伺服器名稱>資料備份`.
- Discord archive/config root: `<backup root>/Discord資料`.
- Core workspace root passed to `core_workspace_backup.py`: `<backup root>`; the
  existing engine creates `核心文件/latest` and `核心文件/snapshots` beneath it.
- The Desktop directory is real, not a symlink or Finder alias.
- A supplied `--backup-root` wins and prevents a second Desktop root.
- Never move an existing configured root automatically. Report that migration is
  required and leave customer data unchanged.

## Installer ownership and reporting rules

- Normal installs must run `install.py` with valid guild, report target, agent, and timezone. Do not hand-create cron jobs.
- Exact identical reruns are no-ops. A changed install is staged disabled, canary-tested, enabled as a complete set, and exactly verified.
- Unknown or look-alike jobs are never deleted. Legacy adoption is opt-in and requires exact job ID, fingerprint, role, schedule, timezone, and kind.
- Every real failure alerts after one error; safe lock skips are recorded as delayed work, not job failures.
- Technical jobs use `delivery=none`. Only the 07:05 health report announces.
- A missing, stale, wrong-owner, wrong-producer, malformed, oversized, or wrong-date receipt can never produce a green report.

Daily chain implementation: scripts/run_daily_chain.py; execution receipts are separate from health.
