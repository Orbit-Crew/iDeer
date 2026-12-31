"""Offline-container verification for the bundled ideer-sandbox image (#260).

The verifier is exercised through a fake ``docker`` executable on PATH so
the tests never need a real (multi-GB) sandbox image. The fake simulates
the probe running inside ``--network=none`` and reports canned CHECK lines.
"""

from __future__ import annotations

import base64
import importlib.util
import os
import shutil
import stat
import struct
import subprocess
import sys
from pathlib import Path

import pytest

_ELF_B64 = (
    "f0VMRgIBAQAAAAAAAAAAAAIAPgABAAAAeABAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAEAAOAABAAAAAAAAAAEAAAAFAAAAAAAAAAAAAAAAAEAAAAAAAAAAQAAAAAAArAAAAAAAAACsAAAAAAAAAAAQAAAAAAAASMfAAQAAAEjHxwEAAABIx8amAEAASMfCBgAAAA8FSMfAPAAAAEjHxwAAAAAPBTEuMC4wCg=="
)
_ELF_NODE_B64 = (
    "f0VMRgIBAQAAAAAAAAAAAAIAPgABAAAAeABAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAEAAOAABAAAAAAAAAAEAAAAFAAAAAAAAAAAAAAAAAEAAAAAAAAAAQAAAAAAArgAAAAAAAACuAAAAAAAAAAAQAAAAAAAASMfAAQAAAEjHxwEAAABIx8amAEAASMfCCAAAAA8FSMfAPAAAAEjHxwAAAAAPBXYyMi4wLjAK"
)
_OCR_WRITE_STATE = (
    "if (process.env.OCR_NO_UPDATE !== '1') { const { mkdirSync, writeFileSync } = require('fs'); const { join } = require('path');"
    " const dir = join(process.env.HOME, '.opencodereview'); mkdirSync(dir, { recursive: true }); writeFileSync(join(dir, 'last-update-check'), 'x'); }\n"
)
_STUB_TEMPLATE = r"""
import importlib.abc, importlib.machinery, sys, types
_ALLOWED = __ALLOWED__
_MISSING = __MISSING__
class _StubLoader(importlib.abc.Loader):
    def create_module(self, spec): return types.ModuleType(spec.name)
    def exec_module(self, module): pass
class _StubFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if _MISSING is not None and fullname == _MISSING:
            raise ModuleNotFoundError(f'No module named {fullname!r}', name=fullname)
        if fullname in _ALLOWED:
            return importlib.machinery.ModuleSpec(fullname, _StubLoader(), is_package=False)
        return None
sys.meta_path.insert(0, _StubFinder())
"""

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


