"""Contract: nginx preserves upstream X-Forwarded-Proto on every proxy location (SPEC-H7)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
CONFIGS = (
    REPO_ROOT / "docker/nginx/nginx.conf",
    REPO_ROOT / "docker/nginx/nginx.local.conf",
)


def _proxy_location_blocks(config: str) -> list[tuple[str, str]]:
    """Return ``(header, body)`` for every ``location`` block that contains ``proxy_pass``."""
    blocks: list[tuple[str, str]] = []
    for match in re.finditer(r"(?m)^\s*(location\s+[^{]+)\{", config):
        header = match.group(1).strip()
        depth = 1
        cursor = match.end()
        while cursor < len(config) and depth > 0:
            char = config[cursor]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            cursor += 1
        assert depth == 0, f"unclosed braces in {header}"
        body = config[match.end() : cursor - 1]
        if re.search(r"\bproxy_pass\b", body):
            blocks.append((header, body))
    return blocks


@pytest.mark.parametrize("config_path", CONFIGS, ids=lambda path: path.name)
def test_nginx_defines_forwarded_proto_map_with_scheme_fallback(config_path: Path) -> None:
    config = config_path.read_text(encoding="utf-8")
    map_match = re.search(
        r"map\s+\$http_x_forwarded_proto\s+\$forwarded_proto\s*\{([^}]*)\}",
        config,
    )
    assert map_match is not None, f"{config_path.name} must define map $http_x_forwarded_proto $forwarded_proto"
    assert config.index("http {") < map_match.start(), f"{config_path.name} must define $forwarded_proto map inside http block"

    body = map_match.group(1)
    assert re.search(r"default\s+\$scheme\s*;", body), f"{config_path.name} $forwarded_proto map must fall back to $scheme"
    assert re.search(r'"~\*\^https"\s+https\s*;', body), f"{config_path.name} $forwarded_proto map must preserve https"


@pytest.mark.parametrize("config_path", CONFIGS, ids=lambda path: path.name)
def test_nginx_forwards_forwarded_proto_on_every_proxy_location(config_path: Path) -> None:
    config = config_path.read_text(encoding="utf-8")

    assert not re.search(r"proxy_set_header\s+X-Forwarded-Proto\s+\$scheme\s*;", config), f"{config_path.name} must not overwrite X-Forwarded-Proto with $scheme"

    locations = _proxy_location_blocks(config)
    assert len(locations) >= 20, f"{config_path.name}: expected >=20 proxy locations, parsed {len(locations)}"

    missing = [header for header, body in locations if not re.search(r"proxy_set_header\s+X-Forwarded-Proto\s+\$forwarded_proto\s*;", body)]
    assert not missing, f"{config_path.name} proxy locations missing X-Forwarded-Proto $forwarded_proto: {missing}"
