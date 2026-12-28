# OpenClaw Discord Server Backup

## 公版快速安裝（繁中・免改原始碼）

**只適用於全新安裝。** 已有同名技能、客製內容、備份設定或排程時，先停下來，保留原版技能、設定、狀態、佇列、備份及排程回復點。請管理員在隔離副本核對差異和升級方式；不要強制覆寫、先刪舊版或另建重複排程。這是固定版本的 Git 安裝，不會隨主分支自動更新。

在目標 OpenClaw 工作區的終端機（macOS／Linux，需 Git）執行**整段**。括號內的 `umask 077` 只保護這次安裝，避免執行元件因權限過寬而無法通過自檢。遇到安全提示，請本人核對來源與內容後再決定是否同意。

```sh
(
  set -e
  umask 077
  openclaw skills install git:JasperYang0609/openclaw-discord-server-backup@install-2026.12.28
  openclaw skills info openclaw-discord-server-backup
)
```

**原廠指令只安裝技能。** `info` 請核對名稱和所在工作區；看得到技能，不代表已連上 Discord、建立排程或完成備份。

安裝後可直接請 OpenClaw：「先依這個技能的 `references/customer-install.md` 自檢，列出要讀取的 Discord 範圍、工作區文件、備份位置、排程與通報對象，等我確認再設定。」本人須有權備份該伺服器，並授權 Discord 讀取與指定頻道通報。請確認伺服器名稱與 ID、通報頻道 ID、工作區、代理和時區；不要在對話貼權杖。

確認後由 OpenClaw 或管理員用 Python 3 執行**已安裝技能內**的 `scripts/install.py`，需可用且已授權的 Gateway。只有取得 `READY` 並通過 `scripts/post_run_check.py` 才算設定完成；`PARTIAL_MANUAL_ACTION` 只建好離線檔案。保留交易回執，再核對首次備份、稽核及 07:05 健康報告。搜尋索引另需授權。

## 備份日報摘要與舊資料回填（2026.12.28）

V3 寫入有完整日期的文字日報時，會在該頻道 `summary/YYYY-MM-DD.md` 產生一個可搜尋區塊，列出實際的索引筆數、快照檔數、各項結果和 Discord 來源。不把一般還原當成隔離還原；缺少證據標「未確認」。這是日報內容的摘錄，不是新的驗證收據。

已安裝舊版的環境不會自動更新。先核對客製差異並保存回復點，升級整份技能，勿只替換 worker。已備份的資料不用重抓：在新版技能目錄按 `references/report-summary.md` 先預覽、確認日期後才套用。只需原本的摘要索引授權，不必加入 Raw。回填後由既有增量索引更新，勿為此重跑整條備份鏈。

OpenClaw-specific skill for reliable Discord server/channel/thread backup.

It uses V3 cursor state, explicit backlog queue, deterministic workers, and live audit probes so high-volume channels do not silently fall behind. It also ships a deterministic core-workspace backup engine for root-level Markdown files and `memory/`, with exact SHA-256 manifests and an isolated restore canary.

## Core guarantee

A channel/thread is incrementally caught up only when `read after=<cursor>` returns
0 messages. Daily sync also re-reads a bounded recent window and commits normalized
rich payload plus assets through a verified generation before moving the cursor.
Legacy raw repair paths preserve Discord component payloads, including component-only
Status Update UI cards, and weekly repair appends idempotent supplements for older
message IDs that were previously stored without their component body.
`lastBackup` alone is not completion or rich-content proof.

## Configure backups after approval (operator reference)

From the installed skill directory shown by `skills info`, run `python3 scripts/post_run_check.py` first. Stop on failure. After owner approval, run the transactional installer with the actual workspace, server, reporting destination, agent and timezone as arguments. The example below uses the default workspace and placeholders; no second clone or source edits are needed.

```bash
python3 scripts/install.py \
  --workspace ~/.openclaw/workspace \
  --server-name "範例社群" \
  --guild-id "DISCORD_GUILD_ID" \
  --report-to "channel:REPORT_CHANNEL_ID" \
  --agent main \
  --timezone Asia/Taipei
```

For a fresh default macOS installation, `--server-name` is required. The installer
creates one real Desktop folder named `<Discord伺服器名稱>資料備份`, for example:

```text
~/Desktop/範例社群資料備份/
├── Discord資料/
└── 核心文件/          # created/populated by the core-backup job
    ├── latest/
    └── snapshots/
```

The Discord config and state both point to the absolute `Discord資料/` path. The
existing deterministic core-backup engine receives the parent backup root and owns
`核心文件/`. Use `--backup-root /absolute/custom/path` only when the customer has
explicitly chosen a non-Desktop location; a custom root disables automatic Desktop
folder creation. Existing backup trees are never moved automatically.

