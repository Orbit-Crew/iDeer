# Backend Dockerfile — multi-stage build
# Stage 1 (builder): compiles native Python extensions with build-essential
# Stage 2 (dev):     retains toolchain for dev containers (uv sync at startup)
# Stage 3 (runtime): clean image without compiler toolchain for production

# UV source image (override for restricted networks that cannot reach ghcr.io)
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.1

# Node.js source image (override for restricted networks that cannot reach
# docker.io or the NodeSource apt repo). Only the glibc bookworm variant is
# compatible; binaries are copied into the builder at the NodeSource layout.
# Global ARG scope: FROM-referenced args must precede the first FROM.
ARG NODE_IMAGE=node:22-bookworm-slim

FROM ${UV_IMAGE} AS uv-source
FROM ${NODE_IMAGE} AS node-source

# ── Stage 1: Builder ──────────────────────────────────────────────────────────
FROM python:3.12-slim-bookworm AS builder

ARG APT_MIRROR
ARG UV_INDEX_URL
ARG NPM_REGISTRY
ARG LARK_CLI_NPM_VERSION=1.0.65
# Optional extras to install (e.g. "postgres" for PostgreSQL support)
# Usage: docker build --build-arg UV_EXTRAS=postgres,discord ...
ARG UV_EXTRAS

# Optionally override apt mirror for restricted networks (e.g. APT_MIRROR=mirrors.aliyun.com).
# Several mirrors (and deb.debian.org itself behind some proxies) serve apt only
# over https, so setting APT_MIRROR also upgrades the scheme. Flaky proxy egress
# makes long index/pool transfers drop mid-flight, so apt and curl retries are
# raised alongside the mirror swap.
RUN if [ -n "${APT_MIRROR}" ]; then \
      sed -i -e "s|deb.debian.org|${APT_MIRROR}|g" -e "s|http://${APT_MIRROR}|https://${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources 2>/dev/null || true; \
      sed -i -e "s|deb.debian.org|${APT_MIRROR}|g" -e "s|http://${APT_MIRROR}|https://${APT_MIRROR}|g" /etc/apt/sources.list 2>/dev/null || true; \
      printf 'Acquire::Retries "8";\n' > /etc/apt/apt.conf.d/99mirror-retries; \
      printf 'Acquire::ForceIPv4 "true";\n' >> /etc/apt/apt.conf.d/99mirror-retries; \
      printf 'retry = 8\nretry-all-errors = 8\n' > /root/.curlrc; \
    fi

# Install build tools (build-essential needed for native Python extensions)
RUN apt-get update && apt-get install -y \
    curl \
    git \
    build-essential \
    gnupg \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Node.js from the node-source image so restricted networks can point
# NODE_IMAGE at any registry mirror instead of the NodeSource apt repo (which
# adds a hard curl+apt dependency on deb.nodesource.com). Binaries land at the
# NodeSource layout (/usr/bin/node, /usr/lib/node_modules) because the runtime
# stage copies those paths; npm/npx symlinks mirror that relative layout.
COPY --from=node-source /usr/local/bin/node /usr/bin/node
COPY --from=node-source /usr/local/lib/node_modules /usr/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/bin/npx \
    && node --version \
    && npm --version

# Install the official Lark/Feishu CLI used by the managed Lark integration.
RUN if [ -n "${NPM_REGISTRY}" ]; then npm config set registry "${NPM_REGISTRY}"; fi \
    && npm install -g @larksuite/cli@${LARK_CLI_NPM_VERSION} \
    && lark-cli --version

# Install uv (source image overridable via UV_IMAGE build arg)
COPY --from=uv-source /uv /uvx /usr/local/bin/

# Set working directory
WORKDIR /app

# Copy backend source code
COPY backend ./backend

# Install dependencies with cache mount
# `redis` is always installed because Docker Compose defaults the stream bridge
# to Redis (DEER_FLOW_STREAM_BRIDGE_REDIS_URL); it is an optional extra elsewhere
# so slim non-Docker installs do not pull it.
# When UV_EXTRAS is set (comma- or whitespace-separated), installs optional dependencies.
RUN --mount=type=cache,target=/root/.cache/uv \
    sh -c 'cd backend && \
    set -f; \
    extras_flags=""; \
    for extra in $(printf "%s" "$UV_EXTRAS" | tr "," " "); do \
        case "$extra" in \
            [!A-Za-z]* | *[!A-Za-z0-9_-]*) \
                echo "UV_EXTRAS entry $extra is invalid (must match [A-Za-z][A-Za-z0-9_-]*)" >&2; \
                exit 1; \
                ;; \
        esac; \
        extras_flags="$extras_flags --extra $extra"; \
    done; \
    UV_INDEX_URL=${UV_INDEX_URL:-https://pypi.org/simple} uv sync --locked --extra redis $extras_flags'

# Pre-bake tiktoken BPE encodings for offline/air-gapped runtime token counting.
# DeerMem defaults to cl100k_base; without a local cache it attempts to reach
# openaipublic.blob.core.windows.net and stalls before retrying every 600s.
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache
RUN mkdir -p "${TIKTOKEN_CACHE_DIR}" \
    && /app/backend/.venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" \
    && chmod -R a+rX "${TIKTOKEN_CACHE_DIR}"

