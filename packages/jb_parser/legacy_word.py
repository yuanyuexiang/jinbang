"""旧版 Word 规范只在受限的临时工作目录中转为可读取的 DOCX。"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import zipfile
from pathlib import Path

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
 <prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
 <prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update">
 <prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
</item>
</oor:items>"""


def _convert(source: Path) -> bytes:
    tool = shutil.which("soffice") or shutil.which("libreoffice")
    if not tool:
        raise ValueError("缺少 LibreOffice，无法读取旧版 DOC 规范，请联系管理员")
    with tempfile.TemporaryDirectory(prefix="jb-word-") as folder:
        home = Path(folder).resolve()
        profile = home / "profile"
        (profile / "user").mkdir(parents=True)
        (profile / "user/registrymodifications.xcu").write_text(_PROFILE, encoding="utf-8")
        # 固定输入文件名、过滤器和空白用户配置，不继承 API 凭据或用户的办公软件设置。
        shutil.copyfile(source, home / "input.doc")
        cmd = [tool, "-env:UserInstallation=" + profile.as_uri(), "--headless", "--norestore",
               "--infilter=MS Word 97", "--convert-to", "docx", "--outdir", folder, "input.doc"]
        env = {"HOME": folder, "TMPDIR": folder, "PATH": os.defpath, "LANG": "C.UTF-8"}
        with subprocess.Popen(cmd, env=env, cwd=folder, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as proc:
            try:
                status = proc.wait(timeout=30)
            except subprocess.TimeoutExpired as exc:
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
                raise ValueError("旧版 DOC 规范转换超时") from exc
        target = home / "input.docx"
        if (status or not target.is_file() or target.is_symlink()
                or target.stat().st_size > 32 << 20 or not zipfile.is_zipfile(target)):
            raise ValueError("旧版 DOC 规范无法转换，请核对文件是否损坏或加密")
        return target.read_bytes()


def readable_word(source: Path, workdir: str) -> Path:
    """返回读副本。原始文件始终留在原位，来源标识始终使用原始相对路径。"""
    if source.suffix.lower() != ".doc" or zipfile.is_zipfile(source):
        return source
    with source.open("rb") as stream:
        if stream.read(8) != _OLE or source.stat().st_size > 32 << 20:
            raise ValueError("旧版 DOC 规范格式不支持或文件过大")
    converted = _convert(source)
    target = Path(tempfile.mkdtemp(prefix="jb-docx-", dir=workdir)) / "spec.docx"
    target.write_bytes(converted)
    return target
