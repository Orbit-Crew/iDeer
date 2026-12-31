"""Runtime Zero-Silence Guard helpers (M1-04a/M1-04b, wired in ``tests/conftest.py``)."""

from __future__ import annotations

import asyncio
import gc
import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pytest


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


def validate_allowlist_entries(value: Iterable[Any] | None, *, name: str) -> tuple[Any, ...]:
    """Return *value* as a tuple, rejecting a bare ``str`` as the iterable.

    A bare string would otherwise be iterated character by character
    (``"foo"`` -> ``('f', 'o', 'o')``), silently widening or narrowing the
    allowlist.
    """
    if value is None:
        return ()
    if isinstance(value, str):
        raise TypeError(f"{name} must be an iterable of entries, not a bare str; pass ({value!r},) or a list")
    return tuple(value)


def reject_empty_allowlist_entries(entries: Iterable[Any], *, name: str) -> None:
    for entry in entries:
        if isinstance(entry, str) and entry == "":
            raise ValueError(f"{name} must not contain empty strings; an empty prefix or pattern would allow every error")
        if isinstance(entry, re.Pattern) and entry.pattern == "":
            raise ValueError(f"{name} must not contain empty patterns; an empty pattern would allow every error")


def _compile_pattern(entry: Any, *, name: str) -> re.Pattern[str]:
    if isinstance(entry, re.Pattern):
        return entry
    if isinstance(entry, str):
        return re.compile(entry)
    raise TypeError(f"{name} entries must be str or re.Pattern, not {type(entry).__name__}")


class ErrorLogCapture(logging.Handler):
    def __init__(self, allowlist: Iterable[str | re.Pattern[str]] | None = None, *, allow_prefixes: Iterable[str] | None = None, allow_patterns: Iterable[str | re.Pattern[str]] | None = None) -> None:
        super().__init__(level=logging.ERROR)
        allowlist_entries = validate_allowlist_entries(allowlist, name="allowlist")
        prefix_entries = validate_allowlist_entries(allow_prefixes, name="allow_prefixes")
        pattern_entries = validate_allowlist_entries(allow_patterns, name="allow_patterns")
        reject_empty_allowlist_entries(allowlist_entries, name="allowlist")
        reject_empty_allowlist_entries(prefix_entries, name="allow_prefixes")
        reject_empty_allowlist_entries(pattern_entries, name="allow_patterns")
        if any(not isinstance(entry, str) for entry in prefix_entries):
            raise TypeError("allow_prefixes entries must be str")
        self.allow_prefixes = tuple(entry for entry in allowlist_entries if isinstance(entry, str)) + prefix_entries
        self.allow_patterns = tuple(_compile_pattern(entry, name="allowlist") for entry in allowlist_entries if not isinstance(entry, str)) + tuple(_compile_pattern(entry, name="allow_patterns") for entry in pattern_entries)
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
        else:
            loop.default_exception_handler(context)

    async def collect_pending(self) -> list[UnretrievedExceptionRecord]:
        for _ in range(5):
            gc.collect()
            await asyncio.sleep(0)
        gc.collect()
        return self.records

    def stop(self) -> UnretrievedExceptionRecorder:
        if not self._installed or self._loop is None:
            return self
        loop = self._loop
        gc.collect()
        if not loop.is_closed():
            loop.set_exception_handler(self._previous)
        self._loop, self._previous, self._installed = None, None, False
        return self


_BASELINE_ENVELOPE_SECTIONS = ("error_logs", "unretrieved_exceptions")


def load_baseline(path: str | Path, section: str | None = None) -> dict[str, int]:
    """Load a ``{nodeid: allowed_count}`` baseline.

    Accepts the committed envelope ``{"version": 1, "error_logs": {...},
    "unretrieved_exceptions": {...}}`` directly (pass ``section`` to load one
    section, otherwise both sections are merged), a ``{"counts": ...}``
    wrapper, or a flat ``{nodeid: count}`` / ``{nodeid: {"count": int}}``
    mapping.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if section is not None:
        if not isinstance(data, dict) or section not in data or not isinstance(data.get(section), dict):
            raise ValueError(f"zero_silence baseline has no section {section!r}")
        data = data[section]
    elif isinstance(data, dict) and isinstance(data.get("counts"), dict):
        data = data["counts"]
    elif isinstance(data, dict) and any(isinstance(data.get(key), dict) for key in _BASELINE_ENVELOPE_SECTIONS):
        merged: dict[str, Any] = {}
        for key in _BASELINE_ENVELOPE_SECTIONS:
            if isinstance(data.get(key), dict):
                merged.update(data[key])
        data = merged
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


def _error_log_allowlist(request: pytest.FixtureRequest) -> tuple[tuple[str, ...], tuple[re.Pattern[str], ...]]:
    prefixes: list[str] = []
    patterns: list[re.Pattern[str]] = []
    for marker in request.node.iter_markers("allow_error_log"):
        for arg in marker.args:
            if isinstance(arg, re.Pattern):
                reject_empty_allowlist_entries([arg], name="allow_error_log")
                patterns.append(arg)
            elif isinstance(arg, str):
                reject_empty_allowlist_entries([arg], name="allow_error_log")
                prefixes.append(arg)
            else:
                raise TypeError(f"allow_error_log positional args must be str or re.Pattern, not {type(arg).__name__}")
        for value in validate_allowlist_entries(marker.kwargs.get("prefixes"), name="allow_error_log prefixes"):
            if not isinstance(value, str):
                raise TypeError(f"allow_error_log prefixes must be str, not {type(value).__name__}")
            reject_empty_allowlist_entries([value], name="allow_error_log prefixes")
            prefixes.append(value)
        for value in validate_allowlist_entries(marker.kwargs.get("patterns"), name="allow_error_log patterns"):
            reject_empty_allowlist_entries([value], name="allow_error_log patterns")
            patterns.append(value if isinstance(value, re.Pattern) else re.compile(str(value)))
    return tuple(prefixes), tuple(patterns)


def _unretrieved_exception_allowed(record: UnretrievedExceptionRecord, markers: list[pytest.Mark]) -> bool:
    for marker in markers:
        if not marker.args and not marker.kwargs:
            return True
    type_name = type(record.exception).__name__ if record.exception is not None else ""
    allowed: list[str] = []
    patterns: list[re.Pattern[str]] = []
    for marker in markers:
        for arg in marker.args:
            if not isinstance(arg, str):
                raise TypeError(f"allow_unretrieved_task_exception args must be str, not {type(arg).__name__}")
            reject_empty_allowlist_entries([arg], name="allow_unretrieved_task_exception")
            allowed.append(arg)
        for key in ("types", "messages"):
            for value in validate_allowlist_entries(marker.kwargs.get(key), name=f"allow_unretrieved_task_exception {key}"):
                if not isinstance(value, str):
                    raise TypeError(f"allow_unretrieved_task_exception {key} must be str, not {type(value).__name__}")
                reject_empty_allowlist_entries([value], name=f"allow_unretrieved_task_exception {key}")
                allowed.append(value)
        for value in validate_allowlist_entries(marker.kwargs.get("patterns"), name="allow_unretrieved_task_exception patterns"):
            reject_empty_allowlist_entries([value], name="allow_unretrieved_task_exception patterns")
            patterns.append(value if isinstance(value, re.Pattern) else re.compile(str(value)))
    return bool(any(pattern.search(record.message) or pattern.search(type_name) for pattern in patterns) or any(name == type_name or name in record.message or name in type_name for name in allowed))