# UTF-8 locale prevents UnicodeEncodeError on Chinese/emoji content in minimal
# containers where locale configuration may be missing and the default encoding is not UTF-8.
ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8
ENV PYTHONIOENCODING=utf-8

# ── Stage 2: Dev ──────────────────────────────────────────────────────────────
# Retains compiler toolchain from builder so startup-time `uv sync` can build
# source distributions in development containers.
FROM builder AS dev

# Install Docker CLI (for DooD: allows starting sandbox containers via host Docker socket)
COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker

EXPOSE 8001

# exec: uv must replace sh as PID 1 or `docker stop`'s SIGTERM never reaches uvicorn (#6835).
CMD ["sh", "-c", "cd backend && PYTHONPATH=. exec uv run --no-sync uvicorn app.gateway.app:app --host 0.0.0.0 --port 8001"]

# ── Stage 3: Runtime ──────────────────────────────────────────────────────────
# Clean image without build-essential — reduces size (~200 MB) and attack surface.
FROM python:3.12-slim-bookworm

ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8
ENV PYTHONIOENCODING=utf-8

# Dedicated non-root runtime identity (08-M5, issue #83). The compose files
# override it at `up` time via IDEER_UID/IDEER_GID (deploy scripts resolve the
# value and migrate the IDEER_HOME ownership); 10001 matches the image default.
# HOME moves off /root so the opt-in CLI credential overlay can target the
# non-root home, and uv/npm caches redirect to /tmp so any runtime uid —
# including ones adopted from an existing data-dir owner — can run without a
# writable home.
ARG IDEER_UID=10001
ARG IDEER_GID=10001
ENV HOME=/home/ideer \
    UV_CACHE_DIR=/tmp/uv-cache \
    NPM_CONFIG_CACHE=/tmp/npm-cache
RUN groupadd --gid "${IDEER_GID}" ideer \
    && useradd --uid "${IDEER_UID}" --gid "${IDEER_GID}" --home-dir /home/ideer --create-home --shell /usr/sbin/nologin ideer \
    && mkdir -p /app/backend/.deer-flow

# Copy Node.js runtime from builder (provides npx for MCP servers)
COPY --from=builder /usr/bin/node /usr/bin/node
COPY --from=builder /usr/lib/node_modules /usr/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/bin/npx \
    && LARK_CLI_BIN="$(node -p 'const bin=require("/usr/lib/node_modules/@larksuite/cli/package.json").bin; typeof bin === "string" ? bin : (bin["lark-cli"] || Object.values(bin)[0])')" \
    && ln -s "../lib/node_modules/@larksuite/cli/${LARK_CLI_BIN#./}" /usr/bin/lark-cli \
    && lark-cli --version

# Install Docker CLI (for DooD: allows starting sandbox containers via host Docker socket)
COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker

# Static-analysis scanners for the code toolgroup (analyze_code_evidence).
# Pinned to the Debian bookworm stable versions so scanner_status versions
# are reproducible; rebuild the image to pick them up.
# Re-declare APT_MIRROR because Stage 1's ARG goes out of scope after FROM.
# Earlier layers clean the apt lists, so this layer re-resolves the mirror:
# some hosts (e.g. mirrors.ustc.edu.cn) serve apt only over https, so when
# APT_MIRROR is set the protocol is upgraded along with the host swap.
ARG APT_MIRROR
RUN if [ -n "${APT_MIRROR}" ]; then \
      sed -i -e "s|deb.debian.org|${APT_MIRROR}|g" -e "s|http://${APT_MIRROR}|https://${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources 2>/dev/null || true; \
      sed -i -e "s|deb.debian.org|${APT_MIRROR}|g" -e "s|http://${APT_MIRROR}|https://${APT_MIRROR}|g" /etc/apt/sources.list 2>/dev/null || true; \
    fi; \
    apt-get update \
    && apt-get install -y --no-install-recommends \
        clang-tidy=1:14.0-55.7~deb12u1 \
        cppcheck=2.10-2 \
    && rm -rf /var/lib/apt/lists/*

# Pre-baked offline tiktoken cache (world-readable for any adopted runtime UID).
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache
COPY --from=builder /opt/tiktoken-cache /opt/tiktoken-cache

# Install uv (source image overridable via UV_IMAGE build arg)
COPY --from=uv-source /uv /uvx /usr/local/bin/

# Set working directory
WORKDIR /app

# Copy backend with pre-built virtualenv from builder, owned by the runtime
# identity so bytecode caches stay writable for the default user.
COPY --from=builder --chown=${IDEER_UID}:${IDEER_GID} /app/backend ./backend

# IDEER_HOME mount target: owned by the runtime identity so bare `docker run`
# (without the compose bind mount) can still create runtime data.
RUN chown "${IDEER_UID}:${IDEER_GID}" /app/backend/.deer-flow

# Expose Gateway API port.
EXPOSE 8001

# Default command (can be overridden in docker-compose)
# exec: uv must replace sh as PID 1 or `docker stop`'s SIGTERM never reaches uvicorn (#6835).
CMD ["sh", "-c", "cd backend && PYTHONPATH=. exec uv run --no-sync uvicorn app.gateway.app:app --host 0.0.0.0 --port 8001"]

USER ideer
