"""仅为核对过标包的转引型规范提供清单响应，不从采购要求推断我方保证值。"""

from __future__ import annotations

from pathlib import Path

from docx.oxml import OxmlElement
from docx.shared import Pt
from jb_parser.trm import PackageTRM

from . import master
from .placeholders import todo


def quote_items(pkg: PackageTRM) -> list[dict]:
    source = pkg.quote_spec
    if not pkg.uses_quote_spec or not source:
        return []
    return [
        dict(key=f"row_{line}", seq=i, line=line, desc=m.desc, qty=m.qty, unit=m.unit)
        for i, (line, m) in enumerate(zip(source.rows, pkg.materials), 1)
    ]


def quote_gaps(pkg: PackageTRM, data: dict) -> list[str]:
    items = quote_items(pkg)
    if not items:
        return []
    gaps = []
    if not data.get("quote_basis_confirmed"):
        gaps.append("物资清单适用性及技术要求完整性")
    answers = data.get("quote_responses", {})
    missing = sum(not answers.get(item["key"], "").strip() for item in items)
    if missing:
        gaps.append(f"物资清单还有 {missing} 项技术响应待填写")
    return gaps


def append_quote_response(doc, anchor, ctx):
    source = ctx.pkg.quote_spec
    data = ctx.profile.bid_context.get("commercial", {})
    title = f"物资清单逐项响应（{Path(source.source).name} · {source.sheet}）"
    if not data.get("quote_basis_confirmed"):
        title += todo("核实物资清单适用性及技术要求完整性")
    label = master.insert_paragraph_after(doc, anchor, title)
    label.paragraph_format.keep_with_next = True
    answers = data.get("quote_responses", {})
    rows = []
    for item in quote_items(ctx.pkg):
        answer = answers.get(item["key"], "").strip() or todo(f"物资清单第{item['seq']}项技术响应")
        rows.append([str(item["seq"]), item["desc"], item["qty"], item["unit"], answer])
    table = master.insert_table_after(
        doc, label._p, ["序号", "物资名称及规格要求（原文）", "数量", "单位", "我方技术响应"], rows
    )
    table.autofit = False
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    # 母版各节的页边距可能不同，原版式模式不会再统一缩表。
    available = min(
        (s.page_width - s.left_margin - s.right_margin for s in doc.sections
         if None not in (s.page_width, s.left_margin, s.right_margin)),
        default=sum(c.width for c in table.columns),
    )
    widths = [int(available * ratio / 100) for ratio in (9, 42, 10, 9, 30)]
    for column, width in zip(table.columns, widths):
        column.width = width
    for row in table.rows:
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, width in zip(row.cells, widths):
            cell.width = width
            for run in cell.paragraphs[0].runs:
                run.font.size = Pt(10)
    return table._tbl
