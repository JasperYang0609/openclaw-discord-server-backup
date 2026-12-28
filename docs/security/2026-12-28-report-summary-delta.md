# Report projection — delta against 37f276a

Inherit the 2026-12-01 GitHub sync baseline. Scope: V3 textual backup reports and derived Markdown, not message authentication, receipt status, scheduler configuration, provider policy or cursor management.

- A01/A05 (ASVS v5 input and file handling): use the state mapping for one non-excluded channel; reject guild conflicts, traversal, linked files and ambiguous entries in backfill. Dates and links come from parsed calendar values and numeric IDs. Only bounded field types, not arbitrary report bodies, enter the new block. Raw remains untrusted data, **not** a health assertion.
- A08/A10 (integrity and error handling): preserve the existing cross-job lock, guard block content with a SHA-256 change detector (not a signature), compare before atomic replacement, fail on conflicts. Preview first. No new dependencies, remote calls, database writes, secrets or permissions.
- Evidence: `tests/test_backup_report_summary.py` exercises partial corrections, reverse delivery, replay, unknowns, negative checks, non-report examples, lock contention, excluded entries, links, traversal and edited blocks. Isolated CLI incremental/search with synthetic data and offline vector fixtures checked changed files 1/0/1, no Raw rows and corrected count; not a semantic ranking benchmark.
- Recovery: prior source/install tag `install-2026.12.21`, restore the saved summaries as described in `references/report-summary.md`, then use the normal approved incremental cycle. No live migration is performed by publishing the package.
