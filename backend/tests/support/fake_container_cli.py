"""Shared stateful fake ``docker`` and Apple ``container`` CLIs for script tests.

Tests that exercise ``scripts/docker.sh``, ``scripts/serve.sh``, or
``scripts/cleanup-containers.sh`` must prepend the returned ``bin_dir`` to
``PATH`` (and set it inside non-login ``bash -c`` scripts) so cleanup logic
can never reach the shared host Docker daemon or Apple Container CLI.
"""

from __future__ import annotations

import json
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class FakeContainerCLIs:
    bin_dir: Path
    docker_log: Path
    container_log: Path
    docker_state: Path
    apple_state: Path


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def install_fake_container_clis(
    root: Path,
    *,
    docker_containers: list[dict[str, Any]] | None = None,
    apple_containers: list[dict[str, Any]] | None = None,
    record_container_calls: bool = False,
) -> FakeContainerCLIs:
    """Install stateful fake ``docker`` and ``container`` binaries under ``root / 'fake-bin'``."""
    bin_dir = root / "fake-bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    docker_log = root / "docker-calls.log"
    container_log = root / "container-calls.log"
    docker_state = root / "docker-containers.json"
    apple_state = root / "apple-containers.json"
    docker_state.write_text(json.dumps(docker_containers or []), encoding="utf-8")
    apple_state.write_text(json.dumps(apple_containers or []), encoding="utf-8")

    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env python3
import json
import re
import sys
from pathlib import Path

args = sys.argv[1:]
with Path({str(docker_log)!r}).open("a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")

if args and args[0] == "ps":
    quiet = "-q" in args
    name_filters = []
    label_filters = []
    i = 1
    while i < len(args):
        if args[i] == "--filter" and i + 1 < len(args):
            flt = args[i + 1]
            if flt.startswith("name="):
                name_filters.append(flt[len("name="):])
            elif flt.startswith("label="):
                label_filters.append(flt[len("label="):])
            i += 2
            continue
        i += 1
    containers = json.loads(Path({str(docker_state)!r}).read_text(encoding="utf-8"))
    for c in containers:
        if any(not re.search(pat, c["name"]) for pat in name_filters):
            continue
        labels = c.get("labels", {{}})
        ok = True
        for lf in label_filters:
            key, sep, val = lf.partition("=")
            if not sep:
                ok = key in labels
            else:
                ok = key in labels and str(labels.get(key, "")) == val
            if not ok:
                break
        if not ok:
            continue
        if quiet:
            print(c["id"])
        else:
            print(f"{{c['id']}}\\t{{c['name']}}\\tUp")
    sys.exit(0)

sys.exit(0)
""",
    )

    _write_executable(
        bin_dir / "container",
        f"""#!/usr/bin/env python3
import sys
from pathlib import Path

args = sys.argv[1:]
if args and args[0] == "list":
    sys.stdout.write(Path({str(apple_state)!r}).read_text(encoding="utf-8") + "\\n")
    sys.exit(0)
if {record_container_calls!r}:
    with Path({str(container_log)!r}).open("a", encoding="utf-8") as log:
        log.write(" ".join(args) + "\\n")
sys.exit(0)
""",
    )

    return FakeContainerCLIs(
        bin_dir=bin_dir,
        docker_log=docker_log,
        container_log=container_log,
        docker_state=docker_state,
        apple_state=apple_state,
    )
