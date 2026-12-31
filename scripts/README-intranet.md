# iDeer Intranet Deployment Guide

This guide covers deploying iDeer on an air-gapped (intranet/offline) environment.

## Prerequisites

### On an Internet-Connected Machine (Build Host)

1. **x86-64 (`linux/amd64`)** host with **Docker Engine >= 28** and Docker Compose v2 installed (non-x86-64 platforms such as `linux/arm64` and Docker Engine < 28 are unsupported in this cycle and fail fast)
2. This repository cloned
3. Run the packaging script to create an offline bundle:

```bash
scripts/package-intranet-offline.sh --version <version-tag>
```

This produces a self-contained bundle in `dist/intranet/ideer-<version>/` containing:
- Docker images (gateway, frontend, nginx, custom sandbox image as `ideer-sandbox:<version>`, and sandbox network proxy image as `ideer-sandbox-network-proxy:<version>`)
- Source code archive
- Deploy, pre-check, and shared sandbox config helper scripts (`deploy-intranet.sh`, `check-intranet.sh`, `_sandbox_config.sh`), plus the bundled deployment guide
- Config templates
- `bundle-manifest.json` (component fingerprints, `sandbox_network_proxy_image`, and source snapshot) and `SHA256SUMS`
- `wheels/` — offline skill runtime wheels (data-analysis, PPT generation, data-report), pinned to exact versions

