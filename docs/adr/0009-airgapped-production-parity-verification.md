---
id: adr-0009-airgapped-production-parity-verification
kind: decision
status: current
owner: repository maintainers
scope: Air-Gapped Parity Stack, Deterministic Upstream Simulator, x86-64 + Docker Engine >= 28 offline baseline, On-Site Acceptance Gate, and 4-pipeline CI consolidation
last-verified: 2026-12-26
verified-against: worktree Neowyh/m0-251 @ 0af890af6
---

# Air-Gapped Production-Parity Verification and Out-of-Process Protocol Simulator

## Decision

iDeer adopts the **Air-Gapped Parity Stack** paired with an out-of-process **Deterministic Upstream Simulator** as its canonical end-to-end verification architecture, gradually retiring the 4,276-line hand-written frontend `mock-api.ts` and replacing in-process Python model mocking (`ReplayChatModel`) at the E2E layer. Unmodified production container images (Nginx, Frontend, Gateway, Workflow Worker, PostgreSQL 16, Redis 7, and—in release packaging verification—real AIO Sandbox plus bundled network proxy) run inside a Docker `internal: true` network audited by an internal DNS sinkhole (`external_dns_queries == 0`), driven by a containerized Playwright runner with full authentication and CSRF enabled. Normalized request-hash replay and chaos fault injection live in the external simulator over real HTTP/SSE protocols. Offline delivery locks onto an x86-64 + Docker Engine >= 28 baseline, pairs GitHub Actions PR gates (`Profile B-Lite`, ≤10 min) with self-hosted air-gapped DinD bundle verification (`Profile A`), and ships an automated **On-Site Acceptance Gate** (`ideer doctor --strict`) inside the offline bundle.

## Considered Options

- **Keep expanding in-process `ReplayChatModel` and host-process `run-real-e2e.sh`**: Rejected because in-process Python substitution bypasses real HTTP/SSE clients, retries, circuit breakers, Nginx proxy headers/body limits, PostgreSQL/Redis multi-instance semantics, and air-gapped egress auditing—missing all nine verified offline/production P0 defects.
- **Run live third-party LLM calls and full multi-GB AIO sandbox builds on every PR in GitHub Actions**: Rejected because live models introduce non-deterministic flakes that erode CI trust, and GitHub free runners repeatedly time out (>25 min) pulling multi-GB sandbox base images and hit disk limits (~14–20 GB free).

## Consequences

- Complete air-gapped bundle verification (`Profile A`) and nightly live LLM/RAGFlow evaluations require a dedicated self-hosted/intranet runner with local image caching and adequate disk space.
- Because offline compatibility is locked to x86-64 and Docker Engine >= 28, hosts outside that baseline fail fast at packaging, preflight, and startup rather than running untested fallback code paths.
- Consolidating 25 fragmented CI workflows into 4 authoritative pipelines and replacing keyword-based lane selection eliminates silent skips and deployment/core-backend routing blind spots.
