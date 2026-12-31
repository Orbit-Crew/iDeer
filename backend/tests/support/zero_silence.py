"""Runtime Zero-Silence Guard helpers (M1-04a skeleton, no conftest wiring yet)."""

from __future__ import annotations

import asyncio
import gc
import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CapturedLogRecord:
    logger_name: str
    levelname: str
    message: str
    exc_info_type: type[BaseException] | None = None


@dataclass(frozen=True)
class UnretrievedExceptionRecord:
    message: str
    exception: BaseException | None = None
    context: dict[str, Any] | None = None

    exception_type = property(lambda self: type(self.exception) if self.exception is not None else None)


class ErrorLogCapture(logging.Handler):
    def __init__(self, allowlist: Iterable[str | re.Pattern[str]] | None = None, *, allow_prefixes: Iterable[str] | None = None, allow_patterns: Iterable[str | re.Pattern[str]] | None = None) -> None:
        super().__init__(level=logging.ERROR)
        self.allow_prefixes = tuple(entry for entry in allowlist or () if isinstance(entry, str)) + tuple(allow_prefixes or ())
        self.allow_patterns = tuple(entry if isinstance(entry, re.Pattern) else re.compile(entry) for entry in allowlist or () if not isinstance(entry, str)) + tuple(
            entry if isinstance(entry, re.Pattern) else re.compile(entry) for entry in allow_patterns or ()
        )
        self.records: list[CapturedLogRecord] = []

    def _is_allowed(self, logger_name: str, message: str) -> bool:
        return any(logger_name == prefix or logger_name.startswith(prefix.rstrip(".") + ".") or message.startswith(prefix) for prefix in self.allow_prefixes) or any(
            pattern.search(logger_name) or pattern.search(message) for pattern in self.allow_patterns
        )

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno < logging.ERROR or self._is_allowed(record.name, record.getMessage()):
            return
        self.records.append(CapturedLogRecord(record.name, record.levelname, record.getMessage(), record.exc_info[0] if record.exc_info else None))

    def assert_no_errors(self) -> None:
        if self.records:
            raise AssertionError("Unallowed ERROR/CRITICAL log records:\n" + "\n".join(f"  {entry.levelname} {entry.logger_name}: {entry.message}" for entry in self.records))


class UnretrievedExceptionRecorder:
    def __init__(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self.records: list[UnretrievedExceptionRecord] = []
        self._loop, self._previous, self._installed = None, None, False
        if loop is not None:
            self.install(loop)

    def install(self, loop: asyncio.AbstractEventLoop) -> UnretrievedExceptionRecorder:
        if self._installed:
            self.stop()
        self._loop, self._previous, self._installed = loop, loop.get_exception_handler(), True
        loop.set_exception_handler(self._handle)
        return self

    def _handle(self, loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        self.records.append(UnretrievedExceptionRecord(str(context.get("message", "")), context.get("exception") if isinstance(context.get("exception"), BaseException) else None, dict(context)))
        if self._previous is not None:
            self._previous(loop, context)

    async def collect_pending(self) -> list[UnretrievedExceptionRecord]:
        for _ in range(5):
            gc.collect()
            await asyncio.sleep(0)
        gc.collect()
        return self.records

    def stop(self) -> UnretrievedExceptionRecorder:
        if not self._installed or self._loop is None:
            return self
        gc.collect()
        self._loop.set_exception_handler(self._previous)
        self._loop, self._previous, self._installed = None, None, False
        return self


def load_baseline(path: str | Path) -> dict[str, int]:
    """Load a ``{nodeid: allowed_count}`` baseline (also accepts ``{"counts": ...}``)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("counts"), dict):
        data = data["counts"]
    if not isinstance(data, dict):
        raise ValueError("zero_silence baseline must be a JSON object")
    baseline: dict[str, int] = {}
    for nodeid, value in data.items():
        count = value.get("count") if isinstance(value, dict) else value
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError(f"invalid baseline count for {nodeid!r}: {value!r}")
        baseline[str(nodeid)] = count
    return baseline


def compare_against_baseline(nodeid: str, count: int, baseline: Mapping[str, int] | str | Path | None) -> list[str]:
    """Ratchet-only: new nodeids/increases violate; equal/lower (incl. 0) pass; baseline never mutated or auto-relaxed."""
    if count < 0:
        raise ValueError("count must not be negative")
    if isinstance(baseline, (str, Path)):
        baseline = load_baseline(baseline)
    allowed = (baseline or {}).get(nodeid)
    if count == 0:
        return []
    if allowed is None:
        return [f"{nodeid}: {count} error(s) with no baseline entry"]
    return [f"{nodeid}: {count} error(s) exceed baseline of {allowed}"] if count > allowed else []
