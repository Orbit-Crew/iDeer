# Repo Guide

## Guidance

`AGENTS.md` is sole rule source; `CLAUDE.md` its UTF-8 mirror. Merge copy-only rules first. After edits run `python3 scripts/sync_agent_guidance.py --write` then `--check`. Move/delete both and inspect orphan mirrors. CI checks, never repairs. Team rules belong on `develop`/product branches; pure upstream `main` gets fast-forward mirrors. After upstream merges inspect divergent pairs; daily GitNexus uses `--index-only`.

## Implementation discipline

Keep changes scoped and follow nearby conventions. Before editing, state approach, assumptions and result-changing choices with a recommendation; ask only when evidence cannot resolve a blocker. Surface adjacent defects, cheaper designs and fitting utilities. Prefer the smallest complete change, define observable checks and report results. Long-span tasks and blocked batches use `orchestrate-worktrees`, one worktree/agent per ticket.

## Skill routing

Route open designs to `grill-with-docs`, hard bugs to `diagnosing-bugs`, multi-session features to `to-spec` → `to-tickets` → `orchestrate-worktrees`, request piles to `triage`, reviews to `code-review`, fuzzy terms to `domain-modeling`, huge efforts to `wayfinder`; propose `retro` after completed builds. Full map: [skill routing](docs/agents/skill-routing.md). Validation contracts remain binding; small specified changes use focused TDD.

## What is DeerFlow

DeerFlow combines LangGraph and Next.js with thread-isolated sandbox execution,
memory, subagents and extensible tools. IM channels connect through the Gateway.

## Service topology

A single `make dev` / Docker stack runs four cooperating services:

| Service | Port | Role |
| --- | --- | --- |
| **Nginx** | `2026` | Unified reverse-proxy entry point — open this in the browser |
| **Gateway API** | `8001` | FastAPI REST API + embedded LangGraph-compatible agent runtime |
| **Frontend** | `3000` | Next.js web interface |
| **Provisioner** | `8002` | Optional — only when sandbox is configured for provisioner/K8s mode |

Nginx is the single public entry: it proxies `/api/*` to the Gateway, rewriting
`/api/langgraph/*` onto the Gateway's native routes, and serves the frontend — see
[backend/AGENTS.md](backend/AGENTS.md) for the runtime and router detail. It compresses
HTML and configured textual assets, deliberately leaving SSE, fonts, images, audio, and
video uncompressed at the proxy layer.

Keep the dedicated `/api/threads/{thread_id}/browser/stream` WebSocket regex before
the generic threads regex in Docker, local and Helm nginx configs. Upgrade headers
and the 600s read timeout are pinned by `backend/tests/test_nginx_browser_websocket.py`.
Helm uses nginx's default connect/send timeouts for the in-cluster Gateway.

