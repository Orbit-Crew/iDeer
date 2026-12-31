---
id: docs-local-runtime-implementation-inventory
kind: reference
status: current
owner: repository maintainers
scope: Local Runtime line implementation inventory — Server control-plane and extension-package seams on this repository, plus device-side ownership pointer to Orbit-Crew/iDeer-Desktop after Issue #106 (PR #142)
last-verified: 2026-12-31
verified-against: origin/develop @ 3f989eadd
---

# Local Runtime implementation inventory

This inventory records the **Server-side** code seams of the Local Runtime line
in this repository (device control plane, broker, artifact intake, receipt
recovery, extension package, and production Agent tool assembly).

> **Issue #106 / PR #142 ownership update (2026-10-24):** The former root
> `local-runtime/` client tree (21 `local-runtime/core/*` modules, 26 client
> tests, packaging metadata) and local client test lane were deleted from this
> repository (see `docs/acceptance/issue-106/report.md`). The sole device-side
> implementation (transport, allowed-root files, local Python, consent store,
> OS secret store, redaction gate, CLI/tray, artifact uploader, local MCP host,
> and signed wire protocol client) is now maintained in
> **`Orbit-Crew/iDeer-Desktop`**.

## Server-side seams (this repository)

| Concern | Current location | Symbol / evidence | Use |
| --- | --- | --- | --- |
| Gateway application lifecycle | `backend/app/gateway/app.py` | `_configure_extensions`, `create_app`, router includes around the `app.include_router` block | Register device routes and broker lifecycle without changing the harness |
| Route authentication | `backend/app/gateway/authz.py` | `AuthContext`, `get_auth_context`, `require_auth`, `require_permission`, `get_current_rbac_user` | Browser/admin identity and owner checks |
| RBAC users | `backend/app/agentplatform/rbac_models.py` | `UserModel`, `UserRole`, shared `Base` | Foreign key for device ownership and admin actions |
| Persistence engine | `backend/packages/harness/deerflow/persistence/` | `Base`, `get_session_factory`, migration environment | Device tables and indexes |
| Resource boundary | `backend/app/agentplatform/resource_models.py` | `ResourceType` and `Resource` check constraints | Explicitly keep `device` out of Resource APIs and enums |
| Resource HTTP API | `backend/app/gateway/routers/resources.py` | resource request models and route handlers | Negative boundary tests: device operations must not be resource operations |
| Audit trail | `backend/app/agentplatform/audit_model.py` and `backend/app/gateway/routers/audit_logs.py` | `AuditLog`, audit route models | Pair, revoke, block, and task security events |
| Tool assembly | `backend/app/agentplatform/tool_adapter.py` | `ToolAssembler`, `TOOL_ASSEMBLER`, `bind_lead_tool_assembly`, `install_tool_scopes` | Apply per-run server authorization, knowledge scope, and registered device capabilities before model exposure (`tools/assembly.py:assemble_tools` is retained only for unit tests) |
| Extension contract | `backend/packages/extension-api/deerflow_extension_api/contracts.py` | `RunEvidenceEnvelope`, `TaskInfo`, `TaskOutcome`, `ExtensionService`, `ExtensionRegistry` | Additive integration point for receipts and runtime services |
| Evidence implementation | `backend/packages/agentplatform-extension/agentplatform_extension/evidence.py` | `RunEvidenceBinding`, `build_run_evidence_envelope` | Attach local execution receipts to the canonical run evidence |
| Workflow evidence | `backend/app/agentplatform/workflows/v2/store.py` and `backend/app/workflow_worker/run_session.py` | `_canonical_run_evidence`, `_workflow_run_evidence_context` | Preserve run ownership and receipt lineage |
| Existing run cancellation | `backend/app/gateway/routers/thread_runs.py`, `backend/app/gateway/routers/runs.py` | run lifecycle request/response models and handlers | Parent semantics for local task cancel/expiry |
| Extension loading | `backend/packages/harness/deerflow/extensions/` and `backend/app/gateway/app.py` | extension loader plus `_configure_extensions` | Keep Local Runtime integration outside harness patches |
| Device control plane | `backend/app/device_control/` | `models.py`, `pairing.py`, `protocol.py`, `broker.py`, `service.py`, `identity.py`, `desktop_login.py`, `release_compatibility.py` | Pairing, owner confirmation, sessions, signed broker, desktop login, compatibility gate, and lifecycle |
| Receipt archive & persistence | `backend/app/device_control/receipt_archive.py`, `receipt_models.py` | `device_control_task_receipts` (`20261021_receipt_outbox` migration) | Durable receipt replay/acknowledgment and canonical tool-evidence projection |
| Device HTTP API | `backend/app/gateway/routers/devices.py`, `backend/app/gateway/routers/local_tasks.py` | pairing, register/complete, lifecycle, task, receipt, and WebSocket routes | Browser and runtime control plane boundary |
| Device persistence | `backend/app/agentplatform/persistence/migrations/versions/20260909_device_control_plane.py` (plus `20261018_desktop_login`, `20261021_receipt_outbox`, `20261024_task_history`) | device, pairing, session, desktop login, receipt outbox, and task history tables | Durable ownership, receipt durability, and one-time claims |
| Device artifact intake | `backend/app/device_control/artifacts.py` | `DeviceArtifactStore`, `ArtifactUploadGrant` | Session/task-bound single-use grants, streaming size/hash checks, and atomic workspace handles |
| Extension local_runtime package | `backend/packages/agentplatform-extension/agentplatform_extension/local_runtime/` | `authorization.py`, `provenance.py`, `receipts.py`, `routing.py`, `tools.py` | Six-factor capability trim, frozen-route dispatch, `local.mcp.<server>.<tool>` projection, and receipt chain |
| Production Agent MCP assembly | `backend/app/agentplatform/runtime_adapter.py`, `backend/app/gateway/canonical_agent_run_preparation.py` | `build_canonical_agent_factory`, `prepare_canonical_agent_run` | Converts the frozen run authorization and device route into executable LangChain tools; model receives capability names and schemas, never a device selector |
| Authenticated MCP capability registry | `backend/app/device_control/broker.py`, `backend/app/gateway/routers/devices.py`, `backend/app/gateway/run_preparation.py` | `DeviceConnection.tool_descriptors`, `_bind_local_runtime_context` | Binds online status, owner, capabilities, schema descriptors, and schema hashes from the signed device session before Agent assembly; request context cannot forge device facts |
| Session invalidation | `backend/app/device_control/broker.py`, `backend/app/gateway/routers/devices.py` | `DeviceBroker.invalidate` | Owner disconnect/revoke closes active sockets and fails pending tasks; rejected or expired sessions require re-pairing |
| Server-side tests | `backend/tests/unit/device_control/*`, `backend/tests/unit/agentplatform/test_local_runtime_{extension,mcp_integration}.py`, `backend/tests/contracts/test_device_resource_boundary.py`, `backend/tests/integration/api/{test_devices_router,test_devices_router_auth_gate,test_device_compatibility_gate,test_local_knowledge_consent_gate,test_local_registration_gate,test_local_task_history,test_receipt_api}.py` | Server unit, contract, and integration suites | Verify pairing, auth gates, resource boundary, receipt durability, and MCP projection |
| Test helpers | `backend/tests/conftest.py`, `backend/tests/_gateway_e2e_env.py`, `backend/tests/_router_auth_helpers.py` | database, app, and authenticated-client fixtures | Device and protocol test setup |

