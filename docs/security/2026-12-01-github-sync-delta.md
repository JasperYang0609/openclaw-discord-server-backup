# Public source synchronization delta — 2026-12-01

Baseline: `origin/main` at `86eb5236770d2cbd96c8b9589fc2ffa540ab0697`, existing recovery/health security gates and regression suite. This change integrates already-maintained reusable backup fixes; it does not install anything, change a running scheduler, access backups, or invoke embedding. Existing main documentation updates are retained. Historical provider notes are not activation authority: only explicitly approved Gemini `gemini-embedding-001` is supported for production; no Qwen activation/fallback is introduced.

Affected controls and tests:
- A01/A02: private owner-only receipts and locks; declaration/guild binding, symlink rejection, configuration/source/parameter identity and optional Gemini migration fail closed. Synthetic temporary fixtures only.
- A05: fixed argv subprocess calls, no shell command interpolation; arbitrary search/archive content remains data.
- A08: receipt/manifest hashes and ordering bind completion to this chain. Old receipts, hash drift, wrong producer/model and unknown execution cannot certify success. Package source and permissions remain verifiable.
- A09/A10: bounded deadlines, process cleanup, durable failure/unknown states, no automatic report resend. Tests cover single-slot/finalizer-first scheduling, lock contention, skipped/failed children, budget exhaustion, report failure/timeout and Gemini receipt drift.
- Supply chain: no dependency additions. Existing package builder is reused. No production credential or customer fixture is included.

Verification: run repository pytest suite, source/package post-run checks, deterministic archive generation, public-content scan and `git diff --check`; retain exact results in the synchronization report. Local tests are not a claim of installed activation or successful message delivery.

Rollback: normal Git revert of this sync commit; retain prior main as recovery point. No live/runtime rollback is necessary because this task only publishes source.
