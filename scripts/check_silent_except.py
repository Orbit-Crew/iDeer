#!/usr/bin/env python3
"""Incremental silent-exception check (AST, no global ruff change).

``--files`` checks whole files; ``--diff BASE...HEAD`` only added lines of ``git diff --unified=0``.
Flags bare ``except:`` (E722), ``except ...: pass`` (S110), broad ``except Exception:``
without raise/logging (BLE001, on by default; ``--no-check-broad`` disables).
``# noqa[: CODE]`` on the ``except`` line exempts it. Exit 0=clean, 1=findings, 2=operational error.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

EXIT_OK, EXIT_FINDINGS, EXIT_OPERATIONAL = 0, 1, 2
_LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
_NOQA_RE = re.compile(r"#\s*noqa\b(?::\s*([A-Za-z0-9_]+(?:\s*,\s*[A-Za-z0-9_]+)*))?", re.IGNORECASE)
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _exempt(lines: Sequence[str], lineno: int, code: str) -> bool:
    match = _NOQA_RE.search(lines[lineno - 1]) if 1 <= lineno <= len(lines) else None
    return match is not None and (match.group(1) is None or code.upper() in {c.strip().upper() for c in match.group(1).split(",")})


def _has_raise_or_log(body: Sequence[ast.stmt]) -> bool:
    stack: list[ast.AST] = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Raise) or (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _LOG_METHODS):
            return True
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))
    return False


def check_source(source: str, check_broad: bool = True) -> list[tuple[int, str, str]]:
    lines = source.splitlines()
    findings: list[tuple[int, str, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if node.type is None:
            code, message = "E722", "bare 'except:' catches BaseException"
        elif len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            code, message = "S110", "'except' block with only 'pass' swallows the exception"
        elif check_broad and isinstance(node.type, ast.Name) and node.type.id == "Exception" and not _has_raise_or_log(node.body):
            code, message = "BLE001", "'except Exception' without raise or logging"
        else:
            continue
        if not _exempt(lines, node.lineno, code):
            findings.append((node.lineno, code, message))
    return sorted(findings)


def _added_lines(diff_text: str) -> dict[str, set[int]]:
    added: dict[str, set[int]] = {}
    current: str | None = None
    new_line: int | None = None
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            current, new_line = (raw.rsplit(" b/", 1)[-1].strip('"') if " b/" in raw else None), None
        elif (hunk := _HUNK_RE.match(raw)) and current:
            new_line = int(hunk.group(1))
        elif new_line is not None and current and raw.startswith("+") and not raw.startswith("+++"):
            added.setdefault(current, set()).add(new_line)
            new_line += 1
        elif new_line is not None and raw.startswith(" "):
            new_line += 1
    return added


def _run_git(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _check_text(text: str, label: str, check_broad: bool, only: set[int] | None) -> int:
    try:
        kept = [f for f in check_source(text, check_broad) if only is None or f[0] in only]
    except SyntaxError as exc:
        print(f"check_silent_except: cannot parse {label}: {exc}", file=sys.stderr)
        return EXIT_OPERATIONAL
    for lineno, code, message in kept:
        print(f"{label}:{lineno}: [{code}] {message}")
    return EXIT_FINDINGS if kept else EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", action="append", nargs="+", default=[], metavar="FILE", help="Python file(s) to check fully (repeatable)")
    parser.add_argument("--diff", metavar="BASE...HEAD", help="only check added lines of git diff --unified=0 BASE...HEAD")
    parser.add_argument("--no-check-broad", dest="check_broad", action="store_false", help="disable BLE001 broad-except check (on by default)")
    args = parser.parse_args(argv)
    files = [f for group in args.files for f in group]
    if not files and not args.diff:
        parser.error("give --files or --diff")
    if files:
        status = EXIT_OK
        for path in files:
            if Path(path).suffix != ".py":
                continue
            try:
                status = max(status, _check_text(Path(path).read_text(encoding="utf-8", errors="replace"), path, args.check_broad, None))
            except OSError as exc:
                print(f"check_silent_except: cannot read {path}: {exc}", file=sys.stderr)
                return EXIT_OPERATIONAL
        return status
    base, _, head = args.diff.partition("...") if "..." in args.diff else args.diff.partition("..")
    result = _run_git(["diff", "--unified=0", "--no-color", f"{base}...{head or 'HEAD'}"])
    if result.returncode != 0:
        print(f"check_silent_except: git diff failed: {result.stderr.strip()}", file=sys.stderr)
        return EXIT_OPERATIONAL
    status = EXIT_OK
    for path, only in sorted((p, o) for p, o in _added_lines(result.stdout).items() if p.endswith(".py")):
        text = Path(path).read_text(encoding="utf-8", errors="replace") if Path(path).is_file() else _run_git(["show", f"{head or 'HEAD'}:{path}"]).stdout
        status = max(status, _check_text(text, path, args.check_broad, only))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