The installer owns the full cron topology. It performs complete-inventory checks,
stages jobs disabled, runs isolated-command and shared-file-lock canaries, then enables
six declarations and keeps the five merged daily declarations disabled. It verifies
exact contracts and rolls back on failure. A byte-identical rerun
is a no-op. Unknown or look-alike jobs are reported and left untouched; legacy
adoption requires an explicit ID plus SHA-256 fingerprint map.

Use `--offline-scaffold` only when the gateway is intentionally unavailable. This
returns `PARTIAL_MANUAL_ACTION`, not a ready install. When searchable memory is
required, install the separate
[`openclaw-lancedb-knowledge`](https://github.com/JasperYang0609/openclaw-lancedb-knowledge-skill)
product first with Google Gemini `gemini-embedding-001`, then pass its explicit
incremental manifest path with `--gemini-manifest`; this installer never guesses
another product's files or jobs.

The default backlog topology is night-only: bounded runs at 23:10 and hourly from
00:10 through 04:10 (Asia/Taipei). It deliberately avoids daytime catch-up work and
stops before the 05:10–07:05 daily backup pipeline. Remaining queue debt carries to
the next night; operators should not raise worker limits to force one oversized run.

## Contents

- `skill/openclaw-discord-server-backup/` - installable OpenClaw skill
- `examples/` - config/state/queue examples and cron examples
- `tests/` - lightweight script tests
- `dist/` - packaged `.skill` artifacts

## Safety

Do not commit tokens, OpenClaw config files, or customer backup data. Only commit templates, scripts, prompts, references, and tests.

## Post-Run Self-Check

After changing queue, cursor, audit, or backlog behavior, run:

```bash
python3 skill/openclaw-discord-server-backup/scripts/post_run_check.py
```

The same script is safe to run from an installed or extracted `.skill` package. It auto-detects the layout: repository clones receive package parity plus the full test suite, while installed packages receive required-file, deterministic smoke, Python compile, and CLI entry-point checks without assuming `tests/` or `examples/` exist nearby.

The check validates example JSON, the owned cron manifest, daily-sync gate, selector
and worker invariants, immutable weekly evidence, core/workspace snapshot verification
and restore canaries, installed CLI entry points, packaged source parity, and the test
suite when `pytest` is available. Treat failure as a backup correctness issue.

## Operator reporting

Routine jobs write private structured receipts and stay silent. At 07:05 the health
job verifies the topology and emits one Traditional Chinese, plain-language report.
It never treats yesterday's daily evidence or Gemini incremental manifest as today's
proof, and it never claims weekly/monthly verification before the first scheduled
evidence exists.
Technical fields such as cursors, batch counts, and log paths remain in local logs.

## Maintainer use of Codex

This project is maintained as part of the OpenClaw ecosystem. We plan to use Codex to help review pull requests, reproduce backup edge cases, expand regression tests, and keep release notes accurate when OpenClaw channel, thread, or message APIs change.

API-assisted maintenance should focus on safe, auditable workflows: issue triage, test generation, compatibility checks, documentation updates, and release automation. Codex should not be used to process private Discord exports, customer secrets, or local backup data.

## Raw archive integrity

`caught_up` only proves that no message exists after the stored cursor. It does not prove the historical raw archive contains that cursor or earlier messages. Use `scripts/reconcile_raw_archive_v3.py` to audit raw Markdown against state and, when authorized, re-fetch full current Discord history while preserving existing files.

For persistent protection, schedule `scripts/weekly_raw_reconcile_v4.py --compact`. It adds recovery evidence, bounded append-only repair, full closeout, local-only classification, and a report-channel self-drift guard around the heavier historical scan.

## Guild inventory integrity

Raw reconciliation audits every entry already present in state. Use `scripts/audit_discord_inventory_v3.py` to independently enumerate visible text channels plus active and archived threads, then compare their stable IDs with state. A backup is not server-complete while `missingFromState` is non-zero. The audit reports active and archived totals separately; if archived pagination or permissions are incomplete, the archived total is `null`, the enumeration status is `incomplete`, and the audit fails closed instead of reporting a misleading zero.

For customized deployments, write `--mapping-ledger-out` before apply. Existing stable-ID mappings retain their current `relativePath`; new paths must pass collision and traversal gates.

## Recovery assets

The core backup intentionally covers root Markdown and `memory/`, not every workspace project. Use `scripts/backup_workspace_assets.py` to create a checksummed snapshot of explicitly selected recovery-critical folders such as records, scripts, skills, and a local LanceDB project. The tool refuses to overwrite an existing daily snapshot and excludes dependencies, Git internals, `.env`, and generated Python cache files by default.

Compatibility adapters, wrappers, classification config, and mapping ledgers must also be captured with `scripts/snapshot_deployment_assets.py` and pass an isolated restore canary.
