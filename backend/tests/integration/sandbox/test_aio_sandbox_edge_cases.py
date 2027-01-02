"""Coverage tests for deerflow.community.aio_sandbox.aio_sandbox — targeting 98%+.

Covers all previously uncovered lines:
- Lines 45, 50-53: base_url and home_dir properties
- Lines 89-91: execute_command exception handler
- Lines 102-107: read_file method (success + error)
- Line 139: download_file max size exceeded
- Lines 168-171: list_dir exception handler
- Lines 188-190: write_file exception handler
- Lines 193-215: glob method (both branches with and without include_dirs)
- Lines 227-270: grep method (with glob, without glob, truncation)
- Lines 279-285: update_file method
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture()
def sandbox():
    """Create an AioSandbox with a mocked client."""
    with patch("deerflow.community.aio_sandbox.aio_sandbox.AioSandboxClient"):
        from deerflow.community.aio_sandbox.aio_sandbox import AioSandbox

        sb = AioSandbox(id="test-sandbox", base_url="http://localhost:8080")
        return sb


@pytest.fixture()
def sandbox_with_home():
    """Create an AioSandbox with an explicit home_dir."""
    with patch("deerflow.community.aio_sandbox.aio_sandbox.AioSandboxClient"):
        from deerflow.community.aio_sandbox.aio_sandbox import AioSandbox

        sb = AioSandbox(id="test-sandbox", base_url="http://localhost:8080", home_dir="/home/user")
        return sb


# ===========================================================================
# base_url property (line 45)
# ===========================================================================


class TestBaseUrl:
    def test_base_url_returns_value(self, sandbox):
        assert sandbox.base_url == "http://localhost:8080"

    def test_base_url_is_set_on_init(self):
        with patch("deerflow.community.aio_sandbox.aio_sandbox.AioSandboxClient"):
            from deerflow.community.aio_sandbox.aio_sandbox import AioSandbox

            sb = AioSandbox(id="test", base_url="http://example.com:9090")
            assert sb.base_url == "http://example.com:9090"


# ===========================================================================
# home_dir property (lines 48-53)
# ===========================================================================


class TestHomeDir:
    def test_home_dir_returns_cached_value(self, sandbox_with_home):
        assert sandbox_with_home.home_dir == "/home/user"

    def test_home_dir_fetches_from_sandbox_when_none(self, sandbox):
        """Lines 50-53: home_dir is None initially, fetched from sandbox."""
        mock_context = SimpleNamespace(home_dir="/root")
        sandbox._client.sandbox.get_context = MagicMock(return_value=mock_context)
        assert sandbox.home_dir == "/root"
        sandbox._client.sandbox.get_context.assert_called_once()

    def test_home_dir_cached_after_first_fetch(self, sandbox):
        """After first fetch, home_dir should be cached."""
        mock_context = SimpleNamespace(home_dir="/root")
        sandbox._client.sandbox.get_context = MagicMock(return_value=mock_context)
        _ = sandbox.home_dir
        _ = sandbox.home_dir
        # Should only be called once because _home_dir is cached
        sandbox._client.sandbox.get_context.assert_called_once()


# ===========================================================================
# execute_command exception handler (lines 89-91)
# ===========================================================================


class TestExecuteCommandException:
    def test_returns_error_string_on_exception(self, sandbox):
        """Lines 89-91: exception caught, returns error string."""
        sandbox._client.shell.exec_command = MagicMock(side_effect=ConnectionError("connection refused"))
        result = sandbox.execute_command("echo hello")
        assert result.startswith("Error:")
        assert "connection refused" in result

    def test_returns_no_output_when_data_is_none(self, sandbox):
        """When result.data is None, returns '(no output)'."""
        sandbox._client.shell.exec_command = MagicMock(return_value=SimpleNamespace(data=None))
        result = sandbox.execute_command("echo hello")
        assert result == "(no output)"

    def test_returns_no_output_when_output_is_empty(self, sandbox):
        """When result.data.output is empty, returns '(no output)'."""
        sandbox._client.shell.exec_command = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(output="")))
        result = sandbox.execute_command("echo hello")
        assert result == "(no output)"


# ===========================================================================
# read_file method (lines 93-107)
# ===========================================================================


class TestReadFile:
    def test_read_file_success(self, sandbox):
        """Lines 103-104: successful read returns content."""
        sandbox._client.file.read_file = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(content="file content")))
        result = sandbox.read_file("/mnt/user-data/workspace/test.py")
        assert result == "file content"

    def test_read_file_empty_content(self, sandbox):
        """When content is empty string."""
        sandbox._client.file.read_file = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(content="")))
        result = sandbox.read_file("/mnt/user-data/workspace/empty.txt")
        assert result == ""

    def test_read_file_data_is_none(self, sandbox):
        """Lines 104: when data is None, returns empty DecodedText."""
        from deerflow.sandbox.encoding import DecodedText

        sandbox._client.file.read_file = MagicMock(return_value=SimpleNamespace(data=None))
        result = sandbox.read_file("/mnt/user-data/workspace/missing.txt")
        assert isinstance(result, DecodedText)
        assert result == ""
        assert result.encoding_label is None

    def test_read_file_content_is_none(self, sandbox):
        """When data.content is None, returns empty DecodedText."""
        from deerflow.sandbox.encoding import DecodedText

        sandbox._client.file.read_file = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(content=None)))
        result = sandbox.read_file("/mnt/user-data/workspace/empty.txt")
        assert isinstance(result, DecodedText)
        assert result == ""
        assert result.encoding_label is None

    def test_read_file_bom_stripping_respects_start_line(self, sandbox):
        """Strip leading BOM only for full/first-line reads, never for start_line > 1."""
        sandbox._client.file.read_file = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(content="\ufeffline")))

        assert sandbox.read_file("/mnt/user-data/workspace/bom.txt") == "line"
        assert sandbox.read_file("/mnt/user-data/workspace/bom.txt", start_line=1) == "line"
        assert sandbox.read_file("/mnt/user-data/workspace/bom.txt", start_line=2) == "\ufeffline"

    def test_read_file_exception(self, sandbox):
        """Lines 105-107: unexpected OSError propagates instead of returning an error string."""
        sandbox._client.file.read_file = MagicMock(side_effect=OSError("file not found"))
        with pytest.raises(OSError, match="file not found"):
            sandbox.read_file("/nonexistent.txt")

    def test_read_file_missing_file_logs_below_error(self, sandbox, caplog):
        """A missing file is expected noise — the read-before-write gate
        probes for existence on every write — so it must not flood the log
        at ERROR. Observability stays at debug with the path attached. The
        errno-confirmed OSError is the missing-file signal; a bare
        message-text match would be too broad (see the sandbox-not-found
        and mount-not-found cases below)."""
        import errno
        import logging

        sandbox._client.file.read_file = MagicMock(side_effect=OSError(errno.ENOENT, "No such file or directory: '/nonexistent.txt'"))
        with caplog.at_level(logging.DEBUG, logger="deerflow.community.aio_sandbox.aio_sandbox"):
            with pytest.raises(FileNotFoundError):
                sandbox.read_file("/nonexistent.txt")
        assert not any(record.levelno >= logging.ERROR for record in caplog.records)
        assert any("/nonexistent.txt" in record.getMessage() for record in caplog.records)

    def test_read_file_file_not_found_logs_below_error(self, sandbox, caplog):
        """FileNotFoundError is the type-level missing-file signal and stays
        on the quiet path."""
        import logging

        sandbox._client.file.read_file = MagicMock(side_effect=FileNotFoundError(2, "No such file or directory"))
        with caplog.at_level(logging.DEBUG, logger="deerflow.community.aio_sandbox.aio_sandbox"):
            with pytest.raises(FileNotFoundError):
                sandbox.read_file("/nonexistent.txt")
        assert not any(record.levelno >= logging.ERROR for record in caplog.records)

    def test_read_file_api_error_404_logs_below_error(self, sandbox, caplog):
        """The structured API 404 for a missing file takes the same quiet
        path as the bare OSError."""
        import logging

        from agent_sandbox.core.api_error import ApiError

        sandbox._client.file.read_file = MagicMock(side_effect=ApiError(status_code=404, body={"message": "file not found"}))
        with caplog.at_level(logging.DEBUG, logger="deerflow.community.aio_sandbox.aio_sandbox"):
            with pytest.raises(FileNotFoundError):
                sandbox.read_file("/nonexistent.txt")
        assert not any(record.levelno >= logging.ERROR for record in caplog.records)

    def test_read_file_api_error_404_sandbox_not_found_still_logs_error(self, sandbox, caplog):
        """A 404 naming the sandbox, not the file, is breakage: the broad
        "not found" substring match used to silence it at debug level and
        hide a real failure."""
        import logging

        from agent_sandbox.core.api_error import ApiError

        sandbox._client.file.read_file = MagicMock(side_effect=ApiError(status_code=404, body={"message": "sandbox not found"}))
        with caplog.at_level(logging.DEBUG, logger="deerflow.community.aio_sandbox.aio_sandbox"):
            with pytest.raises(OSError, match="sandbox not found"):
                sandbox.read_file("/whatever.txt")
        assert any(record.levelno >= logging.ERROR for record in caplog.records)

    def test_read_file_api_error_404_without_file_hint_logs_error(self, sandbox, caplog):
        """An empty 404 body cannot prove the file is missing either."""
        import logging

        from agent_sandbox.core.api_error import ApiError

        sandbox._client.file.read_file = MagicMock(side_effect=ApiError(status_code=404, body={}))
        with caplog.at_level(logging.DEBUG, logger="deerflow.community.aio_sandbox.aio_sandbox"):
            with pytest.raises(OSError):
                sandbox.read_file("/whatever.txt")
        assert any(record.levelno >= logging.ERROR for record in caplog.records)

    def test_read_file_permission_error_logs_error(self, sandbox, caplog):
        """PermissionError("mount not found") must not be silenced: the old
        substring match treated any "not found" text as missing-file noise."""
        import logging

        sandbox._client.file.read_file = MagicMock(side_effect=PermissionError("mount not found"))
        with caplog.at_level(logging.DEBUG, logger="deerflow.community.aio_sandbox.aio_sandbox"):
            with pytest.raises(PermissionError):
                sandbox.read_file("/whatever.txt")
        assert any(record.levelno >= logging.ERROR for record in caplog.records)

    def test_read_file_unexpected_errors_still_log_error(self, sandbox, caplog):
        """Non-missing failures (corrupt sandbox, auth, timeouts) keep ERROR
        severity so real breakage stays visible."""
        import logging

        sandbox._client.file.read_file = MagicMock(side_effect=OSError("connection reset by peer"))
        with caplog.at_level(logging.ERROR, logger="deerflow.community.aio_sandbox.aio_sandbox"):
            with pytest.raises(OSError, match="connection reset by peer"):
                sandbox.read_file("/whatever.txt")
        assert any(record.levelno >= logging.ERROR and "connection reset by peer" in record.getMessage() for record in caplog.records)


# ===========================================================================
# download_file max size exceeded (line 139)
# ===========================================================================


class TestDownloadFileMaxSize:
    def test_raises_oserror_when_exceeding_max_size(self, sandbox):
        """Line 139: file exceeds max download size raises OSError."""
        # Create a chunk that exceeds the 100MB limit
        from deerflow.community.aio_sandbox.aio_sandbox import _MAX_DOWNLOAD_SIZE

        big_chunk = b"x" * (_MAX_DOWNLOAD_SIZE + 1)

        sandbox._client.file.download_file = MagicMock(return_value=[big_chunk])

        with pytest.raises(OSError, match="maximum download size"):
            sandbox.download_file("/mnt/user-data/outputs/huge.bin")

    def test_exactly_at_max_size_succeeds(self, sandbox):
        """File exactly at max size should succeed."""
        from deerflow.community.aio_sandbox.aio_sandbox import _MAX_DOWNLOAD_SIZE

        # Use chunks that total exactly the limit
        chunk = b"x" * _MAX_DOWNLOAD_SIZE
        sandbox._client.file.download_file = MagicMock(return_value=[chunk])

        result = sandbox.download_file("/mnt/user-data/outputs/exact.bin")
        assert len(result) == _MAX_DOWNLOAD_SIZE


# ===========================================================================
# list_dir exception handler (lines 168-171)
# ===========================================================================


class TestListDirException:
    def test_raises_oserror_on_exception(self, sandbox):
        """Upstream fail-closed evolution: a client failure raises instead of
        returning an empty listing."""
        sandbox._client.shell.exec_command = MagicMock(side_effect=RuntimeError("sandbox down"))
        with pytest.raises(OSError, match="sandbox down"):
            sandbox.list_dir("/mnt/user-data/workspace")

    def test_raises_oserror_when_output_is_empty(self, sandbox):
        """Upstream fail-closed evolution: empty stdout carries no find-status
        marker, so it is an error rather than a silent empty listing."""
        sandbox._client.shell.exec_command = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(output="")))
        with pytest.raises(OSError):
            sandbox.list_dir("/empty/dir")

    def test_raises_oserror_when_data_is_none(self, sandbox):
        """Upstream fail-closed evolution: a None payload carries no marker and
        is an error rather than a silent empty listing."""
        sandbox._client.shell.exec_command = MagicMock(return_value=SimpleNamespace(data=None))
        with pytest.raises(OSError):
            sandbox.list_dir("/test")

    def test_parses_multiline_output(self, sandbox):
        """Normal output with multiple lines is parsed correctly."""
        # The remote command terminates listings with the find-status marker.
        output = "/a/file1.py\n/a/file2.py\n/b/dir\n\n__DF_FIND_STATUS__:0\n"
        sandbox._client.shell.exec_command = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(output=output)))
        result = sandbox.list_dir("/test")
        assert "/a/file1.py" in result
        assert "/a/file2.py" in result
        assert "/b/dir" in result

    def test_filters_blank_lines(self, sandbox):
        """Blank lines are dropped; whitespace-only entries are preserved verbatim."""
        output = "/a\n\n/b\n  \n\n__DF_FIND_STATUS__:0\n"
        sandbox._client.shell.exec_command = MagicMock(return_value=SimpleNamespace(data=SimpleNamespace(output=output)))
        result = sandbox.list_dir("/test")
        assert result == ["/a", "/b", "  "]


# ===========================================================================
# write_file exception handler (lines 188-190)
# ===========================================================================


class TestWriteFileException:
    def test_raises_on_write_error(self, sandbox):
        """Lines 189-190: exception is re-raised."""
        sandbox._client.file.write_file = MagicMock(side_effect=OSError("disk full"))
        with pytest.raises(IOError, match="disk full"):
            sandbox.write_file("/mnt/user-data/workspace/test.txt", "content")

    def test_append_mode_delegates_to_native_append(self, sandbox):
        """Upstream append design: the worker delegates to the sandbox's
        server-side append instead of a client-side read-modify-write."""
        sandbox._client.file.read_file = MagicMock()
        sandbox._client.file.write_file = MagicMock()

        sandbox.write_file("/mnt/user-data/workspace/log.txt", " appended", append=True)

        # No read-back: the sandbox service owns the append.
        sandbox._client.file.read_file.assert_not_called()
        sandbox._client.file.write_file.assert_called_once_with(file="/mnt/user-data/workspace/log.txt", content=" appended", append=True)

    def test_append_mode_with_error_existing_content(self, sandbox):
        """Upstream append design: delegation happens even when a legacy
        reader would have reported an error — the read path is never used."""
        sandbox._client.file.read_file = MagicMock(return_value="Error: file not found")
        sandbox._client.file.write_file = MagicMock()

        sandbox.write_file("/mnt/user-data/workspace/log.txt", "new content", append=True)

        sandbox._client.file.write_file.assert_called_once_with(file="/mnt/user-data/workspace/log.txt", content="new content", append=True)

    def test_write_file_no_append(self, sandbox):
        """Normal write (no append) just writes content."""
        sandbox._client.file.write_file = MagicMock()

        sandbox.write_file("/mnt/user-data/workspace/test.txt", "content")

        sandbox._client.file.write_file.assert_called_once_with(file="/mnt/user-data/workspace/test.txt", content="content")


# ===========================================================================
# glob method (lines 192-215)
# ===========================================================================


class TestGlob:
    def test_glob_without_include_dirs(self, sandbox):
        """Lines 193-198: glob without include_dirs uses find_files."""
        mock_result = SimpleNamespace(data=SimpleNamespace(files=["/test/a.py", "/test/b.py", "/test/__pycache__"]))
        sandbox._client.file.find_files = MagicMock(return_value=mock_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", side_effect=lambda p, _root=None: "__pycache__" in p):
            matches, truncated = sandbox.glob("/test", "**/*.py")

        assert "/test/a.py" in matches
        assert "/test/b.py" in matches
        assert "/test/__pycache__" not in matches
        assert truncated is False

    def test_glob_without_include_dirs_truncated(self, sandbox):
        """Glob results truncated when exceeding max_results."""
        files = [f"/test/f{i}.py" for i in range(10)]
        mock_result = SimpleNamespace(data=SimpleNamespace(files=files))
        sandbox._client.file.find_files = MagicMock(return_value=mock_result)

        matches, truncated = sandbox.glob("/test", "**/*.py", max_results=3)

        assert len(matches) == 3
        assert truncated is True

    def test_glob_with_include_dirs(self, sandbox):
        """Lines 200-215: glob with include_dirs uses list_path."""
        entries = [
            SimpleNamespace(path="/test", is_directory=True),
            SimpleNamespace(path="/test/subdir", is_directory=True),
            SimpleNamespace(path="/test/file.py", is_directory=False),
            SimpleNamespace(path="/test/subdir/other.py", is_directory=False),
            SimpleNamespace(path="/test/subdir/deep", is_directory=True),
        ]
        mock_result = SimpleNamespace(data=SimpleNamespace(files=entries))
        sandbox._client.file.list_path = MagicMock(return_value=mock_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False), patch("deerflow.community.aio_sandbox.aio_sandbox.path_matches", side_effect=lambda pat, rel: rel.endswith(".py")):
            matches, truncated = sandbox.glob("/test", "**/*.py", include_dirs=True)

        # Should match file.py and subdir/other.py
        assert "/test/file.py" in matches
        assert "/test/subdir/other.py" in matches
        assert truncated is False

    def test_glob_with_include_dirs_truncated(self, sandbox):
        """Glob with include_dirs truncates at max_results."""
        entries = [SimpleNamespace(path=f"/test/f{i}.py", is_directory=False) for i in range(10)]
        mock_result = SimpleNamespace(data=SimpleNamespace(files=entries))
        sandbox._client.file.list_path = MagicMock(return_value=mock_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False), patch("deerflow.community.aio_sandbox.aio_sandbox.path_matches", return_value=True):
            matches, truncated = sandbox.glob("/test", "**/*.py", include_dirs=True, max_results=3)

        assert len(matches) == 3
        assert truncated is True

    def test_glob_with_include_dirs_root_slash(self, sandbox):
        """Lines 203-204: root_path handling when path is '/'."""
        entries = [
            SimpleNamespace(path="/file.py", is_directory=False),
        ]
        mock_result = SimpleNamespace(data=SimpleNamespace(files=entries))
        sandbox._client.file.list_path = MagicMock(return_value=mock_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False), patch("deerflow.community.aio_sandbox.aio_sandbox.path_matches", return_value=True):
            matches, truncated = sandbox.glob("/", "**/*.py", include_dirs=True)

        assert "/file.py" in matches

    def test_glob_with_include_dirs_skips_non_root_entries(self, sandbox):
        """Lines 206-208: entries outside root path are skipped."""
        entries = [
            SimpleNamespace(path="/other/file.py", is_directory=False),
            SimpleNamespace(path="/test/file.py", is_directory=False),
        ]
        mock_result = SimpleNamespace(data=SimpleNamespace(files=entries))
        sandbox._client.file.list_path = MagicMock(return_value=mock_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False), patch("deerflow.community.aio_sandbox.aio_sandbox.path_matches", return_value=True):
            matches, truncated = sandbox.glob("/test", "**/*.py", include_dirs=True)

        assert "/other/file.py" not in matches
        assert "/test/file.py" in matches

    def test_glob_find_files_returns_none(self, sandbox):
        """When find_files returns None data."""
        mock_result = SimpleNamespace(data=None)
        sandbox._client.file.find_files = MagicMock(return_value=mock_result)

        matches, truncated = sandbox.glob("/test", "**/*.py")
        assert matches == []
        assert truncated is False

    def test_glob_find_files_returns_empty_files(self, sandbox):
        """When find_files returns empty files list."""
        mock_result = SimpleNamespace(data=SimpleNamespace(files=[]))
        sandbox._client.file.find_files = MagicMock(return_value=mock_result)

        matches, truncated = sandbox.glob("/test", "**/*.py")
        assert matches == []


# ===========================================================================
# grep method (lines 217-270)
# ===========================================================================


class TestGrep:
    @staticmethod
    def _provider_match(file, line_number, line_content):
        return SimpleNamespace(file=file, line_number=line_number, line_content=line_content)

    def test_grep_with_glob_filter(self, sandbox):
        """grep with glob filter keeps only matches whose rel path matches."""
        grep_result = SimpleNamespace(
            data=SimpleNamespace(
                matches=[
                    self._provider_match("/test/a.py", 1, "hello a"),
                    self._provider_match("/test/b.md", 2, "hello b"),
                ],
                truncated=False,
            )
        )
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False):
            with patch("deerflow.community.aio_sandbox.aio_sandbox.truncate_line", side_effect=lambda x: x):
                matches, truncated = sandbox.grep("/test", "hello", glob="**/*.py")

        assert [m.path for m in matches] == ["/test/a.py"]
        assert matches[0].line_number == 1
        assert matches[0].line == "hello a"
        assert truncated is False

    def test_grep_without_glob_filter(self, sandbox):
        """grep without glob returns every provider match under the root."""
        grep_result = SimpleNamespace(
            data=SimpleNamespace(
                matches=[
                    self._provider_match("/test/a.py", 1, "found it"),
                    self._provider_match("/test/subdir/b.py", 2, "found it too"),
                ],
                truncated=False,
            )
        )
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False):
            with patch("deerflow.community.aio_sandbox.aio_sandbox.truncate_line", side_effect=lambda x: x):
                matches, truncated = sandbox.grep("/test", "found")

        assert len(matches) == 2
        assert truncated is False

    def test_grep_passes_literal_and_case_flags(self, sandbox):
        """literal/case_sensitive map to fixed_strings/case_insensitive."""
        grep_result = SimpleNamespace(data=SimpleNamespace(matches=[], truncated=False))
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        sandbox.grep("/test", "(literal)", literal=True, case_sensitive=True)

        kwargs = sandbox._client.file.grep_files.call_args.kwargs
        assert kwargs["fixed_strings"] is True
        assert kwargs["case_insensitive"] is False

    def test_grep_skips_ignored_paths(self, sandbox):
        """Ignored provider matches are skipped."""
        grep_result = SimpleNamespace(
            data=SimpleNamespace(
                matches=[
                    self._provider_match("/test/a.py", 1, "hello"),
                    self._provider_match("/test/__pycache__/c.py", 1, "hello"),
                ],
                truncated=False,
            )
        )
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", side_effect=lambda p, _root=None: "__pycache__" in p):
            matches, truncated = sandbox.grep("/test", "hello")

        assert [m.path for m in matches] == ["/test/a.py"]
        assert truncated is False

    def test_grep_truncates_at_max_results(self, sandbox):
        """Truncation when reaching max_results."""
        grep_result = SimpleNamespace(
            data=SimpleNamespace(
                matches=[self._provider_match(f"/test/f{i}.py", 1, "match") for i in range(10)],
                truncated=False,
            )
        )
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False):
            with patch("deerflow.community.aio_sandbox.aio_sandbox.truncate_line", side_effect=lambda x: x):
                matches, truncated = sandbox.grep("/test", "match", max_results=3)

        assert len(matches) == 3
        assert truncated is True

    def test_grep_literal_mode(self, sandbox):
        """Literal mode escapes the pattern before compiling."""
        grep_result = SimpleNamespace(data=SimpleNamespace(matches=[self._provider_match("/test/a.py", 1, "found (literal)")], truncated=False))
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False):
            with patch("deerflow.community.aio_sandbox.aio_sandbox.truncate_line", side_effect=lambda x: x):
                matches, truncated = sandbox.grep("/test", "(literal)", literal=True)

        assert len(matches) == 1

    def test_grep_case_sensitive(self, sandbox):
        """Case sensitive mode compiles without IGNORECASE."""
        grep_result = SimpleNamespace(data=SimpleNamespace(matches=[self._provider_match("/test/a.py", 1, "Hello")], truncated=False))
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False):
            with patch("deerflow.community.aio_sandbox.aio_sandbox.truncate_line", side_effect=lambda x: x):
                matches, truncated = sandbox.grep("/test", "Hello", case_sensitive=True)

        assert len(matches) == 1

    def test_grep_invalid_regex_raises(self, sandbox):
        """Invalid regex raises re.error."""
        with pytest.raises(re.error):
            sandbox.grep("/test", "[invalid", glob="**/*.py")

    def test_grep_search_result_data_none(self, sandbox):
        """Provider result with data None yields no matches."""
        sandbox._client.file.grep_files = MagicMock(return_value=SimpleNamespace(data=None))

        matches, truncated = sandbox.grep("/test", "pattern", glob="**/*.py")

        assert matches == []
        assert truncated is False

    def test_grep_provider_matches_empty(self, sandbox):
        """Provider result with empty matches yields no matches."""
        grep_result = SimpleNamespace(data=SimpleNamespace(matches=None, truncated=False))
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        matches, truncated = sandbox.grep("/test", "pattern", glob="**/*.py")

        assert matches == []
        assert truncated is False

    def test_grep_skips_matches_outside_root(self, sandbox):
        """Provider matches outside the requested root are skipped."""
        grep_result = SimpleNamespace(
            data=SimpleNamespace(
                matches=[
                    self._provider_match("/test/a.py", 1, "hello"),
                    self._provider_match("/elsewhere/b.py", 2, "hello"),
                ],
                truncated=False,
            )
        )
        sandbox._client.file.grep_files = MagicMock(return_value=grep_result)

        with patch("deerflow.community.aio_sandbox.aio_sandbox.should_ignore_path_under_root", return_value=False):
            with patch("deerflow.community.aio_sandbox.aio_sandbox.truncate_line", side_effect=lambda x: x):
                matches, truncated = sandbox.grep("/test", "hello")

        assert [m.path for m in matches] == ["/test/a.py"]


# ===========================================================================
# update_file method (lines 272-285)
# ===========================================================================


class TestUpdateFile:
    def test_update_file_encodes_to_base64(self, sandbox):
        """Lines 281-282: binary content encoded as base64."""
        sandbox._client.file.write_file = MagicMock()

        sandbox.update_file("/mnt/user-data/outputs/data.bin", b"\x00\x01\x02")

        import base64

        expected_b64 = base64.b64encode(b"\x00\x01\x02").decode("utf-8")
        sandbox._client.file.write_file.assert_called_once_with(
            file="/mnt/user-data/outputs/data.bin",
            content=expected_b64,
            encoding="base64",
        )

    def test_update_file_raises_on_error(self, sandbox):
        """Lines 284-285: exception is re-raised."""
        sandbox._client.file.write_file = MagicMock(side_effect=OSError("write failed"))

        with pytest.raises(IOError, match="write failed"):
            sandbox.update_file("/mnt/user-data/outputs/data.bin", b"data")


# ===========================================================================
# download_file additional edge cases
# ===========================================================================


class TestDownloadFileEdgeCases:
    def test_download_exceeds_max_with_multiple_chunks(self, sandbox):
        """Multiple chunks that together exceed the max size."""
        from deerflow.community.aio_sandbox.aio_sandbox import _MAX_DOWNLOAD_SIZE

        chunk_size = (_MAX_DOWNLOAD_SIZE // 2) + 1
        chunks = [b"x" * chunk_size, b"x" * chunk_size]

        sandbox._client.file.download_file = MagicMock(return_value=iter(chunks))

        with pytest.raises(OSError, match="maximum download size"):
            sandbox.download_file("/mnt/user-data/outputs/large.bin")

    def test_download_path_traversal_backslash(self, sandbox):
        """Path traversal with backslashes is rejected."""
        sandbox._client.file.download_file = MagicMock()

        with pytest.raises(PermissionError, match="path traversal"):
            sandbox.download_file("/mnt/user-data/..\\..\\etc\\passwd")

        sandbox._client.file.download_file.assert_not_called()

    def test_download_exactly_virtual_prefix(self, sandbox):
        """Exactly /mnt/user-data (the prefix itself) is allowed."""
        sandbox._client.file.download_file = MagicMock(return_value=[b"data"])

        result = sandbox.download_file("/mnt/user-data")
        assert result == b"data"
