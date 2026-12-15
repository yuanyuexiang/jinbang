"""【待补充】标记：事实缺失时的唯一合法输出；导出前必须清零（export 阶段阻断）。

另有"拟实施响应（供投标负责人确认）"前缀：AI 起草的规范逐条响应，须由投标负责人在系统中确认；
未确认时阻断正式导出，确认后只在正式导出的副本里去除前缀（生成原件不变，指纹不变）。
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from zipfile import ZipFile

MARK = "【待补充：{}】"
MARK_PAT = re.compile(r"【待补充(?:[：:]([^】]*))?】")
PLAN_PREFIX = "拟实施响应（供投标负责人确认）"
PLAN_PAT = re.compile(r"拟实施响应（供投标负责人确认）[：:]?")

_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def todo(what: str) -> str:
    return MARK.format(what)


def find_all(text: str) -> list[str]:
    return [value or "未说明的待补充项" for value in MARK_PAT.findall(text)]


def _parts(archive: ZipFile):
    from lxml import etree

    for name in archive.namelist():
        if name.startswith("word/") and name.endswith(".xml"):
            yield name, etree.fromstring(archive.read(name), etree.XMLParser(resolve_entities=False))


def _own_texts(p) -> list:
    """段落自身的 w:t（不含文本框等嵌套段落里的文字，避免同一文字被计两次）。"""
    return [t for t in p.xpath(".//w:t", namespaces=_NS)
            if t.xpath("ancestor::w:p[1]", namespaces=_NS)[0] is p]


def scan_markers(path: str) -> tuple[list[str], int]:
    """一次读取：返回（【待补充】列表, 拟实施响应前缀数）。"""
    found: list[str] = []
    plans = 0
    with ZipFile(path) as archive:
        for _, root in _parts(archive):
            for p in root.xpath("//w:p", namespaces=_NS):
                found += find_all("".join(p.xpath(".//w:t/text()", namespaces=_NS)))
                plans += len(PLAN_PAT.findall("".join(t.text or "" for t in _own_texts(p))))
    return found, plans


def scan_docx(path: str) -> list[str]:
    """扫描正文、嵌套表格、文本框、页眉页脚与注释中的标记（包括跨 run 标记）。"""
    return scan_markers(path)[0]


def count_plans(path: str) -> int:
    return scan_markers(path)[1]


def strip_plans(path: str) -> int:
    """原地去除"拟实施响应（供投标负责人确认）："前缀（可跨 run），返回去除处数。只用于正式导出副本。"""
    from lxml import etree

    removed = 0
    changed: dict[str, bytes] = {}
    with ZipFile(path) as archive:
        for name, root in _parts(archive):
            hits = 0
            for p in root.xpath("//w:p", namespaces=_NS):
                texts = _own_texts(p)
                joined = "".join(t.text or "" for t in texts)
                spans = [m.span() for m in PLAN_PAT.finditer(joined)]
                if not spans:
                    continue
                bounds, offset = [], 0
                for t in texts:
                    bounds.append((offset, offset + len(t.text or "")))
                    offset += len(t.text or "")
                for begin, end in reversed(spans):
                    for t, (lo, hi) in zip(texts, bounds):
                        start, stop = max(lo, begin), min(hi, end)
                        if start < stop:
                            value = t.text or ""
                            t.text = value[:start - lo] + value[stop - lo:]
                hits += len(spans)
            if hits:
                removed += hits
                changed[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8",
                                               standalone=True)
        if not changed:
            return 0
        fd, tmp = tempfile.mkstemp(suffix=".docx", dir=os.path.dirname(os.path.abspath(path)))
        os.close(fd)
        try:
            with ZipFile(tmp, "w") as out:
                for info in archive.infolist():
                    out.writestr(info, changed.get(info.filename) or archive.read(info.filename))
        except BaseException:
            os.remove(tmp)
            raise
    shutil.move(tmp, path)
    return removed
