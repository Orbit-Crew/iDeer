"""Regression tests for the allowlist parsing in backend/tests/conftest.py."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from conftest import _error_log_allowlist, _unretrieved_exception_allowed
from support.zero_silence import UnretrievedExceptionRecord


class _FakeNode:
    def __init__(self, markers):
        self._markers = markers

    def iter_markers(self, name):
        return iter(self._markers)


def _fake_request(markers):
    return SimpleNamespace(node=_FakeNode(markers))


def test_error_log_allowlist_parses_prefixes_and_patterns() -> None:
    markers = [pytest.mark.allow_error_log("app.gateway.app", patterns=[r"Unhandled exception"]).mark]
    prefixes, patterns = _error_log_allowlist(_fake_request(markers))
    assert prefixes == ("app.gateway.app",)
    assert len(patterns) == 1


def test_error_log_allowlist_rejects_empty_string_prefix() -> None:
    markers = [pytest.mark.allow_error_log("").mark]
    with pytest.raises(ValueError, match="empty"):
        _error_log_allowlist(_fake_request(markers))
    markers = [pytest.mark.allow_error_log(prefixes=[""]).mark]
    with pytest.raises(ValueError, match="empty"):
        _error_log_allowlist(_fake_request(markers))


def test_error_log_allowlist_rejects_bare_str_kwargs() -> None:
    markers = [pytest.mark.allow_error_log(prefixes="app.gateway.app").mark]
    with pytest.raises(TypeError, match="bare str"):
        _error_log_allowlist(_fake_request(markers))
    markers = [pytest.mark.allow_error_log(patterns="Unhandled").mark]
    with pytest.raises(TypeError, match="bare str"):
        _error_log_allowlist(_fake_request(markers))


def test_unretrieved_allowed_rejects_bare_str_types() -> None:
    record = UnretrievedExceptionRecord("something failed", RuntimeError("boom"))
    markers = [pytest.mark.allow_unretrieved_task_exception(types="ValueError").mark]
    with pytest.raises(TypeError, match="bare str"):
        _unretrieved_exception_allowed(record, markers)


def test_unretrieved_allowed_rejects_empty_string_type() -> None:
    record = UnretrievedExceptionRecord("something failed", RuntimeError("boom"))
    markers = [pytest.mark.allow_unretrieved_task_exception(types=[""]).mark]
    with pytest.raises(ValueError, match="empty"):
        _unretrieved_exception_allowed(record, markers)


def test_unretrieved_allowed_does_not_match_by_single_character() -> None:
    # Regression: types="ValueError" used to be iterated per-character, so
    # 'e' in "something failed" allowed everything.
    record = UnretrievedExceptionRecord("something failed", RuntimeError("boom"))
    markers = [pytest.mark.allow_unretrieved_task_exception(types=["ValueError"]).mark]
    assert _unretrieved_exception_allowed(record, markers) is False
    markers = [pytest.mark.allow_unretrieved_task_exception(types=["RuntimeError"]).mark]
    assert _unretrieved_exception_allowed(record, markers) is True
