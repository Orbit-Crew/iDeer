# Migration acceptance report (Wave 1-b, v2.2.0 re-integration)

Recorded 2026-12-23 while the merge is **still in progress** (`git merge
--no-commit`; HEAD `bf29c3be9` develop × MERGE_HEAD `58fc5bd5b` tag `v2.2.0`).
No commit, no push, no develop change. Per-path dispositions live in
`CONFLICT_LEDGER.md` §7; this report carries the migration-chain evidence.

## Scope

Wave 1-b absorbed the upstream v2.2.0 migration tail into the unified
two-directory Alembic chain and restored a single head:

| Item | State |
|---|---|
| Upstream revisions `0026_mcp_task_lease_tokens` … `0048_extension_execution_leases` (23 files) | absorbed verbatim (staged, status A); exposed through the unified chain `version_locations` (harness + control-plane `versions/`) |
| New forward merge revision `20261223_rejoin_upstream_v220.py` | created and staged; no DDL; joins the two post-sync heads back into one forward-only head |
| Historical revisions `0001..0025`, `20260908_unify_migration_chains`, `20261001_rejoin_upstream_line`, control-plane `2026*` | untouched (verified; see Evidence) |
| `migrations/env.py`, `migrations/_chain_meta.py` | untouched (0 diff); `_chain_meta` needs no adaptation for the 23 new upstream revisions |
| `migrations/AGENTS.md` | semantic merge: upstream chain enumeration `0026..0048` + revision inventory superset, plus the merge-revision note and inventory entry |
| Persistence semantic merge | `bootstrap.py` / `engine.py` auto-merged and audited; `models/__init__.py` union staged; `scheduled_tasks/sql.py` upstream verbatim (PATCH-044 retired); `feedback/sql.py` + `run/sql.py` resolved this session (#5535 topology: upstream independently absorbed the equivalent thread-cleanup API; `delete_by_thread` adopts the upstream fence block) |
| `users.disabled` idempotency | upstream `0039_user_disabled` (`_has_column()` guard) coexists with local `f3a2b1c4d5e6`; contract test passes; **PostgreSQL matrix unexecuted** (no `DEERFLOW_TEST_POSTGRES_URL`) |

### Parent-spec deviation (prominent)

The handoff / `WAVE_PLAN.md` Wave 1 item 2 specified the new merge revision's
parents as `("20261001_rejoin_upstream_line", "0048_extension_execution_leases")`.
The **actual local head** was `20261027_connectors`: the control-plane chain
continued past the re-join through `20261018_desktop_login` →
`20261021_receipt_outbox` → `20261024_task_history` → the four `20261027_*`
revisions → `20261027_connectors`. The literal specified parents would **not**
have restored a single head (the local tail would have remained a second
head). The revision therefore parents the measured heads
`("20261027_connectors", "0048_extension_execution_leases")`; the rationale is
recorded in the revision docstring and in `CONFLICT_LEDGER.md` §7.1.

## Evidence collected

All commands run 2026-12-23 from the integration worktree
`/home/neowyh/orca/workspaces/iDeer/integration-upstream-v2.2.0`.

| Check | Result | Evidence |
|---|---|---|
| Single-head assertion | passed | fresh temp cwd: `PYTHONPATH=$W/backend/packages/harness <main-venv>/bin/alembic -c $W/backend/packages/harness/deerflow/persistence/migrations/alembic.ini heads` → `20261223_rejoin_upstream_v220 (head)` (alembic 1.18.4, Python 3.12; re-verified after the session-end conflict resolutions) |
| Historical revisions untouched | passed | `git status --porcelain -- <harness versions> <control-plane versions>` shows only `A` entries (the 23 upstream files + the new merge revision); no `M`/`UU`/`D`; `git diff HEAD --name-only` over `0001..0025`/`20260908*`/`20261001*`/control-plane `2026*` is empty |
| `env.py` / `_chain_meta.py` untouched | passed | `git status --porcelain` over both paths is empty (0 diff vs HEAD) |
| Upstream tail absorbed | passed | 23 files `0026..0048` staged with status A, content byte-identical to `58fc5bd5b` (`git checkout v2.2.0 --` / merge index) |
| Merge revision shape | passed | `down_revision = ("20261027_connectors", "0048_extension_execution_leases")`; empty `upgrade()`/`downgrade()`; docstring records the parent-spec deviation and the disjoint-schema-family argument |
| `users.disabled` idempotency (SQLite) | passed | `backend/tests/unit/persistence/test_migration_versions.py::test_users_ext_disabled_*` passed in run-5 battery; `0039` `_has_column()` guard coexists with local control-plane ancestor |
| PostgreSQL migration matrix | **unexecuted** | no `DEERFLOW_TEST_POSTGRES_URL` in this environment; all PG-dependent migration cases skip. Carried as a pending item for an environment with PG |
| User-isolation script + contract tests (coordinator-added scope) | passed | semantic merge of `backend/scripts/migrate_user_isolation.py` (upstream `c15ecb688`/`1b2898c36`/`cde960263` base; local `807ce376d` numbered memory-backup loop retained; local transitional `8ddd754c2` probing and `e1e810143` simplified `migrate_skills` superseded — see ledger §7.3) + `backend/tests/contracts/test_migration_user_isolation.py` (imports union; superseded paths-signature owner-map tests dropped in favor of upstream `TestThreadOwnersFromDatabase`): copy-run **34 passed, 1 skipped** (skip = live PostgreSQL case, unexecuted) |
| Migration battery (run-5, pre-session-end) | recorded | **577 passed / 28 failed / 31 skipped / 20 errors** (213s; log `dev-log/wave1b-test/pytest-run-5-full.log`). Triage: `sql_injection_safety` ×17 → Wave 3 (`base.py` auto-merge vs `sqlite.py` UU); gateway-import-blocked collections (project_trash, migration_schema, user_preferences, PAT, router_behavior) → Wave 2/3 (`local_sandbox_provider.RUN_SKILL_VIEW_RESOLVER` seam); 0027-claim-token ×1 + 0025-downgrade nondeterminism → recorded/deferred (single-target downgrade from the merged head lands on different branches depending on traversal order); repair-history ×2 → recorded/deferred (historical two-root reconstruction incompatible with the unified chain); governance harness-pyproject byte-identity ×1 → expected mid-merge, passes after the Wave 5 baseline re-pin |
| Patch-ledger gate | expected mid-merge failure (recorded) | `python3 scripts/check_upstream_patches.py --base fbd01dd59 --upstream-baseline 345f08be00c8a9495079b732a39b46aa9af1584e` → `status: fail`: `patch budget exceeded: 599 > 66; code=557 documents=42` (534 `unregistered patch` findings + PATCH-032 verification-status findings). Cause: the working tree now carries v2.2.0 content while the ledger still pins baseline `345f08be` (v2.1.0). This is the **expected mid-merge state**; the gate returns to normal only when Wave 5 re-pins `upstream_baseline` to `58fc5bd5`. PATCH-044 retirement keeps `file_budget` at 66 (62+4); the current recomputation of 65 (61+4) applies only after the re-pin. Full log: `dev-log/wave1b-test/check_upstream_patches-wave1b.log` |
| Document gate | expected mid-merge failure (recorded) | `python3 scripts/check_documents.py` → `candidate=worktree findings=142`: `inventory-coverage` 78 (tracked upstream `.md` not yet registered — Wave 5 baseline capture), `protected-fingerprint-mismatch` 25 (frozen pre-merge content vs mid-merge tree; includes this wave's resolved `persistence/migrations/AGENTS.md` — any resolution breaks the frozen fingerprint; re-anchor is Wave 5 freeze), `broken-anchor` 24, `guidance-bytes-mismatch` 8, `baseline-delta-mismatch` 5, `broken-link` 2. **No finding targets the Wave 1-b record documents** (`CONFLICT_LEDGER.md`, `WORKING_POINTER.md`, `MIGRATION_ACCEPTANCE_REPORT.md`, root `UPSTREAM_PATCH_LEDGER.md`, `document-policy.json`) — verified by grep over the full log; the same-batch inventory fingerprint refresh is accepted. Log: `dev-log/wave1b-test/check_documents-wave1b.log` |

### Environment caveats (test execution)

- The worktree `backend/pyproject.toml` and `uv.lock` are **UU** (mid-merge), so
  pytest cannot read its config from the worktree `backend/`. Focused runs used
  a minimal ini (`dev-log/wave1b-test/pytest-min.ini`) with `-c ... --rootdir=...`.
- The main venv (`/home/neowyh/iDeer/backend/.venv`) `.pth` entries point at a
  deleted worktree; imports are shadowed via `PYTHONPATH`
  (`backend:backend/packages/harness:backend/packages/extension-api:backend/tests`).
- Test runs that touch still-conflicted import-chain files (e.g.
  `deerflow/extensions/registry.py`, UU → Wave 2) were executed from a `/tmp`
  copy applying the run-5 decision-table policy (UU → THEIRS when the path
  exists in `v2.2.0`, else OURS); 33 copy-resolved files, all THEIRS. The
  worktree itself keeps those conflicts untouched for Waves 2/3.
- No `pytest-timeout` in the main venv; `--timeout` is never passed.

## Gate status

- Merge remains **in progress** (`--no-commit`); the checkpoint-commit decision
  is deferred to the coordinator.
- `check_upstream_patches.py`: recorded expected mid-merge failure (numbers
  above). Baseline re-pin is Wave 5 scope.
- `check_documents.py`: recorded expected mid-merge failure (142 findings, all
  mid-merge categories; none against the Wave 1-b record documents). The
  resolved `persistence/migrations/AGENTS.md` joins the protected-fingerprint
  re-anchor class deferred to the Wave 5 freeze.
- Pending carry-over: PostgreSQL matrix unexecuted; multi-branch downgrade
  nondeterminism and repair-history redesign recorded/deferred; gateway- and
  Wave-3-blocked collections recorded; `protected_files.fingerprints` for this
  directory waits for the Wave 5 freeze (v2.1.0 precedent).
