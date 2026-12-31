#!/usr/bin/env python3
"""Prove a built ideer-sandbox image works fully offline (#260, P0-12).

Runs a small probe inside the image with ``--network=none`` (the upstream
ENTRYPOINT is bypassed with ``--entrypoint python3``) and requires:

* every pinned offline skill Python module to import,
* every bundled CLI (``soffice``, ``pdftoppm``, ``pandoc``, ``qpdf``,
  ``ocr``, ``node``) to answer its version/help flag, and
* every bundled CLI binary to be ELF64 little-endian x86-64
  (``EM_X86_64``); a non-ELF ``ocr`` npm wrapper is accepted only when
  the native Go ``opencodereview`` binary under its package
  ``node_modules/@alibaba-group/ocr-*/bin`` is ELF64 x86-64, and a shell
  wrapper such as ``soffice`` only when both ``oosplash`` and
  ``soffice.bin`` next to it are ELF64 x86-64, and
* ``ocr`` runs with ``OCR_NO_UPDATE=1`` in an isolated ``HOME`` and must
  not create ``~/.opencodereview/last-update-check`` (no update phone-home).

Exits non-zero on any missing/failed check so the offline packager fails
fast instead of shipping a sandbox image that only appears to work.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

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

CLI_VERSION_ARGS = {
    "soffice": ("--version",),
    "pdftoppm": ("-v",),
    "pandoc": ("--version",),
    "qpdf": ("--version",),
    "ocr": ("--version",),
    "node": ("--version",),
}

SUCCESS_MARKER = "SANDBOX_OFFLINE_VERIFY_OK"


def expected_checks() -> set[str]:
    checks = {f"import:{name}" for name in EXPECTED_IMPORTS}
    checks.update(f"cli:{name}" for name in CLI_VERSION_ARGS)
    checks.update(f"elf:{name}" for name in CLI_VERSION_ARGS)
    return checks


def build_probe() -> str:
    """Probe code executed as ``python3 -c`` inside the container."""
    return (
        "import glob, importlib, os, shutil, struct, subprocess, sys, tempfile\n"
        "failures = []\n"
        "def check(kind, name, ok, detail=''):\n"
        "    print(('CHECK %s:%s %s %s' % (kind, name, 'OK' if ok else 'FAIL', detail)).rstrip())\n"
        "    if not ok:\n"
        "        failures.append(f'{kind}:{name}')\n"
        "def check_elf(file_path):\n"
        "    with open(file_path, 'rb') as fh: head = fh.read(20)\n"
        "    if head[:4] != b'\\x7fELF': return False, 'not an ELF binary'\n"
        "    if len(head) < 20: return False, f'truncated ELF header ({len(head)} bytes)'\n"
        "    machine = struct.unpack_from('<H', head, 18)[0]\n"
        "    ok = head[4] == 2 and head[5] == 1 and machine == 62\n"
        "    return ok, 'ELF64 little-endian x86-64 (EM_X86_64)' if ok else f'class={head[4]} encoding={head[5]} machine={machine}'\n"
        f"for name in {EXPECTED_IMPORTS!r}:\n"
        "    try:\n"
        "        importlib.import_module(name); check('import', name, True)\n"
        "    except Exception as exc: check('import', name, False, type(exc).__name__)\n"
        f"for name, args in {dict(CLI_VERSION_ARGS)!r}.items():\n"
        "    path = shutil.which(name)\n"
        "    if not path: check('cli', name, False, 'not found on PATH'); check('elf', name, False, 'not found on PATH'); continue\n"
        "    try:\n"
        "        if name == 'ocr':\n"
        "            with tempfile.TemporaryDirectory() as tmp_home:\n"
        "                proc = subprocess.run([path, *args], capture_output=True, text=True, timeout=60, env={**os.environ, 'HOME': tmp_home})\n"
        "                first = ((proc.stdout or proc.stderr).strip().splitlines() or [''])[0]\n"
        "                if os.environ.get('OCR_NO_UPDATE') != '1': check('cli', name, False, 'OCR_NO_UPDATE is not 1')\n"
        "                elif os.path.exists(os.path.join(tmp_home, '.opencodereview', 'last-update-check')): check('cli', name, False, 'ocr created last-update-check state')\n"
        "                else: check('cli', name, proc.returncode == 0 and bool(first), first[:120])\n"
        "        else:\n"
        "            proc = subprocess.run([path, *args], capture_output=True, text=True, timeout=60)\n"
        "            first = ((proc.stdout or proc.stderr).strip().splitlines() or [''])[0]; check('cli', name, proc.returncode == 0 and bool(first), first[:120])\n"
        "    except Exception as exc:\n"
        "        check('cli', name, False, type(exc).__name__)\n"
        "    try:\n"
        "        with open(path, 'rb') as fh: head = fh.read(20)\n"
        "        if head[:4] == b'\\x7fELF': ok, detail = check_elf(path); check('elf', name, ok, detail)\n"
        "        else:\n"
        "            with open(path, encoding='utf-8', errors='replace') as fh: shebang = fh.readline()\n"
        "            if shebang.startswith('#!') and 'node' in shebang:\n"
        "                if name != 'ocr': check('elf', name, False, 'unexpected node wrapper without native binary check')\n"
        "                else:\n"
        "                    pkg_root = os.path.dirname(os.path.dirname(os.path.realpath(path)))\n"
        "                    bins = sorted(glob.glob(os.path.join(pkg_root, 'node_modules', '@alibaba-group', 'ocr-*', 'bin', 'opencodereview')))\n"
        "                    if not bins: check('elf', name, False, 'ocr native binary (opencodereview) not found')\n"
        "                    else:\n"
        "                        bad = []\n"
        "                        for b in bins: ok, detail = check_elf(b); bad.append(f'{os.path.basename(b)}: {detail}') if not ok else None\n"
        "                        if bad: check('elf', name, False, '; '.join(bad))\n"
        "                        else: check('elf', name, True, 'ocr native binary ELF64 little-endian x86-64 (EM_X86_64)')\n"
        "            elif shebang.startswith('#!') and ('sh' in shebang or 'bash' in shebang):\n"
        "                if name != 'soffice': check('elf', name, False, 'shell wrapper without explicit ELF target mapping')\n"
        "                else:\n"
        "                    script_dir = os.path.dirname(os.path.realpath(path)) or '.'\n"
        "                    bad = []\n"
        "                    for target in ('oosplash', 'soffice.bin'):\n"
        "                        cand = os.path.join(script_dir, target)\n"
        "                        if not (os.path.isfile(cand) and os.access(cand, os.X_OK)): bad.append(f'{target} missing or not executable')\n"
        "                        else:\n"
        "                            ok, detail = check_elf(cand)\n"
        "                            if not ok: bad.append(f'{target}: {detail}')\n"
        "                    if bad: check('elf', name, False, '; '.join(bad))\n"
        "                    else: check('elf', name, True, 'soffice wrapper with oosplash and soffice.bin ELF64 little-endian x86-64 (EM_X86_64)')\n"
        "            else: check('elf', name, False, 'non-ELF, non-wrapper executable')\n"
        "    except Exception as exc:\n"
        "        check('elf', name, False, type(exc).__name__)\n"
        "if failures:\n"
        "    print('SANDBOX_OFFLINE_VERIFY_FAILED')\n"
        "    sys.exit(1)\n"
        f"print({SUCCESS_MARKER!r})\n"
    )


def verify_image(image: str, *, docker: str = "docker", timeout: int = 300) -> tuple[bool, str]:
    """Run the probe in ``image`` with no network; return (passed, output)."""
    cmd = [
        docker,
        "run",
        "--rm",
        "--network=none",
        "--entrypoint",
        "python3",
        image,
        "-c",
        build_probe(),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError:
        return False, f"docker executable not found on PATH: {docker}"
    except subprocess.TimeoutExpired:
        return (
            False,
            f"offline verification timed out after {timeout}s for image {image}",
        )
    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        return False, output
    seen: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split(maxsplit=3)
        if len(parts) >= 3 and parts[0] == "CHECK":
            seen[parts[1]] = parts[2]
    missing = sorted(expected_checks() - seen.keys())
    failed = sorted(name for name, status in seen.items() if status != "OK")
    if missing or failed or SUCCESS_MARKER not in output:
        return (
            False,
            output + f"missing checks: {', '.join(missing) or '(none)'}; " + f"failed checks: {', '.join(failed) or '(none)'}",
        )
    return True, output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="Built ideer-sandbox image tag to verify")
    parser.add_argument("--docker", default="docker", help="Docker executable (default: docker)")
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Probe timeout in seconds (default: 300)",
    )
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    passed, output = verify_image(args.image, docker=args.docker, timeout=args.timeout)
    if not passed:
        print(output, file=sys.stderr)
        print(
            f"error: offline verification failed for image {args.image}",
            file=sys.stderr,
        )
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
