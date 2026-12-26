---
id: adr-0008-production-testability-and-zero-silence-baseline
kind: decision
status: current
owner: repository maintainers
scope: production testability invariants, Runtime Zero-Silence Guard, BackgroundTaskSupervisor, strict control-plane OpenAPI typing, unified sandbox error/encoding contract, and auth-bypass prohibition
last-verified: 2026-12-26
verified-against: worktree Neowyh/m0-251 @ 0af890af6
---

# Production Testability and Runtime Zero-Silence Baseline

## Decision

iDeer enforces production testability and zero silent failures as first-class architectural invariants rather than attempting to catch hidden runtime bugs solely by adding more tests. Specifically: all test suites enforce the **Runtime Zero-Silence Guard** (failing on undeclared backend `ERROR`/`CRITICAL` logs, unretrieved async task exceptions, browser `pageerror`/`console.error`, container tracebacks, and external DNS lookups); production code migrates bare background tasks to a unified `BackgroundTaskSupervisor`, fails fast on self-assembly/security/programming invariant errors while exposing explicit `degraded` readiness for external remote services, and mounts React/Next.js error boundaries; all iDeer-owned control-plane endpoints declare strict Pydantic response models feeding OpenAPI gates and a generated frontend TypeScript SDK plus Zod-validated streaming schemas; Local, AIO, and E2B sandbox adapters share one consistent exception and GB18030 decoding contract; and tests prohibit auth middleware bypasses (`DEER_FLOW_AUTH_DISABLED=1`, `make_authed_test_app`, `call_unwrapped`), global import-time executor mocks, and global auto-user injection.

## Considered Options

- **Add more tests without changing production architecture**: Rejected because audit of 221 historical production defects showed ~73% of broad exception handlers swallow errors, 119 bare `create_task` sites drop exceptions, 186 endpoints return untyped `dict`, and 85+ route tests bypass real middleware—capping test-only interception at ~62%.
- **Rewrite all upstream native routes for OpenAPI typing**: Rejected because mutating upstream route signatures creates recurring merge conflicts during DeerFlow upgrades; constraining strict OpenAPI typing to iDeer-owned control-plane routers plus a CI ban on new untyped endpoints achieves contract safety with low merge friction.

## Consequences

- Enabling the **Runtime Zero-Silence Guard** will surface pre-existing swallowed errors in legacy unit tests; integration, contract, and E2E lanes enforce it immediately while legacy unit tests use a strictly ratcheting allowlist burned down to zero by M4.
- Route tests require lightweight test-signed JWT/CSRF helpers against real middleware seams instead of bypassing authentication, adding minor setup discipline in exchange for eliminating entire classes of RBAC, CSRF, and missing-identity regressions.
