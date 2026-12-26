"""招标文件包解压：递归 zip、GBK 文件名修复、技术规范 RAR 中的 Word 附件。

ECP 下载的招标文件包为多层嵌套 zip，且 zip 条目名以 GBK 编码写入
（zipfile 默认按 cp437 解码），需 cp437→gbk 还原，否则中文文件名乱码。
"""
from __future__ import annotations

import filecmp
import os
import selectors
import shutil
import subprocess
import tempfile
import time
import unicodedata
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

IGNORE_NAMES = {".DS_Store", "__MACOSX"}
NESTED_ZIP_MAX_DEPTH = 5
_RAR_MAX_FILES = 32
_RAR_FILE_BYTES = 32 << 20
_RAR_ARCHIVE_BYTES = 64 << 20
_RAR_BATCH_BYTES = 128 << 20
_RAR_TIMEOUT = 20


def fix_zip_name(name: str) -> str:
    """zip 条目名 cp437→gbk 还原；已是合法 UTF-8 的名字原样返回。"""
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    for enc in ("gbk", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


@dataclass
class UnpackResult:
    root: str
    files: list[str] = field(default_factory=list)  # 相对 root 的路径
    warnings: dict[str, str] = field(default_factory=dict)  # 原始 RAR 相对路径 → 未读取原因


def _should_ignore(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return any(p in IGNORE_NAMES for p in parts)


class _RarError(Exception):
    pass


def _read_rar(cmd: list[str], sink: BinaryIO, limit: int, deadline: float) -> None:
    """只接收标准输出。目录与各条目共用截止时间，不能依赖 RAR 声明的大小。"""
    if time.monotonic() >= deadline:
        raise _RarError("读取 RAR 技术规范超时")
    with subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        start_new_session=True, env={"LC_ALL": "C.UTF-8"},
    ) as proc, selectors.DefaultSelector() as selector:
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise _RarError("读取 RAR 技术规范超时")
                data = os.read(proc.stdout.fileno(), min(65536, limit + 1))
                if not data:
                    break
                limit -= len(data)
                if limit < 0:
                    raise _RarError("RAR 目录或解压内容超出大小限制")
                sink.write(data)
            if proc.wait(timeout=deadline - time.monotonic()):
                raise _RarError("RAR 无法读取，请核对是否加密、损坏或使用了不支持的压缩格式")
        except subprocess.TimeoutExpired as exc:
            raise _RarError("读取 RAR 技术规范超时") from exc
        finally:
            if proc.poll() is None:
                proc.kill()


def _rar_members(listing: bytes, budget: int) -> list[tuple[str, int]]:
    """只允许普通文件和目录。成员名既用作 bsdtar 选择器，也用作本地相对路径。"""
    lines = listing.decode("utf-8").split("\n")
    if len(lines) > 513:
        raise _RarError("RAR 目录条目过多")
    members = []
    names = set()
    for line in lines:
        if not line:
            continue
        # bsdtar --numeric-owner -tvf：类型及权限、链接数、UID、GID、字节数、三列时间、路径
        fields = line.split(maxsplit=8)
        if (len(fields) != 9 or len(fields[4]) > 12
                or not fields[4].isascii() or not fields[4].isdigit()):
            raise _RarError("RAR 目录格式异常")
        kind, size, name = fields[0][0], int(fields[4]), fields[8]
        if (kind not in "-d" or (kind == "-" and fields[1] not in ("0", "1"))
                or " link to " in name or " -> " in name):
            raise _RarError("RAR 包含链接或特殊文件")
        if kind == "d" and name.endswith("/"):
            name = name[:-1]
        if (len(name.encode()) > 2048 or name.count("/") > 32 or not name.isprintable()
                or name.startswith(("-", "/")) or any(c in name for c in "\\:*?[]^$")
                or any(part in ("", ".", "..") or part != part.strip() for part in name.split("/"))):
            raise _RarError("RAR 条目路径不安全或含通配符")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in names:
            raise _RarError("RAR 中存在重名条目，请核对规范版本")
        names.add(key)
        budget -= size
        if budget < 0:
            raise _RarError("RAR 解压内容超出大小限制")
        if kind == "-" and name.lower().endswith((".doc", ".docx")) and not _should_ignore(name):
            if not 0 < size <= _RAR_FILE_BYTES or len(members) >= _RAR_MAX_FILES:
                raise _RarError("RAR 中的 Word 文件为空或超出大小、数量限制")
            members.append((name, size))
    if not members:
        raise _RarError("RAR 内未找到可读取的 DOC 或 DOCX 技术规范")
    return members


def _same_member(dest: Path, name: str, fresh: Path) -> bool:
    """重新解析时允许复用原目录中的相同原件，禁止经链接读取目录外的文件。"""
    old = dest
    for part in name.split("/"):
        old = old / part
        if old.is_symlink():
            return False
    return old.is_file() and old.stat().st_nlink == 1 and filecmp.cmp(old, fresh, shallow=False)


def _extract_rar(source: Path, budget: int, deadline: float) -> list[tuple[str, int]]:
    if source.stat().st_size > _RAR_ARCHIVE_BYTES:
        raise _RarError("RAR 附件超出大小限制")
    with source.open("rb") as stream:
        if not stream.read(8).startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
            raise _RarError("附件不是可识别的 RAR4 或 RAR5 文件")
    tool = shutil.which("bsdtar")
    if not tool:
        raise _RarError("当前环境缺少 RAR 读取工具，请联系管理员安装 bsdtar")
    listing = BytesIO()
    _read_rar([tool, "--numeric-owner", "-tvf", str(source)], listing, 256 << 10, deadline)
    members = _rar_members(listing.getvalue(), min(budget, _RAR_ARCHIVE_BYTES))
    dest = source.with_suffix("")
    if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
        raise _RarError("RAR 解压目录与原有文件或目录重名")
    # 先在隔离目录完整读取，失败不留下半份规范书。原目录只接受内容一致的重解析。
    with tempfile.TemporaryDirectory(dir=source.parent) as staging:
        fresh = Path(staging) / "contents"
        for name, size in members:
            target = fresh / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                cmd = [tool, "--no-recursion", "-xOf", str(source), "--", name]
                _read_rar(cmd, stream, size, deadline)
                if stream.tell() != size:
                    raise _RarError("RAR 中的 Word 文件不完整")
        if not dest.exists():
            fresh.rename(dest)
        elif not all(_same_member(dest, name, fresh / name) for name, _ in members):
            raise _RarError("RAR 技术规范与已有原件路径或内容冲突，未覆盖原件")
    return members


def _unpack_spec_rars(result: UnpackResult) -> None:
    deadline = time.monotonic() + 90
    budget = _RAR_BATCH_BYTES
    archives = [f for f in result.files if f.lower().endswith(".rar") and "技术规范" in f]
    for index, rel in enumerate(archives):
        try:
            if index >= 64 or budget <= 0:
                raise _RarError("本批 RAR 规范附件超出数量或大小限制")
            members = _extract_rar(Path(result.root) / rel, budget,
                                   min(deadline, time.monotonic() + _RAR_TIMEOUT))
            for name, size in members:
                member = f"{rel[:-4]}/{name}"
                if member not in result.files:
                    result.files.append(member)
                budget -= size
        except _RarError as exc:
            result.warnings[rel] = str(exc)
        except (OSError, UnicodeError):
            result.warnings[rel] = "RAR 规范文件读取失败，请核对文件路径和编码"


def unpack(zip_path: str, dest: str, depth: int = 0) -> UnpackResult:
    """递归解压 zip_path 到 dest，返回全部落盘文件清单。

    嵌套 zip 解压到 `<原名去掉.zip>/` 同级目录，保留层次以便溯源。
    """
    dest = str(Path(dest).resolve())
    result = UnpackResult(root=dest)
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = fix_zip_name(info.filename)
            if name.endswith("/") or _should_ignore(name):
                continue
            # ZIP 使用 POSIX 路径；同时拒绝 Windows 盘符与反斜杠穿越。
            name = name.replace("\\", "/")
            root = Path(dest).resolve()
            target = (root / name).resolve()
            if (PureWindowsPath(name).drive or name.startswith("/")
                    or ".." in Path(name).parts or root not in target.parents):
                raise ValueError(f"ZIP 条目路径不安全：{name}")
            out = str(target)
            os.makedirs(os.path.dirname(out) or dest, exist_ok=True)
            with zf.open(info) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
            if name.lower().endswith(".zip") and depth < NESTED_ZIP_MAX_DEPTH:
                sub_dest = out[:-4]
                sub = unpack(out, sub_dest, depth + 1)
                result.files.extend(
                    os.path.relpath(os.path.join(sub.root, f), dest) for f in sub.files
                )
            else:
                result.files.append(name)
    if depth == 0:
        _unpack_spec_rars(result)
    return result
