"""Regression test pinning the nginx image tag in the shipped compose files.

Both compose files deployed ``image: nginx:alpine`` — a floating tag. When the
``nginx:alpine`` alias moved to the 1.31.3 alpine build (musl 1.2.6), nginx's
pid-file ``pwrite()`` started issuing the ``pwritev2(RWF_NOAPPEND)`` syscall,
which the default seccomp profile of older Docker releases (and EOL kernels
such as CentOS 7) does not allowlist. The master then dies with ``pwrite()
"/run/nginx.pid" failed (1: Operation not permitted)`` and the container
restart-loops, so ``make docker-start`` / ``make up`` never become healthy
(#7615; upstream nginx/docker-nginx#1059 — the image cannot fix this, only a
pinned pre-musl-1.2.6 build or a host upgrade helps).

This test pins the exact-tag policy so the alias (or any other floating tag)
cannot silently return.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATHS = {
    "prod": REPO_ROOT / "docker" / "docker-compose.yaml",
    "dev": REPO_ROOT / "docker" / "docker-compose-dev.yaml",
    "intranet": REPO_ROOT / "docker" / "docker-compose.intranet.yaml",
}
HELM_VALUES_PATH = REPO_ROOT / "deploy" / "helm" / "deer-flow" / "values.yaml"
INTRANET_SCRIPTS = {
    "deploy": REPO_ROOT / "scripts" / "deploy-intranet.sh",
    "check": REPO_ROOT / "scripts" / "check-intranet.sh",
    "package": REPO_ROOT / "scripts" / "package-intranet-offline.sh",
}

# An exact tag carries a full major.minor.patch; `alpine` / `latest` /
# `1.31` style tags float and can re-resolve to a broken build overnight.
EXACT_TAG = re.compile(r"^[^:]+:\d+\.\d+\.\d+(-[a-z]+)?$")


def _extract_nginx_image(compose_path: Path) -> str:
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    image = (compose.get("services") or {}).get("nginx", {}).get("image")
    assert isinstance(image, str) and image, f"{compose_path.name}: nginx service must declare an image"
    # Allow `${NGINX_IMAGE:-nginx:1.31.2-alpine}` in intranet compose.
    match = re.fullmatch(r"\$\{[^:}]+:-([^}]+)\}", image)
    return match.group(1) if match else image


def test_nginx_image_is_pinned_to_an_exact_tag() -> None:
    for name, compose_path in COMPOSE_PATHS.items():
        image = _extract_nginx_image(compose_path)
        assert EXACT_TAG.match(image), f"{name}: nginx image {image!r} must pin an exact tag — a floating tag resolved to the musl-1.2.6 alpine build whose pwritev2 syscall older Docker seccomp profiles reject (#7615)"


def test_all_compose_files_and_helm_pin_the_same_nginx_image() -> None:
    images = {name: _extract_nginx_image(compose_path) for name, compose_path in COMPOSE_PATHS.items()}
    helm_values = yaml.safe_load(HELM_VALUES_PATH.read_text(encoding="utf-8"))
    helm_nginx = helm_values["nginx"]["image"]
    helm_image = f"{helm_nginx['repository']}:{helm_nginx['tag']}"
    assert EXACT_TAG.match(helm_image), f"helm: nginx image {helm_image!r} must pin an exact tag (#7615)"
    images["helm"] = helm_image
    assert len(set(images.values())) == 1, f"prod, dev, intranet compose files and helm must pin the same nginx image: {images}"


def test_intranet_scripts_use_the_pinned_nginx_image() -> None:
    expected = _extract_nginx_image(COMPOSE_PATHS["prod"])
    for name, script_path in INTRANET_SCRIPTS.items():
        text = script_path.read_text(encoding="utf-8")
        assert expected in text, f"{name}: {script_path.name} must reference pinned {expected}"
        # Ignore comments and the explicit one-way migration guard in deploy-intranet.sh
        # that upgrades legacy `NGINX_IMAGE=nginx:alpine` entries on full bundles.
        offending_lines = [line.strip() for line in text.splitlines() if "nginx:alpine" in line and not line.lstrip().startswith("#") and not (name == "deploy" and 'elif [ "$current" = "nginx:alpine" ]; then' in line)]
        assert offending_lines == [], f"{name}: {script_path.name} still references floating nginx:alpine: {offending_lines}"
