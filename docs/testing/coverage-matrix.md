---
id: docs-testing-coverage-matrix
kind: reference
status: current
owner: test maintainers
scope: authority for the capability-to-test-layer responsibility mapping and current migration rules; the manual guardrail to update when moving or deleting tests
last-verified: 2026-10-04
verified-against: worktree docs/agent-doc-disclosure @ c55cd37de (Upstream Flat Zone rules, Agent/Channels root notes, and frontend-standard/PR-gate bullets checked against origin/develop @ 0af890af6 on 2026-12-26)
---

# Test Coverage Matrix

> audience: testers, developers, release maintainers<br>
> status: current<br>
> owner: test maintainers<br>
> last-verified: 2026-10-04<br>
> canonical-path: `docs/testing/coverage-matrix.md`

This matrix is the manual guardrail for the test-suite reorganization. Update it when moving or deleting tests, and do not delete a file until the same or stronger behavior assertion is listed in the target bucket. Note: only the **Upstream Flat Zone** rules, `Agent`/`Channels` root-location notes, and `frontend-standard`/PR-gate bullets were re-checked against `0af890af6` on 2026-12-26; the remaining capability-table rows remain anchored to `2026-10-04` (see [project-state.md §7](../project-state.md)).

## Coverage Quality Policy

- Coverage reports are diagnostic only; no global statements percentage blocks a merge.
- Core business domains are reviewed through explicit denial, rollback,
  recovery, idempotency, and isolated-real-E2E contracts.
- Coverage scope, skip markers, assertions, and exclusions must not be changed solely to satisfy a percentage.

