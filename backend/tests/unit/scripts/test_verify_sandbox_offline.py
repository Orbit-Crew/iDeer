"""Offline-container verification for the bundled ideer-sandbox image (#260).

The verifier is exercised through a fake ``docker`` executable on PATH so
the tests never need a real (multi-GB) sandbox image. The fake simulates
the probe running inside ``--network=none`` and reports canned CHECK lines.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
VERIFY_SCRIPT = REPO_ROOT / "scripts" / "verify-sandbox-offline.py"

EXPECTED_IMPORTS = (
    "pandas",
    "numpy",
    "openpyxl",
    "dateutil",
    "six",
    "pytz",
    "tzdata",
    "duckdb",
    "pptx",
    "PIL",
    "docx",
    "defusedxml",
    "lxml",
    "pypdf",
    "pdfplumber",
    "pdf2image",
    "yaml",
)
EXPECTED_CLIS = ("soffice", "pdftoppm", "pandoc", "qpdf", "ocr", "node")


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _fake_docker_bin(tmp_path: Path) -> Path:
    """Fake docker: log argv; for ``run --network=none`` emit canned probe output.

    FAKE_PROBE_MODE selects the probe outcome:
      ok          - every expected CHECK passes, exit 0
      missing     - probe exits 0 but omits ``import:docx`` (host must fail)
      wrong-arch  - probe reports an ELF architecture failure, exit 1
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    imports = " ".join(EXPECTED_IMPORTS)
    clis = " ".join(EXPECTED_CLIS)
    _write_executable(
        bin_dir / "docker",
        f"""#!{sys.executable}
import os
import sys

with open(os.environ["FAKE_DOCKER_LOG"], "a", encoding="utf-8") as handle:
    handle.write(" ".join(sys.argv[1:]).replace("\\n", " ") + "\\n")
if sys.argv[1:2] != ["run"] or "--network=none" not in sys.argv:
    sys.exit(0)
mode = os.environ.get("FAKE_PROBE_MODE", "ok")
for name in {imports!r}.split():
    if mode == "missing" and name == "docx":
        continue
    print(f"CHECK import:{{name}} OK")
for name in {clis!r}.split():
    print(f"CHECK cli:{{name}} OK 1.0.0")
    if mode == "wrong-arch" and name == "qpdf":
        print("CHECK elf:qpdf FAIL aarch64 (expected ELF64 little-endian x86-64)")
    else:
        print(f"CHECK elf:{{name}} OK x86-64")
if mode == "wrong-arch":
    sys.exit(1)
if mode == "ok":
    print("SANDBOX_OFFLINE_VERIFY_OK")
sys.exit(0)
""",
    )
    return bin_dir


def _run_verifier(tmp_path: Path, *, mode: str = "ok") -> subprocess.CompletedProcess[str]:
    bin_dir = _fake_docker_bin(tmp_path)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["FAKE_DOCKER_LOG"] = str(tmp_path / "docker-calls.log")
    env["FAKE_PROBE_MODE"] = mode
    return subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT), "--image", "ideer-sandbox:test"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_verify_script_exists() -> None:
    assert VERIFY_SCRIPT.is_file(), "scripts/verify-sandbox-offline.py is required for #260"


def test_verifier_passes_when_offline_probe_reports_all_checks(tmp_path: Path) -> None:
    proc = _run_verifier(tmp_path, mode="ok")

    assert proc.returncode == 0, proc.stderr + proc.stdout
    calls = (tmp_path / "docker-calls.log").read_text(encoding="utf-8").splitlines()
    assert len(calls) == 1, calls
    call = calls[0]
    assert call.startswith("run --rm --network=none")
    assert "--entrypoint python3" in call
    assert "ideer-sandbox:test" in call
    # The probe itself must demand the #260 imports, CLIs and x86-64 ELF headers.
    assert "docx" in call and "pdfplumber" in call and "yaml" in call
    assert "soffice" in call and "pdftoppm" in call and "ocr" in call and "node" in call
    assert "62" in call  # EM_X86_64
    assert "ELF64" in call or "\\\\x7fELF" in call


def test_verifier_fails_when_an_expected_import_check_is_missing(tmp_path: Path) -> None:
    proc = _run_verifier(tmp_path, mode="missing")

    assert proc.returncode != 0
    assert "docx" in proc.stderr + proc.stdout


def test_verifier_fails_when_a_binary_is_not_x86_64(tmp_path: Path) -> None:
    proc = _run_verifier(tmp_path, mode="wrong-arch")

    assert proc.returncode != 0
    assert "qpdf" in proc.stderr + proc.stdout


@pytest.mark.parametrize("arg", ["--image", ""])
def test_verifier_requires_an_image(tmp_path: Path, arg: str) -> None:
    proc = subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT), *([arg] if arg else [])],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