Both Compose files publish nginx at `"${BIND_HOST:-127.0.0.1}:${PORT:-2026}:2026"`
(README's **loopback default**); bare `"${PORT}:2026"` binds `0.0.0.0`. Root `PORT`
controls Docker ingress only; local Next.js stays on `3000` so `.env` cannot
redirect `make dev`'s port wait. Nginx's IPv4+IPv6 `default_server` and Gateway's
`0.0.0.0:8001` bind are container-internal; only published nginx is external.
Require explicit bind addresses for new published ports;
`backend/tests/test_compose_default_bind_host.py` pins every service in both files.

Provisioner PVC mode declares `USERDATA_PVC_NAME` once as `user-data`; extra and
Lark broker credential mounts reuse it with their existing subPaths and read-only
flags. Keep credential mounts broker-only and keep distinct volumes in hostPath mode.

## Paths

iDeer uses `backend/` (FastAPI/LangGraph), `frontend/` (Next.js routes/UI/domain), `scripts/`, `docker/`, `docs/`, and runtime skills in `resources/skills/`; `skills/public/` is upstream landing zone only. Follow backend and frontend `AGENTS.md`.

Commands: `make setup|install|dev|start`, `make docker-start|docker-stop`; backend `make test|lint`; frontend `pnpm test|test:e2e|check`. Backend Python 3.12/ruff; frontend TypeScript/React/Next/ESLint/Prettier. Use snake_case, camelCase functions, PascalCase components, `use*` hooks; logic in `src/core/`, UI in `src/components/`.

### Repository map

```
deer-flow/
├── Makefile  # Root orchestration: drives the full stack (dev/start/stop, docker, setup)
├── config.example.yaml  # Template → copy to config.yaml (gitignored) at repo root
├── extensions_config.example.json  # Template → copy to extensions_config.json (gitignored): MCP servers + skills
├── backend/  # Python backend — see backend/AGENTS.md
│   ├── Makefile  # Per-module backend commands (dev, gateway, test, lint, migrate-rev)
│   ├── extensions/sources/  # Deployable snapshots of locally installed Python extensions
│   ├── packages/extension-api/  # deerflow-extension-api package (import: deerflow_extension_api.*) — public extension contract
│   ├── packages/harness/  # deerflow-harness package (import: deerflow.*) — agent framework
│   └── app/  # FastAPI Gateway + IM channels (import: app.*)
├── frontend/  # Next.js frontend (pnpm) — see frontend/AGENTS.md
├── docker/  # docker-compose files, nginx config, provisioner
├── resources/  # Runtime skills and resources — iDeer canonical shipped tree
├── skills/  # Agent skills: public/ (upstream landing zone only), custom/ (gitignored)
│  # Managed integration skill packs are global at .deer-flow/integrations/skills/{provider}/
│  # Integration credentials and enabled state remain per-user
├── contracts/  # Cross-component JSON contracts (e.g. subagent status, skill review)
├── examples/  # Extension examples: deerflow-extension-{example,bookmarks,agent-teams,workflows,...}
├── scripts/  # Root orchestration scripts invoked by the Makefile (check, configure, doctor, support_bundle, serve, nginx, docker, deploy, setup_wizard)
└── docs/  # Cross-cutting docs, plans, and design notes
```

Public skill script regressions live in `backend/tests/unit/skills/` (the root
`tests/` directory of upstream was migrated into the backend test tree).

## Extensions and plugins

Third-party extensions load from operator-controlled `config.yaml -> plugins:`.
This imports code, so the list stays outside API-writable `extensions_config.json`.
Extensions contribute middleware, lifecycle observers, Gateway services, FastAPI
routers, and experimental full-stack plugins. Use
`deerflow extensions install/upgrade/list/enable/disable/remove` or root
`make extension-*` wrappers. Restart Gateway after every mutation. Build hooks
and extension code run with Gateway privileges; use only trusted operator sources.
Transactions, accepted source forms, locking, and contribution contracts:
[extensions guide](backend/packages/harness/deerflow/extensions/AGENTS.md).
User manual: `frontend/src/content/{en,zh}/harness/extensions/`.

**Extension-first evaluation** — before implementing a feature by editing core code,
evaluate whether it can ship as a packaged extension through the contribution points
above. Stay in core for bug fixes and for changes to the agent loop, memory, context
compaction, or authentication. If existing hooks cannot express the feature, add a
generic hook to the extension contract plus an extension that uses it — do not
hard-code business logic into core. Working examples:
`examples/deerflow-extension-{example,bookmarks,agent-teams}`.
[Workflow guide](examples/deerflow-extension-workflows/AGENTS.md): public
AgentRuns; POSIX, one process/store; approval and session-authorized recovery; uncertain admissions need reconciliation;
no multi-Gateway failover or hard currency budget.

Knowledge management/space policy: `examples/deerflow-extension-knowledge-{management,platform}/`
(scoped `AGENTS.md`, `CONTRACT.md`). Use existing plugin/router/principal contracts;
retrieval stays independent. Space policy intersects administrator/resource/operation
and upstream grants, never grants chat access. SQLite holds plugin-owned space policy.
Provider stages are not completion evidence; reconcile uncertain writes, never retry.

Root runtime configs: copy `config.example.yaml` → `config.yaml` and
`extensions_config.example.json` → `extensions_config.json` (MCP/skills).
Both are gitignored and Gateway-editable; schema/resolution:
[backend/AGENTS.md](backend/AGENTS.md).

Skill quality review note:
- `skills/public/skill-reviewer/` is the built-in read-only reviewer (harness tool
  `review_skill_package`, contracts in `contracts/skill_review/`). Model-visible review
  data is tag-neutralized; raw payloads stay in tool artifacts. See
  [backend/AGENTS.md](backend/AGENTS.md) for the ownership boundaries.
- CI waivers live in `.github/skill-review-waivers.v1.json`, enforced by
  `scripts/review_changed_public_skills.py`. Only the manifest from the trusted base
  revision can suppress a run, and blocker findings can never be waived.

Scheduled-task note:
- `scheduler.tool_enabled` (default off) offers owner-bound schedule tools only
  through Gateway capability admission. Interactive turns create/manage their
  schedules; scheduled turns can request stopping only their own schedule.
  Per-occurrence goal success does not end a recurring schedule.
- The scheduled-task MVP adds a workspace page at `/workspace/scheduled-tasks` plus a
  background scheduler gated by `config.yaml -> scheduler.enabled`.
- Scheduled runs are non-interactive: `ask_clarification` is excluded. `non_interactive`,
  `disable_clarification`, and `github_token` are honored only for internally-authenticated
  callers; client-supplied copies are dropped.
- Busy occurrences persist as `queued`; `scheduler.queue_timeout_seconds` bounds the wait.
  Do not reintroduce skip-on-overlap.

## Commands: root vs. module

**Root stack commands** (from repo root):

```bash
make setup       # Interactive setup wizard (recommended for new users)
make doctor      # Check configuration and system requirements
make support-bundle  # Generate redacted troubleshooting summary, AI issue draft, and optional zip
make config      # Generate local config files from the examples
make check       # Check that required tools are installed
make install     # Install all dependencies (frontend + backend + pre-commit hooks)
make extension-install SOURCE=...  # Install and enable a trusted Python extension
make extension-upgrade SOURCE=...  # Replace an installed extension and keep its config
make extension-list                # List configured Python extensions
make extension-enable NAME=...     # Enable an installed extension (restart required)
make extension-disable NAME=...    # Disable without uninstalling (restart required)
make extension-remove NAME=...     # Remove package and config entry (restart required)
make dev         # Start all services with hot-reload (Gateway + Frontend + Nginx)
make start       # Start all services in production mode (local, optimized); SKIP_FRONTEND_BUILD=1 reuses the last frontend build
make stop        # Stop all running services
make up / down   # Build/stop the production Docker stack (browser at localhost:2026)
make docker-start / docker-stop / docker-logs   # Docker development environment
```

Production uses image Python (`uv run --no-sync`) and `exec` for SIGTERM;
Compose sets `init: true` (`backend/tests/test_gateway_sigterm_delivery.py`).
`make up` waits for Gateway `/health`; failures show Compose status and Gateway logs.

Docker logs/restarts resolve `DEER_FLOW_ROOT` from this checkout before Compose,
as start/stop do.

Full list: `make help`.

**Module commands** (from each module):

```bash
# Backend (see backend/AGENTS.md for the full set)
cd backend && make dev        # Gateway API with reload (port 8001)
cd backend && make test       # backend-standard lane via scripts/run-test-lane.sh
cd backend && make test-blocking-io  # Strict blocking-I/O suite
cd backend && make lint       # ruff check
cd backend && make format     # ruff format

# Frontend (see frontend/AGENTS.md for the full set)
cd frontend && pnpm dev       # Dev server: Webpack by default (override with DEER_FLOW_DEV_BUNDLER=turbo)
cd frontend && pnpm check     # Lint + type check (run before committing)
cd frontend && pnpm test      # Unit tests
```

Host pnpm calls use `scripts/pnpm.py`: native Windows tries `pnpm.cmd` before
`pnpm`; POSIX reverses the order. Its Corepack fallback applies the same ordering
to `corepack.cmd` and `corepack`. The runner operates from `frontend/` so
Corepack honors its pinned package-manager version.

### Prerequisites before `make dev`

Run `make config`, then `make install`, then `make dev` on first setup.
`make dev` requires existing config; both runtime configs are API-editable and
gitignored. Never commit them.

### Run a single test

```bash
# Backend (pytest); run one file or one test function
cd backend && python -m pytest tests/test_compose_default_bind_host.py -q
cd backend && python -m pytest tests/path/to/test.py::test_func -q

# Frontend (rstest)
cd frontend && pnpm rstest run <pattern>     # e.g. pnpm rstest run my-component
```

### Logs

- Docker stack: `make docker-logs` (or `docker compose -f docker/... logs -f <svc>`).
- Local `make dev`: Gateway and frontend output goes to
  `logs/gateway.log` and `logs/frontend.log` in the repository root.
  Run `tail -f logs/gateway.log logs/frontend.log` there to follow both.

## Testing and delivery

Backend `test_*.py` files go in `backend/tests/{unit,integration,contracts}`; frontend tests mirror `src/` under `tests/unit/` or use `tests/e2e/`. Each slice: identify the public seam, add one focused regression, prove failure, implement minimally, then pass it and the narrowest static check. At completion run the applicable standard lane once; no repository-wide lane per slice. Before a lane run `python3 scripts/test_preflight.py <lane>` (runner does this automatically); after adding/moving tests run `python3 scripts/test_inventory.py`. Select lanes by behavior and stage. Combined lanes replace included base lanes on the same candidate. See [testing guidelines](docs/testing-guidelines.md), [runbook](docs/testing/test-lane-runbook.md), [coverage](docs/testing/coverage-matrix.md), [inventory](scripts/test_inventory.py), [migration ledger](docs/testing/test-migration-ledger.md). Reuse only on the same candidate, dependencies, config and environment; rerun after relevant changes or incomplete evidence. Preserve coverage. Smoke is a mock E2E subset; missing credentials are unexecuted.

Contracts, authorization, persistence, migrations and core runtime need matching contract/integration checks. Auth, RBAC, persistence, memory, admin, Agent, Skill and Workflow need matching standard lane plus `pr-standard`, the cross-stack gate. GitHub Actions selects Real E2E for protected high-risk paths; report its selection at handoff. `core-full` is for explicit release/delivery/full acceptance only. Restricted backend commands use `UV_CACHE_DIR=/tmp/deer-flow-uv-cache`. If sandbox denies a socket test, report and rerun where local sockets work; do not bypass by changing code/tests. For hangs/timeouts report command, elapsed time and last test. For `pr-standard`/`core-full`, report sub-lane summaries and parent `TEST_LANE_DURATION`. Before pushing a candidate, replay the CI document gates locally: `python3 scripts/check_documents.py` and `python3 scripts/check_upstream_patches.py --base <current develop tip> --upstream-baseline 345f08be00c8a9495079b732a39b46aa9af1584e` (new tracked `.md` needs a [document-policy](docs/governance/document-policy.json) registration; a develop governance sweep re-anchors the ledger `previous_*` allocation).

## Compatibility

Keep enterprise behavior at Extension → Adapter → registered minimal runtime patch. Preserve Run/Thread lifecycles, streaming, tools, restoration and persistence. Config states offline capabilities and permission limits and reports effective state. Validate with customization off and enterprise limits on. Log each harness patch's reason, alternatives, impact, validation, owner and removal condition. Resolve conflicts per behavior/contract; report sync, integration and compatibility separately. Registration does not prove compatibility.

KnowledgeBase list/create uses `/api/resources` with Resource Governance visibility; responses expose canonical identity/visibility and keep provider bindings server-side. Qodo Cover configs are local assets. Stagehand E2E (`frontend/tests/e2e/stagehand/`) uses its specialty lane. Archived validator designs are not callable skills.

## Task documentation

Follow the [task route](docs/agents/task-routing.md) for contract, decisions, code and validation. Its five stops start source verification, not proof. Root owns global rules; routes own domain references. Terms: [CONTEXT.md](CONTEXT.md); UI display terms: [term table](docs/plans/2026-08-26-term-glossary.md). Docs index: [docs/README.md](docs/README.md). ADRs are in `docs/adr/`, dated decisions in `docs/decisions/`, indexed in their README. Current docs govern; drafts propose, superseded docs point forward, archives preserve history. Historical tests never validate current candidates. Update docs for behavior, interface, config, architecture or workflow changes.

## Commit, security and operations

Use Conventional Commits (`fix(scope): imperative summary`). PRs list behavior, checks, issues and visual evidence. Never commit secrets; use untracked local config and run `make doctor` for environment issues ([local ops](docs/agents/local-ops-notes.md#security--configuration)). Nginx loopback is public entry; bind new ports explicitly ([deployment](docs/agents/local-ops-notes.md#deployment)). Keep session artifacts in ignored `dev-log/`, never repo root; never force-add them ([session files](docs/agents/local-ops-notes.md#session--working-files-dev-log)). Test-account passwords equal their email; see [account table](docs/agents/test-accounts.md).

## Agent skills

### Issue tracker

Issues live in GitHub (`Orbit-Crew/iDeer`) and are synced to Gitea (`TechCode/iDeer`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` + `docs/adr/`. See `docs/agents/domain.md`.

## References

- Backend work → **[backend/AGENTS.md](backend/AGENTS.md)**
- Frontend work → **[frontend/AGENTS.md](frontend/AGENTS.md)**
- Setup & install → **[Install.md](Install.md)**, **[CONTRIBUTING.md](CONTRIBUTING.md)**
- Project overview & usage → **[README.md](README.md)** (translations: `README_zh.md`,
  `README_ja.md`, `README_fr.md`, `README_ru.md`, `README_pt.md`, `README_ko.md`)
- Security policy → **[SECURITY.md](SECURITY.md)**
- Changes → **[CHANGELOG.md](CHANGELOG.md)**
- Cutting a release → **[RELEASING.md](RELEASING.md)**

## Cross-cutting conventions

Repo-wide conventions:

- Update `README.md` for user-facing changes and the relevant `AGENTS.md` for
  development/architecture changes in the same change set.
- **Test-driven development** — features and bug fixes ship with tests. Backend tests live
  in `backend/tests/` (TDD is mandatory there; see [backend/AGENTS.md](backend/AGENTS.md));
  frontend tests live in `frontend/tests/`.
  Skill-creator tests must preserve YAML values/body, restore bytecode settings,
  and check invalid metadata through offline CLI subprocesses.
  Public skill script regressions live in `backend/tests/unit/skills/` and run in
  the backend test lanes. Exercise dependency fallbacks with the optional
  import unavailable and mock HTTP transport to keep tests offline.
  Video, podcast, and chart-visualization CLI failures exit non-zero;
  diagnostics on stderr, success URLs on stdout; test offline.
- **Before pushing** — backend `make format`, frontend `pnpm check`.
  Backend CI enforces `ruff format --check`.
- **Skill text encoding** — use explicit UTF-8 for textual skill resources.
  Read `SKILL.md` with `encoding="utf-8-sig"` to strip a leading BOM; write with
  `encoding="utf-8"`. Never rely on the platform locale.
- **Version lockstep** — keep `backend/pyproject.toml`,
  `backend/packages/harness/pyproject.toml`, `frontend/package.json`, and
  `deploy/helm/deer-flow/Chart.yaml` (`version`/`appVersion`) identical.
  `backend/uv.lock` must match both `deer-flow` and `deerflow-harness` in PEP 440 form.
  Run `scripts/bump_version.sh <ver>` (requires `uv` on `PATH`) to update all five
  fields and the lock, then `scripts/verify_versions.sh <ver>`. Tag-triggered CI
  (iDeer: `ideer-*` tags) blocks all publishing on drift. See [RELEASING.md](RELEASING.md).

<!-- gitnexus:start -->
# GitNexus — Code Intelligence

Before editing a symbol, run upstream impact and report callers, processes, and risk. Use MCP `impact(...)` or the CLI. HIGH or CRITICAL requires warning the user before edits. UNKNOWN remains unresolved; confirm callers in source before treating an empty result as safe. Search supplements graph analysis, never replaces it.

Before committing, run complete `detect_changes({scope: "all"})`. Partial or truncated output is unresolved, and zero means unseen, not unaffected. **Doc-only commits are exempt from re-indexing.** This exception applies only when every changed path ends in `.md` and the output is partial but not truncated; record that partial result in the commit message. For every other candidate, rerun incomplete or zero analysis until complete.

For unfamiliar code, use `query(...)`; use `context(...)` for symbol callers, callees, and flows. Rename through GitNexus. For security review, `explain(...)` requires a prior `analyze --pdg`. See [GitNexus operations](docs/agents/gitnexus-operations.md#operations) for commands, resources, index identity, and recovery.
<!-- gitnexus:end -->