| Capability | Unit | Integration | Contract | E2E | Notes |
| --- | --- | --- | --- | --- | --- |
| Agent | `backend/tests/unit/gateway/*agent*` | `backend/tests/integration/api/*agents*`, `test_agents_same_name.py` | `backend/tests/contracts/test_visibility_applications*.py`, `backend/tests/contracts/test_user_isolation.py`, `backend/tests/contracts/test_setup_agent_e2e_user_isolation.py`, `backend/tests/contracts/test_update_agent_e2e_user_isolation.py` | `frontend/tests/e2e/workflows/*agent*`, `frontend/tests/e2e/workflows/cross-feature-contracts.spec.ts` | iDeer-owned router, visibility, setup/update, same-name owner isolation, and frontend API-shape consumption live in subdirectories; upstream-origin root `*agent*` tests (19 files at `0af890af6`, e.g. `test_agent_knowledge_scope.py`, `test_agent_tool_groups_router.py`, `test_agents_router_write_drain.py`) remain in place in the **Upstream Flat Zone**. |
| Auth/RBAC/Admin | `backend/tests/unit/gateway/*auth*`, admin helpers | `backend/tests/integration/api/*auth*`, `*admin*`, `test_audit_logs.py`, `test_user_deletion.py` | `backend/tests/contracts/test_rbac_matrix.py`, `test_rbac_permission_matrix_extended.py`, `test_permission_model_edge_cases.py`, `test_rbac_security.py` | `frontend/tests/e2e/auth/`, admin workflow specs, `frontend/tests/e2e/real/role-access-boundaries.spec.ts` | The real lane is the primary browser-to-persistence responsibility for seeded super-admin, user, viewer, and department-admin boundaries; it verifies UI results against the isolated SQLite state. |
| Runs/Threads/SSE | `backend/tests/unit/runtime/*run*`, `*thread*`, `*sse*` | `backend/tests/integration/api/test_runs_lifecycle.py`, `*runs*`, `*threads*` | `backend/tests/contracts/test_user_isolation.py`, `backend/tests/contracts/test_memory_thread_meta_isolation.py` | Chat/thread workflow specs | Lifecycle assertions cover run creation, SSE events, checkpoints, persisted run/thread state, cancel, and rollback recovery. |
| Memory | `backend/tests/unit/memory/` | `backend/tests/integration/api/*memory*` | `backend/tests/contracts/test_memory_*isolation.py`, `backend/tests/contracts/test_user_isolation.py` | `frontend/tests/e2e/workflows/memory-management.spec.ts`, `frontend/tests/e2e/workflows/cross-feature-contracts.spec.ts`, `frontend/tests/e2e/real/memory-persistence.spec.ts` | The real lane is the primary UI persistence check: create, reload, and delete are verified against the isolated user's memory files. Memory persistence is not asserted as SQLite state. |
| Visibility applications | Resource metadata and visibility helpers | Visibility/admin API router tests | `backend/tests/contracts/test_visibility_applications.py` and `test_visibility_applications_e2e.py` both run on real SQLite-backed sessions (PR #185); the former owns router-level submit/withdraw/review/listing validation, RBAC, and optimistic-lock contracts, the latter owns canonical cross-route approval/rejection, concurrency races, and multi-step workflows | `frontend/tests/e2e/real/visibility-application-flow.spec.ts` | The real lane is the primary end-to-end responsibility: a seeded owner submits two applications, then a super-admin approves one and rejects one; UI status, `visibility_applications.status`, and approved-resource metadata state must agree. |
| Sandbox/Tools/MCP | `backend/tests/unit/sandbox/`, `backend/tests/unit/tools/` | `backend/tests/integration/sandbox/`, MCP/API router tests | `backend/tests/contracts/test_paths_user_isolation.py` | Sandbox/tools workflow specs | Blocking IO remains in `backend/tests/blocking_io/`. |
| Skills | `backend/tests/unit/skills/`, `backend/tests/unit/skills/test_public_skill_catalog.py` | `backend/tests/integration/api/*skills*` | `backend/tests/unit/skills/test_public_skill_catalog.py` | Skill workflow specs, `frontend/tests/e2e/workflows/cross-feature-contracts.spec.ts` | Public catalog checks validate required fields, offline readability, and dangerous-instruction patterns. |
| Workflows | `backend/tests/unit/workflows/` | `backend/tests/integration/api/*workflow*` | `backend/tests/contracts/test_user_isolation.py`, path/user isolation contracts | Workflow workflow specs, `frontend/tests/e2e/workflows/cross-feature-contracts.spec.ts` | Frontend specs now live in `e2e/workflows/`; API-shape contract uses shared mock fixture. |
| Uploads/Artifacts | `backend/tests/unit/gateway/*upload*`, artifact helpers | `backend/tests/integration/api/*uploads*`, `*artifacts*` | `backend/tests/contracts/test_paths_user_isolation.py`, `backend/tests/contracts/test_user_isolation.py` | Artifact and file-upload workflow specs | Upload path isolation and artifact preview/download are covered by concrete contract, integration, and E2E files. |
| Channels | `test_channel_base.py` owns generic Channel behavior; `test_channel_file_attachments.py` owns attachment-specific upload and failure behavior | `backend/tests/integration/api/*channels*` | Not planned | None | Upstream-origin root `*channel*` tests (38 files at `0af890af6`, including `backend/tests/test_channel_file_attachments.py`) remain in place in the **Upstream Flat Zone**; generic base behavior is not duplicated in attachment tests. Small channel modules are covered indirectly: `app/channels/buzz_run_policy.py` via `test_buzz_channel.py::test_registered_in_framework_registries` (asserts the registered `CHANNEL_RUN_POLICY["buzz"]`); `app/channels/connection_identity.py` via each channel's `_attach_connection_identity` tests (`test_discord_channel_connections.py`, `test_telegram_channel_connections.py`, `test_additional_channel_connections.py`, `test_buzz_channel.py` — repo-miss and repo-None paths run on every standard channel test without a repo); `app/channels/sandbox_files.py` additionally has direct unit tests in `backend/tests/unit/channels/test_sandbox_files.py` (lease lifecycle/release and local/thread-data-mount short-circuit branches). |
| Persistence/Migrations | `backend/tests/unit/persistence/`, runtime persistence tests | `backend/tests/integration/persistence/test_migration_schema.py`, migration helper tests | `backend/tests/integration/persistence/test_migration_schema.py` | None | Migration workflow runs Alembic up/down/re-upgrade and the schema test entrypoint. |
| Deployment/Scripts | `backend/tests/unit/scripts/`, `test_reconcile_user_state.py` | Intranet deploy script tests in unit/scripts use subprocess fakes | Not planned | None | Includes stale runtime-user inventory and guarded cleanup. |

## Current Migration Rules

- A Test Lane is the canonical verification level. `scripts/run-test-lane.sh`
  owns lane selection; Make and GitHub Actions invoke it as adapters.
- Standard PR verification runs parallel backend tests without coverage,
  frontend Rstest + Vitest without coverage (per `scripts/run-test-lane.sh`),
  and mock browser smoke. Real E2E remains selected only by high-risk paths.
- Core deterministic full verification includes backend serial tests, frontend
  coverage and static checks, and full mock E2E. Tests requiring a real LLM
  stay in an explicit credentialed lane.
- Blocking-I/O, visual regression, and accessibility remain nightly specialty
  verification.
- The `PR Standard Gate` job in `.github/workflows/test-lane-shadow.yml` runs
  without `continue-on-error` or `TEST_LANE_MAX_SECONDS` and exits with the
  status reported by `scripts/report_test_lane_summary.py`.
- Backend root-level test files (`backend/tests/test_*.py`) originating from upstream DeerFlow—including files carrying local iDeer adaptations (110 of 624 at `0af890af6`)—form the **Upstream Flat Zone** (per [ADR-0010](../adr/0010-test-asset-consolidation-and-upstream-flat-zone.md)) and remain in place without relocating to subdirectories; upstream merges must preserve local adaptations via conflict resolution. New iDeer-authored backend tests live under `backend/tests/{unit,integration,contracts}` and `backend/tests/blocking_io/`. `scripts/check_test_collection_duplicates.py` remains mandatory to prevent re-introducing dual copies across the root zone and structured subdirectories.
- Default backend tests include the **Upstream Flat Zone** and structured `unit/`, `integration/`, and `contracts/` directories without duplicating root/subdirectory pairs; `blocking_io/` runs in its own lane.
- Backend CI shards test execution and publishes a combined coverage report;
  it does not enforce a global percentage gate.
- Default frontend Chromium E2E collects only `e2e/smoke/**/*.spec.ts` and `e2e/workflows/**/*.spec.ts`.
- PR mock Chromium collects `e2e/smoke/**/*.spec.ts`; full mock
  `smoke/` + `workflows/` runs on `main`, nightly, and manual dispatch.
- Isolated real E2E remains the browser-to-persistence proof and is selected
  for high-risk PR paths; visual and public-page a11y run nightly.
- Frontend `qa/` E2E files were merged into primary smoke/workflow specs; retained QA assertions should use behavior-specific test names, not `*-qa.spec.ts` filenames.
- `frontend/tests/e2e/stagehand/` is experimental and excluded from the default Playwright config.
- `frontend/tests/e2e/real/` is excluded from default, auth, visual, and a11y collection. Its config requires isolated-run variables even for collection: `cd frontend && E2E_STATE_DIR=/tmp E2E_RUN_ID=collect-only IDEER_INTERNAL_GATEWAY_BASE_URL=http://127.0.0.1:8001 pnpm exec playwright test --config=playwright.real.config.ts --list`. Execute it from an isolated backend with `QA_ISOLATED=1 bash backend/scripts/run-real-e2e.sh`.
- High-risk PR paths, `main`, and manual dispatch run the real E2E workflow;
  its fixed `Real E2E Gate` reports success when the lane is not required and
  requires a passing real run when selected. Standalone auth remains local
  diagnostic coverage only.
- Generated artifacts belong under `frontend/playwright-artifacts/`, not under `frontend/tests/`.
- Backend patch-test filenames no longer use `coverage`, `boost`, `gaps`, `full`, `extra`, `cov*`, or `fix`; retained assertions were mechanically renamed into behavior-specific files.
- `feat/improve-tests` is an audited source branch, not an additional collection root. Its retained behavior is represented only through the final `unit/`, `integration/`, and `contracts/` paths recorded in the migration ledger.
