"""仅用内存构造的小型无压缩 RAR，不依赖客户附件或外部打包工具。"""
import shutil
import sys
import time
from io import BytesIO
from struct import pack
from zipfile import ZipFile
from zlib import crc32

import pytest
from jb_parser import unpack as archive

FOLDER = "分标A/包1_完整招标文件_123"
RAR = "技术规范书/设备.rar"
ORIGINAL = f"{FOLDER}/{RAR}"
DOC = f"{FOLDER}/技术规范书/设备/子目录/专用.doc"
HAS_TAR = pytest.mark.skipif(not shutil.which("bsdtar"), reason="缺少 bsdtar")


def _rar4(name, data):
    def head(kind, flags=0, body=b""):
        block = pack("<BHH", kind, flags, 7 + len(body)) + body
        return pack("<H", crc32(block) & 0xFFFF) + block

    name = name.encode()
    attrs = pack("<IIBIIBBHI", len(data), len(data), 3, crc32(data), 0, 20, 0x30, len(name), 0o100644)
    return (b"Rar!\x1a\x07\x00" + head(0x73, body=bytes(6))
            + head(0x74, 0x8000, attrs + name) + data + head(0x7B))


def _rar5(*files):
    # 测试条目的长度均小于 128，文件属性 0100644 按 RAR5 可变长整数分三字节。
    def head(body):
        block = bytes([len(body)]) + body
        return pack("<I", crc32(block)) + block

    result = b"Rar!\x1a\x07\x01\x00" + head(bytes([1, 0, 0]))
    for name, data in files:
        name = name.encode()
        body = (bytes([2, 2, len(data), 4, len(data), 0xA4, 0x83, 2]) + pack("<I", crc32(data))
                + bytes([0, 1, len(name)]) + name)
        result += head(body) + data
    return result + head(bytes([5, 0, 0]))


def _batch(tmp_path, payload):
    buf = BytesIO()
    with ZipFile(buf, "w") as nested:
        nested.writestr(RAR, payload)
    src = tmp_path / "batch.zip"
    with ZipFile(src, "w") as outer:
        outer.writestr(FOLDER + ".zip", buf.getvalue())
        outer.writestr("商务附件/附录.rar", b"not a rar")
    return src


@HAS_TAR
@pytest.mark.parametrize("payload", [
    _rar4("子目录/专用.doc", b"document"),
    _rar5(("子目录/专用.doc", b"document"), ("附件说明.txt", b"ignore")),
])
def test_rar_doc_and_repeat_unpack(tmp_path, payload):
    src = _batch(tmp_path, payload)
    dest = tmp_path / "out"
    result = archive.unpack(src, dest)
    assert result.files == [ORIGINAL, "商务附件/附录.rar", DOC]
    assert not result.warnings
    assert (dest / ORIGINAL).read_bytes() == payload
    assert (dest / DOC).read_bytes() == b"document"
    assert not list(dest.rglob("*.txt"))
    assert result == archive.unpack(src, dest)
    (dest / DOC).write_bytes(b"original")
    again = archive.unpack(src, dest)
    assert DOC not in again.files and "冲突" in again.warnings[ORIGINAL]
    assert (dest / DOC).read_bytes() == b"original"


@HAS_TAR
def test_multiple_word_members_from_one_spec(tmp_path):
    src = _batch(tmp_path, _rar5(("子目录/专用.doc", b"one"), ("通用 答复.DOCX", b"two")))
    result = archive.unpack(src, tmp_path / "out")
    second = f"{FOLDER}/技术规范书/设备/通用 答复.DOCX"
    assert result.files[-2:] == [DOC, second]
    assert (tmp_path / "out" / second).read_bytes() == b"two"


@HAS_TAR
def test_reparse_rejects_existing_symlink(tmp_path):
    src = _batch(tmp_path, _rar5(("子目录/专用.doc", b"word")))
    dest = tmp_path / "out"
    other = tmp_path / "original.doc"
    other.write_bytes(b"word")
    target = dest / DOC
    target.parent.mkdir(parents=True)
    target.symlink_to(other)
    result = archive.unpack(src, dest)
    assert DOC not in result.files and "冲突" in result.warnings[ORIGINAL]
    assert target.is_symlink() and other.read_bytes() == b"word"


def test_keep_original_if_bsdtar_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _: None)
    result = archive.unpack(_batch(tmp_path, _rar5(("a.doc", b"x"))), tmp_path / "out")
    assert result.files == [ORIGINAL, "商务附件/附录.rar"]
    assert set(result.warnings) == {ORIGINAL}
    assert "bsdtar" in result.warnings[ORIGINAL]


def _entry(name, kind="-", size=123):
    return f"{kind}rw-r--r-- 0 0 0 {size} Jan  1  2026 {name}\n".encode()


@pytest.mark.parametrize("entry", [
    _entry("../escape.doc"), _entry("/absolute.doc"), _entry("a/../b.doc"),
    _entry("C:/escape.doc"), _entry("a\\b.doc"), _entry("a*.doc"), _entry("?.doc"),
    _entry("a[0].doc"), _entry("-file.doc"), _entry("a.doc", kind="l"),
    _entry("a.doc", kind="h"), _entry("a.doc", kind="p"), _entry("a.doc", kind="b"),
    _entry("a link to b.doc"), _entry("a/" * 33 + "deep.doc"), _entry("^a.doc"),
    _entry("same.doc") + _entry("SAME.DOC"), _entry("large.doc", size=33 << 20),
    _entry("a.doc") + _entry("b.doc", size=901),
    b"bad list\n", _entry("no-word.txt"),
])
def test_rar_rejects_ambiguous_or_unsafe_members(entry):
    with pytest.raises(archive._RarError):
        archive._rar_members(entry, 1023)


def test_rar_limits_file_count_and_individual_size():
    with pytest.raises(archive._RarError, match="大小、数量"):
        archive._rar_members(_entry("large.doc", size=33 << 20), 64 << 20)
    with pytest.raises(archive._RarError, match="大小、数量"):
        archive._rar_members(b"".join(_entry(f"{i}.doc") for i in range(33)), 64 << 20)
    with pytest.raises(archive._RarError, match="条目过多"):
        archive._rar_members(b"".join(_entry(f"{i}.txt") for i in range(513)), 64 << 20)


def test_rar_stages_all_documents_before_exposing_them(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _: "bsdtar")

    def reader(cmd, sink, limit, deadline):
        if "-tvf" in cmd:
            sink.write(_entry("子目录/专用.doc", size=3) + _entry("second.doc", size=4)
                       + _entry("子目录", kind="d", size=0))
        else:
            assert "--no-recursion" in cmd and "-xOf" in cmd and cmd[-2] == "--"
            sink.write(b"abc")

    monkeypatch.setattr(archive, "_read_rar", reader)
    result = archive.unpack(_batch(tmp_path, _rar5()), tmp_path / "out")
    assert "不完整" in result.warnings[ORIGINAL]
    assert not list((tmp_path / "out").rglob("*.doc"))


@pytest.mark.parametrize(("script", "reason"), [
    ("print('too many bytes')", "大小限制"),
    ("raise SystemExit(1)", "加密"),
    ("import time; time.sleep(10)", "超时"),
])
def test_rar_reader_rejects_partial_output(script, reason):
    deadline = time.monotonic() + (0.1 if reason == "超时" else 5)
    with pytest.raises(archive._RarError, match=reason):
        archive._read_rar([sys.executable, "-c", script], BytesIO(), 3, deadline)
