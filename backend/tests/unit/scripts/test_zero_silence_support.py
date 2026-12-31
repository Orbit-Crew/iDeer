import asyncio
import json
import logging
import re

import pytest
from support.zero_silence import ErrorLogCapture, UnretrievedExceptionRecorder, compare_against_baseline, load_baseline


def _logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.handlers.clear()
    logger.propagate = False
    return logger


def test_error_capture_records_error_and_critical_but_ignores_info_and_warning() -> None:
    capture, logger = ErrorLogCapture(), _logger("zero_silence.test.capture")
    logger.addHandler(capture)
    try:
        logger.info("ok")
        logger.warning("meh")
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            logger.error("failed %s", 42, exc_info=True)
        logger.critical("fatal")
    finally:
        logger.removeHandler(capture)
    assert [(entry.logger_name, entry.message, entry.exc_info_type) for entry in capture.records] == [("zero_silence.test.capture", "failed 42", RuntimeError), ("zero_silence.test.capture", "fatal", None)]
    with pytest.raises(AssertionError, match="failed 42"):
        capture.assert_no_errors()


def test_allowlist_prefix_and_regex_allow_only_matching_errors() -> None:
    capture = ErrorLogCapture(allowlist=["expected.noise", re.compile(r"known transient")])
    allowed, other = _logger("expected.noise.mod"), _logger("other.mod")
    for logger in (allowed, other):
        logger.addHandler(capture)
    try:
        for logger, message in [(allowed, "expected failure"), (other, "known transient hiccup"), (other, "real failure")]:
            logger.error(message)
    finally:
        for logger in (allowed, other):
            logger.removeHandler(capture)
    assert [entry.message for entry in capture.records] == ["real failure"]


@pytest.mark.anyio
async def test_unretrieved_task_exception_captured_chained_and_previous_restored() -> None:
    loop, seen = asyncio.get_running_loop(), []
    previous = lambda _loop, context: seen.append(context)  # noqa: E731
    loop.set_exception_handler(previous)
    recorder = UnretrievedExceptionRecorder(loop)

    async def boom() -> None:
        raise ValueError("unretrieved boom")

    task = loop.create_task(boom())
    del task
    await recorder.collect_pending()
    assert [entry.exception_type for entry in recorder.records] == [ValueError]
    assert seen and seen[0].get("exception") is not None  # previous handler chained
    loop.set_exception_handler(lambda _loop, context: None)  # manual replacement must not leak
    recorder.stop()
    assert loop.get_exception_handler() is previous


@pytest.mark.parametrize(("nodeid", "count", "baseline", "violations"), [("a::t", 2, {"a::t": 2}, 0), ("a::t", 1, {"a::t": 2}, 0), ("a::t", 0, {}, 0), ("new::t", 1, {}, 1), ("a::t", 3, {"a::t": 2}, 1)])
def test_compare_against_baseline_is_ratchet_only(nodeid: str, count: int, baseline: dict, violations: int) -> None:
    original = dict(baseline)
    assert len(compare_against_baseline(nodeid, count, baseline)) == violations
    assert baseline == original  # never auto-relaxes


def test_load_baseline_reads_nodeid_counts(tmp_path) -> None:
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"a::t": 2, "b::t": 0}), encoding="utf-8")
    assert load_baseline(path) == {"a::t": 2, "b::t": 0}