## Device-side runtime (external repository: `Orbit-Crew/iDeer-Desktop`)

The following capabilities formerly lived under `local-runtime/core/*` in this
repository and are now owned solely by `Orbit-Crew/iDeer-Desktop` (Issue #106,
PR #142):

- Outbound WebSocket client (`transport`), allowed-root file store (`files`),
  isolated Python executor (`python`), SQLite consent store (`consent`), OS
  secret store & `local:<name>` resolver (`secrets`), streaming redaction gate,
  admin CLI (`cli`), tray & pairing UI (`tray`), artifact uploader
  (`artifacts`), local MCP host (`mcp`), and wire-protocol client (`protocol`).
- Legacy Server-side tests removed in #106 (including client `local-runtime/tests/*`
  and `test_secrets_gate.py`) are no longer present in this repository.

## Reusable behavior

- User identity and route authorization already have a fail-closed provider
  path in `authz.py`; device owner checks should compose with it.
- Resource versions and run snapshots demonstrate immutable, hash-addressed
  evidence. Local receipts should follow the same content-hash and parent-run
  approach rather than adding a second audit source.
- Tool exposure is gated through `ToolAssembler` (`backend/app/agentplatform/tool_adapter.py`):
  capability filtering happens before model exposure so unauthorized device
  actions are absent from the model's tool list rather than rejected only after
  model selection.
- The extension API is additive by design: optional fields and default protocol
  methods preserve compatibility for existing extensions.