The `wheels/` directory pins the same exact runtime versions baked into the
custom sandbox image. The full set is shared between
`scripts/package-intranet-offline.sh` (`SKILL_WHEEL_PINS`) and
`docker/sandbox/Dockerfile`; `resources/skills/data-report/requirements.txt`
only declares the `data-report` subset (`pandas`, `openpyxl`, `numpy`, plus
comments for the four transitive deps), not all 17 pins:
`pandas==2.3.3`, `numpy==2.2.6`, `openpyxl==3.1.5`,
`python-dateutil==2.9.0.post0`, `six==1.17.0`, `pytz==2026.6`,
`tzdata==2026.2`, `duckdb==1.5.2`, `python-pptx==1.0.2`, `pillow==12.3.0`,
`python-docx==1.2.0`, `defusedxml==0.7.1`, `lxml==6.2.1`, `pypdf==7.4.2`,
`pdfplumber==0.11.10`, `pdf2image==1.17.1`, `pyyaml==6.0.5` (the last seven
are the #260 offline skill runtime deps for all 62 bundled skills). The
custom sandbox image also bakes in `soffice` (LibreOffice), `pdftoppm`
(poppler), `pandoc`, `qpdf` and the `ocr` CLI (`@alibaba-group/open-code-review@1.15.6`);
`node` is verified in the base image rather than reinstalled. The packager
proves the built image with `--network=none` via
`scripts/verify-sandbox-offline.py` before shipping it. The base image ships
a Chromium binary at `/usr/local/bin/chromium`, but the Python `playwright`
package is intentionally not bundled, so
`data-report/scripts/browser_check.py` falls back to 8 static HTML checks.
`docker/sandbox/Dockerfile` also bakes in `OCR_NO_UPDATE=1`, so the `ocr`
CLI never emits external npm update checks in air-gapped deployments.

Not every helper mentioned in the bundled skills' `SKILL.md` files is
bundled (no skill is removed from `bundled-skills.txt`): `anthropic-docx`
expects npm `docx` (`require('docx')`); `anthropic-pptx` expects npm
`pptxgenjs`, `sharp`, `react-icons` and CLI `markitdown`; `anthropic-xlsx`
expects CLI `markitdown`; and `anthropic-pdf` expects Python `reportlab`
and CLIs `pdftk`, `tesseract` (Python `pytesseract` exists in the base
image) and `magick` (`convert` exists; `poppler-utils` supplies
`pdftoppm`/`pdfinfo`/`pdftotext`/`pdfimages`).
`numpy==2.2.6` requires Python >=3.10 (set
`SKILL_WHEELS_PYTHON_VERSION=3.11` on the build host when the target Python
differs from the default 3.12). `pandas` must stay on 2.x: pandas 3.x turns
string columns into `str`, regressing data-report analysis (date/dimension
columns become unclassified and growth_rate/spike/trend/cross_dimension
analyses disappear). These wheels are installed into the **host** Python for
the `LocalSandboxProvider` / local path; the default AIO sandbox path runs
skill scripts inside `ideer-sandbox:<version>`, whose dependencies are baked
into the custom image at build time.

The sandbox image (`ideer-sandbox:<version>`) is built by the packaging script
from `docker/sandbox/Dockerfile` and bundled by default so the AI sandbox (file
writes, bash execution, data-report/analysis scripts) works offline. The
Dockerfile extends
`enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:1.11.0`
by default (pinned; mirror `:latest` tags may be frozen on an older digest
that lacks `/v1/bash/*`), installs the exact pinned Python dependencies at
build time, and runs an `import pandas, numpy, openpyxl` smoke check without
overriding `ENTRYPOINT`/`CMD`. Override the base image with
`--sandbox-image <image>` or skip it entirely with `--no-sandbox` (not
recommended -- sandboxed tools will be unavailable). `MANIFEST.txt` and
`bundle-manifest.json` (`sandbox_base_image`, `sandbox_recipe`) record the base
image and recipe.

`resources/skills/` is fully tracked in git, so the bundle contains the tracked
skill set of the candidate being packaged. For official releases pass
`--skills-manifest <csv>` (expected custom skill names); packaging fails
immediately if any listed skill is missing, and `MANIFEST.txt` records the
actual `Custom Skills` list so the delivered bundle can be audited against it.

### On the Intranet Target Machine

1. **x86-64 (`amd64`)** host with **Docker Engine >= 28** and Docker Compose v2 installed (required by isolated sandbox networking and bundled ELF64 x86-64 binaries such as `vendor/officecli/officecli`)
2. At least 10 GB free disk space
3. Port 2026 available (the default `PORT` used by `nginx`; configure a different one in `env.intranet`)

## Step-by-Step Deployment

### 1. Transfer the Bundle

Copy the entire bundle directory to the target machine:

```bash
scp -r dist/intranet/ideer-<version>/ user@target:/opt/ideer/
```

Or use a USB drive, internal file share, or any approved transfer method.

### 2. Configure the Deployment

The runtime config (`runtime/config.yaml`) and env (`env.intranet`) are generated by `./deploy-intranet.sh prepare`. Before the first run, seed the model list:

```bash
cd /opt/ideer/

# Seed runtime/config.yaml from the bundle template
./deploy-intranet.sh prepare

# Configure LLM endpoint and other settings in the generated runtime config
vi runtime/config.yaml

# Optional: change the exposed port in the generated env
vi env.intranet
```

#### LLM Endpoint Configuration

In `runtime/config.yaml`, set your internal LLM endpoint:

```yaml
models:
  - name: your-model-name
    display_name: Your Model
    use: langchain_openai:ChatOpenAI
    model: your-model-name
    api_key: $OPENAI_API_KEY
    base_url: http://your-llm-server:8000/v1
    request_timeout: 600.0
    max_retries: 2
    max_tokens: 8192
    temperature: 0.7
    supports_vision: false
```

If using a self-hosted vLLM, Ollama, or similar service, point `base_url` to its OpenAI-compatible endpoint.

`prepare` also enables `agents_api`, points the officecli tool mount at the bundled `vendor/officecli/officecli` binary (when present), backfills `loop_detection.tool_freq_overrides.bash` (`warn: 45`, `hard_limit: 65`) on upgrades when an existing `runtime/config.yaml` has a `loop_detection` block without `tool_freq_overrides` (idempotent; any operator-configured `tool_freq_overrides` is preserved untouched, and edits to `loop_detection` hot-reload on the next run without restarting the gateway), rewrites `sandbox.image` in `runtime/config.yaml` to the bundled `ideer-sandbox:<version>` tag when the sandbox image is present locally, and rewrites/inserts `sandbox.network.proxy_image` to the bundled `ideer-sandbox-network-proxy:<version>` tag (handling quoted values, empty strings, inline comments, duplicate keys, and `ghcr.io/` / `docker.io/` placeholders) when the proxy image is present locally. On upgrades, existing `ideer-sandbox:<old>` and `ideer-sandbox-network-proxy:<old>` tags are switched to the current bundle's tags even when the old tags are still present locally, and `IDEER_SANDBOX_IMAGE` / `IDEER_SANDBOX_NETWORK_PROXY_IMAGE` in `env.intranet` are updated in place (idempotent, no duplicate lines). A user-configured image name that exists locally and is not `ideer-sandbox*` is left untouched; only `AioSandboxProvider` deployments are patched. When `sandbox.network.mode` is `isolated` or `allowlist`, `validate_runtime` fails fast if the effective `proxy_image` is empty or missing from the local Docker daemon.

No manual sandbox configuration is required on the normal path: `prepare` points `sandbox.image` and `sandbox.network.proxy_image` at the bundled images automatically. The custom image already contains the pinned Python dependencies, so no extra in-container `pip install` is needed.

### 3. Run Pre-check

Verify the environment is ready:

```bash
./check-intranet.sh
```

This checks Docker, images, config files, ports, and disk space. Fix any errors before proceeding.

To also verify LLM connectivity:

```bash
IDEER_LLM_ENDPOINT=http://your-llm-server:8000 ./check-intranet.sh
```

### 4. Deploy

```bash
./deploy-intranet.sh up
```

This will:
1. Run the same bundle prep as `prepare` (extract source, seed runtime config/env)
2. Load Docker images
3. Start all services
4. Run health checks
5. Auto-create the super admin account (email defaults to `super_admin@test.com`;
   when `IDEER_ADMIN_PASSWORD` is unset, a random password is generated, shown
   once during initialization, and saved to `runtime/data/.super-admin-password`;
   override with `IDEER_ADMIN_EMAIL` / `IDEER_ADMIN_PASSWORD`; skipped when an
   admin already exists)
6. Seed the complete bundled resource manifest (`bundled-resources.json`) —
   bundled skills, agents (`fault-zeroing`, `srs-writing`, and others), and the
   `fault-zeroing` workflow — as **public canonical resources owned by the
   super admin** via the canonical seeder, once the gateway is healthy

Seeding uses the `keep` conflict policy by default: bundled resources modified
on-site after install are left untouched and listed in the seeder report; pass
`--bundled-conflict override` (or `IDEER_BUNDLED_CONFLICT=override`) to publish
the bundled content as a new version instead. Seeding failure aborts the
deployment.

To preview what would happen without making changes:

```bash
./deploy-intranet.sh --dry-run up
```

To skip the pre-check (not recommended):

```bash
./deploy-intranet.sh --skip-check up
```

### Upgrading and incremental bundles

Copy the new bundle over the deployment directory, then:

```bash
docker load -i ideer-images-<new-version>.tar
./deploy-intranet.sh --version <new-version> restart
```

Upgrades re-extract the bundled source and refresh the `env.intranet` image
tags to the new version automatically. To remove old image tags after a
successful upgrade, either run `./deploy-intranet.sh prune-old` or add
`--prune-old` to the restart command (runs only after all health checks
pass). Only `ideer-gateway:*` / `ideer-frontend:*` tags are pruned; keep
`--keep-versions <n>` recent versions for rollback (default 2, 0 = current
version only). No `ideer-sandbox:*` or `ideer-sandbox-network-proxy:*` tag is
ever pruned, so the previous custom sandbox and proxy images stay available for
rollback.

Sandbox and sandbox network proxy image updates ship only in full bundles. An
existing deployment upgrading from a version whose sandbox image lacks the
pinned Python dependencies (pandas/numpy/openpyxl for data-report) or lacks
`ideer-sandbox-network-proxy:<version>` **must use a full bundle** and
`docker load -i ideer-images-<new-version>.tar`. Incremental bundles omit both
the sandbox image and the proxy image: `docker load` only retags local old tags
via `ensure_sandbox_tag` / `ensure_sandbox_proxy_tag`. Once the custom sandbox
and proxy images are present, later incremental upgrades may reuse them.

To save transfer size when upgrading an existing deployment, build an
incremental bundle on the build machine:

```bash
scripts/package-intranet-offline.sh --version <new-version> --incremental --incremental-from <old-version> --force
```

The incremental package compares the new source against the base bundle's
`bundle-manifest.json`. It only builds/exports changed gateway or frontend
images, and carries a source delta plus deletion list; unchanged components
and skill wheels are reused. The target machine reuses its local
`nginx:1.31.2-alpine`, `ideer-sandbox`, and `ideer-sandbox-network-proxy`
images (the deploy script retags local `ideer-sandbox:*` and
`ideer-sandbox-network-proxy:*` to the new version automatically). The
incremental bundle does not ship new sandbox or proxy image contents.
Incremental bundles are for upgrades only -- fresh installs must use a full
bundle.

### 5. Verify

After deployment, access iDeer at `http://localhost:2026` (or the port configured in `env.intranet`).

Check service status:

```bash
./deploy-intranet.sh status
```

View logs:

```bash
./deploy-intranet.sh logs
./deploy-intranet.sh logs gateway
./deploy-intranet.sh logs frontend
```

## Managing Services

| Command | Description |
|---------|-------------|
| `./deploy-intranet.sh up` | Start services |
| `./deploy-intranet.sh stop` | Stop services |
| `./deploy-intranet.sh restart` | Restart services |
| `./deploy-intranet.sh status` | Show running containers |
| `./deploy-intranet.sh logs` | Follow all logs |
| `./deploy-intranet.sh logs gateway` | Follow gateway logs |
| `./deploy-intranet.sh prepare` | Extract and seed config only |
| `./deploy-intranet.sh prune-old` | Remove old `ideer-gateway:*` / `ideer-frontend:*` image tags (keeps the current version plus `--keep-versions` recent versions, default 2) |

## Troubleshooting

### Services fail to start

1. Check logs: `./deploy-intranet.sh logs gateway`
2. Verify config: ensure `config.intranet.yaml` has valid `models` entries
3. Check Docker: `docker ps -a` to see container status and exit codes

### Health check timeout

If the deploy script hangs at health checks:
- The gateway may be crashing -- check `./deploy-intranet.sh logs gateway`
- The LLM endpoint may be unreachable from inside the container
- Try: `docker compose -p ideer down` then `./deploy-intranet.sh up`

### Port conflict

If port 2026 is in use, edit `env.intranet` and change the `PORT` value, then restart:
```bash
./deploy-intranet.sh restart
```

### LLM connection refused

- Verify the LLM server is running and accessible from the Docker network
- Check that `base_url` in `config.intranet.yaml` uses the correct host/port
- For host-network services, use `host.docker.internal` or the host IP

### Container image not found

If Docker reports missing images:
```bash
./deploy-intranet.sh load
```

If the sandbox reports `image ... was not found` when the AI writes files or
runs commands, the sandbox image is missing or `sandbox.image` points at a
locally absent name:
```bash
docker images | grep sandbox
grep -n -A3 '^sandbox:' runtime/config.yaml
```
Fix by re-loading the images tar (then `./deploy-intranet.sh restart` to let
`prepare` rewrite `sandbox.image`), by `docker load`ing a custom sandbox image
and setting `sandbox.image` to it, or by switching `sandbox.use` to
`deerflow.sandbox.local:LocalSandboxProvider` (no container isolation).

### Sandbox runtime dependencies missing / data-report failure

Symptoms after uploading an xlsx/csv: the data-report script raises
`ModuleNotFoundError: No module named 'pandas'` / `'numpy'` / `'openpyxl'`, or
analysis results degrade (date/dimension columns land in `unclassified` and
growth_rate/spike/trend/cross_dimension analyses disappear, typically from
pandas 3.x).

Check the image, the running sandbox container, and the host interpreter
(expected output `2.3.3 2.2.6 3.1.5`):
```bash
docker run --rm --entrypoint python ideer-sandbox:<version> -c "import pandas, numpy, openpyxl; print(pandas.__version__, numpy.__version__, openpyxl.__version__)"
docker ps --filter name=sandbox
docker exec <sandbox-container> python -c "import pandas, numpy, openpyxl; print(pandas.__version__, numpy.__version__, openpyxl.__version__)"
# Host/local-sandbox path only:
python3 -c "import pandas, numpy, openpyxl; print(pandas.__version__, numpy.__version__, openpyxl.__version__)"
grep -n -A8 '^sandbox:' runtime/config.yaml
grep -E '^IDEER_SANDBOX(_NETWORK_PROXY)?_IMAGE=' env.intranet
```
If the image/container reports `ModuleNotFoundError`, it is an old image
retagged by an incremental bundle (or the wrong tag): load the full bundle
(`docker load -i ideer-images-<version>.tar`) and run
`./deploy-intranet.sh prepare` (or `restart`) so `sandbox.image` and
`IDEER_SANDBOX_IMAGE` point to the new custom image. On the host/local path,
rerun `prepare` with the pinned wheels (host Python must be >=3.10); an
existing pandas 3.x is downgraded by the exact pins. On PEP 668
externally-managed host Pythons, `pip install` fails with a warning only (the
script does not add `--break-system-packages`); the default AIO path is
unaffected.

### Rollback the sandbox image

Reload the previous full bundle (`docker load -i ideer-images-<old-version>.tar`)
and restart with the old deploy script: `./deploy-intranet.sh --version <old-version> restart`.
The previous `ideer-sandbox:<old-version>` tag is kept locally because
`prune-old` never removes `ideer-sandbox:*` tags. Manually changing
`sandbox.image` to an old `ideer-sandbox:<old>` tag is switched back to the
current tag by a later `prepare`/`restart` using the new deploy script; to pin
an old image, use the old bundle/script or a non-`ideer-sandbox` local custom
image name.

### Full reset

To completely start over:
```bash
./deploy-intranet.sh stop
rm -rf runtime/ source/ env.intranet
./deploy-intranet.sh up
```

### Stuck containers

If containers are stuck and won't stop:
```bash
docker compose -p ideer down --remove-orphans
docker system prune -f
./deploy-intranet.sh up
```

## Architecture

The intranet deployment runs five containers:

- **nginx** -- Reverse proxy on the configured port (default 2026)
- **frontend** -- Next.js application on port 3000 (internal)
- **gateway** -- Python backend API on port 8001 (internal)
- **workflow-worker** -- Workflow execution worker, reusing the gateway image
  (internal)
- **sandbox** (on demand) -- AIO sandbox containers started by the gateway and
  workflow-worker through the host Docker socket, using the bundled
  `ideer-sandbox:<version>` image (built from `docker/sandbox/Dockerfile` with
  the pinned Python runtime dependencies such as pandas/numpy/openpyxl baked
  in). The socket is NOT mounted by default: when the runtime config selects
  the AIO sandbox provider (the `config.intranet.yaml` default),
  `deploy-intranet.sh` appends the opt-in `docker-compose.dood.yaml` overlay to
  its compose invocations; other sandbox providers never receive it.

All containers communicate over an internal Docker bridge network (`ideer`).
