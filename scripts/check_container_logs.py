#!/usr/bin/env python3
"""Scan container logs for undeclared problems (post-E2E log gate).

Prints ``path:line: [category] <line>`` per finding. Exit 0 = clean,
1 = undeclared problems, 2 = operational error (missing/unreadable input,
invalid ``--sinkhole-pattern``). Categories, in check order: ``traceback``
(``Traceback (most recent call last):``), ``unretrieved`` (``Task exception
was never retrieved``), ``ERROR``/``CRITICAL`` (word boundary), and
``sinkhole`` (DNS sinkhole external-query marker).

``--allowlist FILE``: one entry per line; blank lines and ``#`` comments
ignored. Entries are tried as regexes (``search``) and fall back to plain
substrings when they do not compile. ``--sinkhole-pattern REGEX`` (repeatable)
replaces the built-in defaults when given.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

EXIT_OK, EXIT_FINDINGS, EXIT_OPERATIONAL = 0, 1, 2

DEFAULT_SINKHOLE_PATTERNS: tuple[str, ...] = (
    r"(?i)\bsinkhole\b",
    r"(?i)external[-_ ]dns[-_ ]quer(?:y|ies)",
    r"(?i)external[-_ ]dns",
    r"(?i)\bdns\b[^:]{0,40}\b(blocked|denied)\b",
)
_LEVEL_RE = re.compile(r"\b(ERROR|CRITICAL)\b")


def _category(line: str, sinkhole: Sequence[re.Pattern[str]]) -> str | None:
    if "Traceback (most recent call last):" in line:
        return "traceback"
    if "Task exception was never retrieved" in line:
        return "unretrieved"
    if (level := _LEVEL_RE.search(line)) is not None:
        return level.group(1)
    return "sinkhole" if any(p.search(line) for p in sinkhole) else None


def _load_allowlist(path: Path) -> list[re.Pattern[str] | str]:
    entries: list[re.Pattern[str] | str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        try:
            entries.append(re.compile(entry))
        except re.error:  # plain substring entry
            entries.append(entry)
    return entries


def _exempt(line: str, allowlist: Sequence[re.Pattern[str] | str]) -> bool:
    return any(
        e.search(line) if isinstance(e, re.Pattern) else e in line for e in allowlist
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", help="log file(s) to scan")
    parser.add_argument("--allowlist", action="append", default=[], metavar="FILE",
                        help="regex/substring exemptions, one per line (repeatable)")
    parser.add_argument("--sinkhole-pattern", action="append", default=[], metavar="REGEX",
                        help="sinkhole marker regex; replaces defaults (repeatable)")
    args = parser.parse_args(argv)

    try:
        sinkhole = [re.compile(p) for p in args.sinkhole_pattern or DEFAULT_SINKHOLE_PATTERNS]
    except re.error as exc:
        print(f"check_container_logs: invalid sinkhole pattern: {exc}", file=sys.stderr)
        return EXIT_OPERATIONAL

    allowlist: list[re.Pattern[str] | str] = []
    for allowlist_path in args.allowlist:
        try:
            allowlist.extend(_load_allowlist(Path(allowlist_path)))
        except OSError as exc:
            print(f"cannot read allowlist {allowlist_path}: {exc}", file=sys.stderr)
            return EXIT_OPERATIONAL

    findings = 0
    for log_arg in args.logs:
        try:
            lines = Path(log_arg).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            print(f"cannot read log {log_arg}: {exc}", file=sys.stderr)
            return EXIT_OPERATIONAL
        for number, line in enumerate(lines, start=1):
            if (category := _category(line, sinkhole)) and not _exempt(line, allowlist):
                findings += 1
                print(f"{log_arg}:{number}: [{category}] {line.strip()}")
    if findings:
        print(f"check_container_logs: {findings} undeclared problem(s)", file=sys.stderr)
        return EXIT_FINDINGS
    print(f"check_container_logs: clean ({len(args.logs)} file(s))", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
