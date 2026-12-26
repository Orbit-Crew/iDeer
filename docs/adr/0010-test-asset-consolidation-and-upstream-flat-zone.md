---
id: adr-0010-test-asset-consolidation-and-upstream-flat-zone
kind: decision
status: current
owner: repository maintainers
scope: Upstream Flat Zone for upstream-origin backend root tests (preserving local adaptations), Vitest 5 frontend unification, coverage-padding purge, and mock-api.ts/Mock E2E retirement
supersedes: docs/decisions/2026-10-13-backend-test-dedup.md
last-verified: 2026-12-26
verified-against: worktree Neowyh/m0-251 @ 0af890af6
---

# Test Asset Consolidation and Upstream Flat Zone

> Supersedes the root-directory migration roadmap in [2026-10-13-backend-test-dedup.md](../decisions/2026-10-13-backend-test-dedup.md): upstream-origin root tests (including files with local iDeer adaptations) stay in place as the **Upstream Flat Zone** rather than being relocated into subdirectories.

## Decision

To eliminate the 37%–82% test maintenance tax observed during refactoring and upstream merges, iDeer consolidates and subtracts low-signal test infrastructure along four explicit lines: (1) backend root-level tests (`backend/tests/test_*.py`) originating from upstream DeerFlow—even when carrying local iDeer adaptations (110 of 624 files at v2.2.0 carry local edits)—are formally designated the **Upstream Flat Zone** and kept in place rather than relocated into subdirectories (upstream merges must preserve those local adaptations), while new iDeer-authored tests live under `unit/`, `integration/`, `contracts/`, and `blocking_io/`; (2) frontend unit tests unify onto Vitest 5 (`node` and `happy-dom` projects) using a lightweight `@rstest/core` compatibility adapter so upstream Rstest suites execute unmodified under one engine and one V8 coverage collector; (3) ~65 self-proving coverage-padding backend test files are purged and new private-method (`_method`) monkeypatching is prohibited; and (4) ~356 fake-backend/fake-SSE Mock E2E specs are retired as their coverage transfers to the **Air-Gapped Parity Stack**, ending with full deletion of `mock-api.ts`.

## Considered Options

- **Finish migrating all 624 root backend test files into `unit/`/`integration/`/`contracts/`**: Rejected because 100% of those 624 files come from upstream v2.2.0; prior relocation directly caused 148 duplicate-collection pairs (wasting ~18% of lane runtime) and 91 merge conflicts on the next upstream sync.
- **Keep dual Vitest + Rstest frontend runners or migrate all 350 Vitest files to Rstest**: Rejected because maintaining two runners doubles cold start, splits DOM behavior (`jsdom` vs `happy-dom`), and leaves 308 Rstest files excluded from V8 coverage, while Rstest (`0.10.x`) is less mature than Vitest 5 which already hosts 73% of frontend tests.

## Consequences

- Future engineers will see upstream tests living flat in `backend/tests/test_*.py` alongside structured subdirectories; duplicate-collection checks remain mandatory to prevent re-introducing dual copies, and documentation ([coverage-matrix.md](../testing/coverage-matrix.md) and [AGENTS.md](../../AGENTS.md)) must be updated to reflect the **Upstream Flat Zone**.
- Every purged coverage-padding file or retired Mock E2E spec must be logged in [test-migration-ledger.md](../testing/test-migration-ledger.md) with its replacement seam reference so no real behavioral coverage is lost silently.
- Before deleting `@rstest/core`, an upfront verification step confirms ESM/CSS dependency handling (`streamdown`, `katex`, `@xyflow/react`, `nextra`) under Vitest 5.