def _make_elf(path: Path, value: int | bytes = 62, *, runnable: bool = False, node: bool = False) -> None:
    """Write an ELF fixture: raw header, or a runnable static ELF if asked."""
    if isinstance(value, bytes):
        path.write_bytes(value)
    elif runnable and value == 62:
        path.write_bytes(base64.b64decode(_ELF_NODE_B64 if node else _ELF_B64))
    else:
        path.write_bytes(b"\x7fELF" + bytes([2, 1, 1, 0, 0]) + b"\0" * 7 + struct.pack("<HH", 2, value))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _run_probe(
    tmp_path: Path,
    *,
    elfs: dict[str, int | bytes] | None = None,
    missing_import: str | None = None,
    ocr_env: str | None = "1",
    ocr_writes_state: bool = False,
    soffice_targets: tuple[str, ...] = ("oosplash", "soffice.bin"),
) -> subprocess.CompletedProcess[str]:
    elfs = dict(elfs or {})
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True)
    for name in ("pdftoppm", "pandoc", "qpdf", "node"):
        _make_elf(fake_bin / name, elfs.get(name, 62), runnable=elfs.get(name, 62) == 62, node=name == "node")
    pkg_root = tmp_path / "pkg"
    (pkg_root / "bin").mkdir(parents=True)
    real_node = shutil.which("node")
    assert real_node, "node is required to exercise the ocr wrapper fixture"
    write_state = _OCR_WRITE_STATE if ocr_writes_state else ""
    _write_executable(
        pkg_root / "bin" / "ocr.js",
        f"#!{real_node}\n{write_state}console.log('ocr 1.15.6');\n",
    )
    os.symlink(pkg_root / "bin" / "ocr.js", fake_bin / "ocr")
    native_dir = pkg_root / "node_modules" / "@alibaba-group" / "ocr-linux-x64" / "bin"
    native_dir.mkdir(parents=True)
    _make_elf(native_dir / "opencodereview", elfs.get("ocr", 62))
    program_dir = tmp_path / "libreoffice" / "program"
    program_dir.mkdir(parents=True)
    _write_executable(program_dir / "soffice", '#!/bin/sh\necho "LibreOffice 24.2.0"\n')
    os.symlink(program_dir / "soffice", fake_bin / "soffice")
    for target in soffice_targets or ("unrelated",):
        _make_elf(program_dir / target, elfs.get(target, 62))
    allowed = tuple(name for name in EXPECTED_IMPORTS if name != missing_import)
    stub = _STUB_TEMPLATE.replace("__ALLOWED__", repr(allowed)).replace("__MISSING__", repr(missing_import))
    spec = importlib.util.spec_from_file_location("verify_sandbox_offline_under_test", VERIFY_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tmp_home = tmp_path / "home"
    tmp_home.mkdir()
    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HOME": str(tmp_home)}
    if ocr_env == "1":
        env["OCR_NO_UPDATE"] = "1"
    else:
        env.pop("OCR_NO_UPDATE", None)
    return subprocess.run(
        [sys.executable, "-I", "-c", stub + module.build_probe()],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_probe_passes_with_valid_x86_64_fixtures(tmp_path: Path) -> None:
    proc = _run_probe(tmp_path)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "SANDBOX_OFFLINE_VERIFY_OK" in proc.stdout
    checks = [line for line in proc.stdout.splitlines() if line.startswith("CHECK ")]
    assert checks and all(" OK" in line and " FAIL" not in line for line in checks), proc.stdout


def _assert_probe_fails(tmp_path: Path, expected: str, **kwargs: object) -> subprocess.CompletedProcess[str]:
    proc = _run_probe(tmp_path, **kwargs)
    assert proc.returncode == 1, proc.stderr + proc.stdout
    assert expected in proc.stdout
    assert "IndexError" not in proc.stdout + proc.stderr
    return proc


def test_probe_fails_on_aarch64_elf(tmp_path: Path) -> None:
    proc = _assert_probe_fails(tmp_path, "CHECK elf:qpdf FAIL", elfs={"qpdf": 183})
    assert "machine=183" in proc.stdout


def test_probe_fails_cleanly_on_truncated_elf(tmp_path: Path) -> None:
    _assert_probe_fails(tmp_path, "CHECK elf:qpdf FAIL truncated ELF header", elfs={"qpdf": b"\x7fELF\x02"})


def test_probe_fails_on_ocr_wrapper_with_wrong_arch_native_binary(tmp_path: Path) -> None:
    _assert_probe_fails(tmp_path, "CHECK elf:ocr FAIL", elfs={"ocr": 183})


def test_probe_fails_when_ocr_no_update_unset(tmp_path: Path) -> None:
    _assert_probe_fails(tmp_path, "CHECK cli:ocr FAIL", ocr_env=None, ocr_writes_state=True)


def test_probe_fails_on_soffice_wrapper_next_to_unrelated_x86_64_binary(tmp_path: Path) -> None:
    _assert_probe_fails(tmp_path, "CHECK elf:soffice FAIL", soffice_targets=())


def test_probe_fails_when_soffice_bin_is_wrong_arch(tmp_path: Path) -> None:
    _assert_probe_fails(tmp_path, "CHECK elf:soffice FAIL", elfs={"soffice.bin": 183})


def test_probe_fails_when_python_module_is_missing(tmp_path: Path) -> None:
    _assert_probe_fails(tmp_path, "CHECK import:docx FAIL ModuleNotFoundError", missing_import="docx")
