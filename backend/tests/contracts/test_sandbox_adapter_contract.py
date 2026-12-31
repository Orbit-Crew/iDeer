"""Cross-adapter ``Sandbox.read_file`` contract (M1-12).

Seam: the public ``Sandbox.read_file(path)`` interface only — no adapter
internals. Every case seeds raw bytes in a shared temporary tree and reads
them back through the virtual ``/mnt/user-data`` prefix, so the adapters
are compared on identical inputs.

The AIO/E2B doubles are filesystem-backed transports: they return the raw
bytes stored on disk (AIO via ``file.read_file``, E2B via ``files.read``)
and raise ``FileNotFoundError`` for absent paths. Decoding, the binary
rejection, and the missing-file exception are therefore the adapter's own
responsibility — exactly what M1-13/M1-14 must align. ``LocalSandbox``
passes now; remote cases that still return ``"Error: ..."`` strings or
``errors="replace"`` mojibake are marked ``xfail(strict=True)`` so the
train stays green until those slices land (remote cases that already
behave — plain UTF-8 and CRLF for E2B — carry no mark).

Contract pinned here:
- UTF-8, UTF-8-BOM (stripped) and GB18030 decode; the GB18030 label rides
  on ``DecodedText.encoding_label`` metadata and never enters the text.
- Full reads preserve CRLF instead of silently translating to LF.
- Binary content (NUL byte) is rejected by raising, never returned.
- A missing file raises ``FileNotFoundError``/typed ``OSError`` — never a
  returned ``"Error: ..."`` string.
"""

from __future__ import annotations

import codecs
from pathlib import Path
from types import SimpleNamespace

import pytest

from deerflow.sandbox.encoding import encoding_label_of
from deerflow.sandbox.local.local_sandbox import LocalSandbox, PathMapping

VIRTUAL_ROOT = "/mnt/user-data"
_XFAIL = pytest.mark.xfail(strict=True, reason="M1-13 / M1-14")


class _FakeAioFileApi:
    """AIO ``file`` RPC double: raw bytes from disk, FileNotFoundError if absent."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def read_file(self, *, file: str, **_kwargs):
        if file != VIRTUAL_ROOT and not file.startswith(f"{VIRTUAL_ROOT}/"):
            raise FileNotFoundError(file)
        target = self._root / file[len(VIRTUAL_ROOT) :].lstrip("/")
        return SimpleNamespace(data=SimpleNamespace(content=target.read_bytes(), file=file))


class _FakeE2BFiles:
    """E2B ``files`` double: raw bytes from disk, FileNotFoundError if absent."""

    def read(self, path: str, *, format: str | None = None) -> bytes:
        return Path(path).read_bytes()


def _build(adapter_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Construct one adapter over the same temporary tree."""
    if adapter_name == "local":
        return LocalSandbox("contract-local", [PathMapping(container_path=VIRTUAL_ROOT, local_path=str(tmp_path))])
    if adapter_name == "aio":
        import deerflow.community.aio_sandbox.aio_sandbox as aio_module

        monkeypatch.setattr(aio_module, "AioSandboxClient", lambda **_kwargs: SimpleNamespace(file=_FakeAioFileApi(tmp_path)))
        monkeypatch.setattr(aio_module, "sandbox_http_trust_env", lambda _url: True)
        return aio_module.AioSandbox("contract-aio", "http://127.0.0.1:1", home_dir=str(tmp_path))
    from deerflow.community.e2b_sandbox.e2b_sandbox import E2BSandbox

    return E2BSandbox(
        "contract-e2b",
        SimpleNamespace(files=_FakeE2BFiles(), sandbox_id="contract-fake"),
        home_dir=str(tmp_path),
    )


def _seed(tmp_path: Path, name: str, data: bytes) -> None:
    (tmp_path / name).write_bytes(data)


def _read(sandbox, name: str) -> str:
    return sandbox.read_file(f"{VIRTUAL_ROOT}/{name}")


@pytest.mark.parametrize("adapter_name", ["local", pytest.param("aio", marks=_XFAIL), "e2b"])
def test_read_file_decodes_utf8(adapter_name, tmp_path, monkeypatch):
    text = "UTF-8 中文注释：泵振动超标\nsecond line"
    _seed(tmp_path, "utf8.txt", text.encode("utf-8"))

    result = _read(_build(adapter_name, tmp_path, monkeypatch), "utf8.txt")

    assert result == text
    assert encoding_label_of(result) is None


@pytest.mark.parametrize(
    "adapter_name",
    ["local", pytest.param("aio", marks=_XFAIL), pytest.param("e2b", marks=_XFAIL)],
)
def test_read_file_strips_utf8_bom(adapter_name, tmp_path, monkeypatch):
    text = "带 BOM 的 UTF-8 日志：启动超时"
    _seed(tmp_path, "bom.txt", codecs.BOM_UTF8 + text.encode("utf-8"))

    result = _read(_build(adapter_name, tmp_path, monkeypatch), "bom.txt")

    assert result == text
    assert not result.startswith("\ufeff")
    assert encoding_label_of(result) is None


@pytest.mark.parametrize(
    "adapter_name",
    ["local", pytest.param("aio", marks=_XFAIL), pytest.param("e2b", marks=_XFAIL)],
)
def test_read_file_decodes_gb18030_with_label_only_in_metadata(adapter_name, tmp_path, monkeypatch):
    text = "中文注释：设备自检失败，报警代码 E-402"
    _seed(tmp_path, "gbk.txt", text.encode("gbk"))

    result = _read(_build(adapter_name, tmp_path, monkeypatch), "gbk.txt")

    assert result == text
    assert encoding_label_of(result) == "GB18030"
    assert "[encoding:" not in result


@pytest.mark.parametrize("adapter_name", ["local", pytest.param("aio", marks=_XFAIL), "e2b"])
def test_read_file_preserves_crlf(adapter_name, tmp_path, monkeypatch):
    text = "line-1\r\nline-2\r\n"
    _seed(tmp_path, "crlf.txt", text.encode("utf-8"))

    result = _read(_build(adapter_name, tmp_path, monkeypatch), "crlf.txt")

    assert result == text


@pytest.mark.parametrize(
    "adapter_name",
    ["local", pytest.param("aio", marks=_XFAIL), pytest.param("e2b", marks=_XFAIL)],
)
def test_read_file_rejects_binary_with_nul(adapter_name, tmp_path, monkeypatch):
    _seed(tmp_path, "blob.bin", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    with pytest.raises((UnicodeDecodeError, OSError)):
        _read(_build(adapter_name, tmp_path, monkeypatch), "blob.bin")


@pytest.mark.parametrize(
    "adapter_name",
    ["local", pytest.param("aio", marks=_XFAIL), pytest.param("e2b", marks=_XFAIL)],
)
def test_read_file_missing_file_raises(adapter_name, tmp_path, monkeypatch):
    with pytest.raises(OSError):
        _read(_build(adapter_name, tmp_path, monkeypatch), "missing.txt")
