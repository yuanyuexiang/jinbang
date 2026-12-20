"""有明确来源的标包补充信息。跨文档匹配失败时保留原件供核对。"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl
from docx.table import Table

from . import docx_utils, extract, normalize
from .trm import (
    TRM,
    Material,
    PackageTRM,
    QualificationItem,
    QuoteSpecSource,
    SpecDoc,
    SubmissionItem,
)


def unique_sources(root: str, paths: list[str]) -> list[str]:
    if len(paths) < 2:
        return paths
    found = {}
    for rel in paths:
        key = hashlib.sha256((Path(root) / rel).read_bytes()).digest()
        found.setdefault(key, rel)
    return list(found.values())


def _table_rows(doc):
    for table in doc.tables:
        if table.rows:
            # 按列读取，不合并值相同但含义不同的分标名、包名。
            header = [c.text.strip() for c in table.rows[0].cells]
            if header[0:1] and header[0] in ("分标编号", "标包号", "分标"):
                for row in table.rows[1:]:
                    yield dict(zip(header, [c.text.strip() for c in row.cells]))


def apply_notice(ann, trm: TRM, pkg: PackageTRM, source: str) -> None:
    text = "\n".join(p.text.strip() for p in ann.paragraphs)
    number = re.search(r"(?:采购|招标)编号[：:]\s*([A-Z0-9-]{6,})", text[:1500])
    if number and trm.batch_no and number[1] != trm.batch_no:
        pkg.conflicts.append("公告与主文件采购编号不一致")
        return
    normalize.extract_announcement_terms(docx_utils.full_text(ann), trm.key_terms)
    purchaser = re.search(r"采购人为([^，。；（\n]{3,70})", text[:3000])
    if purchaser and not trm.purchaser:
        trm.purchaser = purchaser[1].strip()
    if "邀请函" not in text or "分包编号" not in docx_utils.full_text(ann):
        return
    rows = list(_table_rows(ann))
    hits = [
        r
        for r in rows
        if all(r.get(k) for k in ("分标编号", "分标名称", "分包编号", "包名称"))
        and (not pkg.pkg_no or r["分包编号"] == pkg.pkg_no)
        and (not pkg.sub_no or r["分标编号"] == pkg.sub_no)
    ]
    if len(hits) != 1:
        pkg.conflicts.append("邀请函中无法唯一定位分标和包号")
        return
    row = hits[0]
    pkg.sub_no, pkg.sub_name = row["分标编号"], row["分标名称"]
    pkg.pkg_no, pkg.pkg_name = row["分包编号"], row["包名称"]
    pkg.identity_source = source + " · 邀请函附件分标及分包表"
    if trm.batch_name and trm.batch_name in text:
        pkg.project_name = trm.batch_name
    owner = re.search(r"项目建设单位为([^，。；（\n]{3,70})", text)
    if owner:
        pkg.project_unit = owner[1]
    if "本次采购不接受联合体应答" in text:
        pkg.allow_consortium = False
    for r in rows:
        if r.get("标包号") == pkg.sub_no + pkg.pkg_no and r.get("资格业绩条件"):
            pkg.qualification.append(
                QualificationItem(
                    sub_name=pkg.sub_name,
                    pkg=pkg.pkg_no,
                    other_reqs={"资格业绩条件": r["资格业绩条件"]},
                )
            )
    kt = trm.key_terms
    limit = re.search(
        r"(\d{4}年\d{1,2}月\d{1,2}日)(?:上午|下午)?(\d{1,2})时(?:([0-5]\d)分)?.{0,65}作出确认响应",
        text,
    )
    if limit:
        try:
            day = datetime.strptime(limit[1], "%Y年%m月%d日")
            hour = int(limit[2])
            if "下午" in limit[0] and hour < 12:
                hour += 12
            kt.response_deadline = day.replace(hour=hour, minute=int(limit[3] or 0)).strftime(
                "%Y-%m-%d %H:%M"
            )
        except ValueError:
            trm.warnings.append("邀请函的确认响应时间需核对")
    if kt.bid_deadline and re.search(r"至少前1天.{0,20}递交登记列表", text):
        day = datetime.strptime(kt.bid_deadline, "%Y-%m-%d %H:%M")
        kt.registration_deadline = (day - timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        trm.submission_table.append(
            SubmissionItem(
                item="应答文件递交登记列表（签章扫描件或照片及可编辑 Excel，至少提前一天）",
                section="开标准备",
                channels=["邮件"],
                port="按邀请函要求命名并发送，核对回执",
            )
        )


def apply_document(doc, trm: TRM, pkg: PackageTRM) -> None:
    body = "\n".join(p.text.strip() for p in doc.paragraphs)
    kt = trm.key_terms
    for clause in trm.prenotice:
        if "财务状况" in clause.name:
            years = re.search(r"(20\d{2})年\s*[-—至]\s*(20\d{2})年", clause.content)
            if years and 0 <= int(years[2]) - int(years[1]) < 10:
                trm.financial_years = list(range(int(years[1]), int(years[2]) + 1))
                trm.since_founded = "次年以来" in clause.content
    if pkg.sub_name:
        for row in _table_rows(doc):
            if row.get("分标") != pkg.sub_name:
                continue
            for name, key in [("技术", "tech"), ("商务", "biz"), ("价格", "price")]:
                m = re.fullmatch(r"(\d+(?:\.\d+)?)[%％]", row.get(name + "权重", ""))
                if m:
                    setattr(pkg.scoring_ref, "weight_" + key, float(m[1]))
            if row.get("价格公式"):
                pkg.scoring_ref.price_method = row["价格公式"]
    if "技术、商务端口仅上传相应响应文件封面" in body and not trm.submission_table:
        trm.submission_table.extend(
            [
                SubmissionItem(item="价格文件（完整）", section="价格文件", channels=["投标工具"]),
                SubmissionItem(item="商务、技术封面", section="封面", channels=["离线投标工具"]),
                *(
                    SubmissionItem(
                        item=name + "响应文件",
                        section=name + "文件",
                        channels=["供应商智采投标工具", "云存储平台"],
                    )
                    for name in ("商务", "技术")
                ),
            ]
        )
    if not pkg.identity_source.endswith("邀请函附件分标及分包表"):
        return
    if "最高限价：无" in body:
        pkg.max_price = "无"
        kt.max_price_note = "无（应答人须知前附表之附表一）"
    if "采用最低评标价法" in body:
        for row in _table_rows(doc):
            if row.get("标包号") == pkg.sub_no + pkg.pkg_no and row.get("价格权重") == "100%":
                pkg.scoring_ref.price_method = "最低评标价法"
                pkg.scoring_ref.weight_price = 100
                if "综合评估法" in body:
                    trm.warnings.append(
                        "专用条款为最低评标价法，通用章节另列综合评估法，请核对适用条款"
                    )
    if "分别完成价格文件、商务文件、技术文件的电子签章" in docx_utils.full_text(doc):
        kt.sign_note = "分文件电子签章，另按第 3.5.3 条核对指定位置线下签章及图片插入要求"
    if "不接受纸质应答文件" in body:
        kt.paperless = True
    if "全部应答文件" in body and "提交采购人招投标交易平台" in body:
        kt.electronic = True
    if "情况一：接受网盘" in body and "情况二：不接受网盘" in body:
        kt.submission_notes.append("原文同时列网盘与光盘两种方式，需核对平台通知和适用方式")
        trm.submission_table.append(
            SubmissionItem(
                item="核实是否需要递交光盘或网盘文件",
                section="补充递交",
                channels=["线下或网盘（待核对）"],
            )
        )
    if "不允许缺项报价" in body:
        kt.submission_notes.append("不允许缺项报价，请核对可编辑报价明细表和盖章页")
    if "修订为" in body and "填写“含税单价”和“税率”" in body:
        pkg.price_mode = "含税单价和税率（第五章报价填制修订）"
    if kt.bid_deadline and "首次应答截止时间2日前提出" in body:
        day = datetime.strptime(kt.bid_deadline, "%Y-%m-%d %H:%M")
        kt.clarify_deadline = (day - timedelta(days=2)).strftime(
            "%Y-%m-%d %H:%M"
        ) + "（2.2.1 倒推，需核对）"
    for el in doc.element.body.xpath(".//w:tbl/w:tr/w:tc/w:tbl"):
        for row in docx_utils.table_rows(Table(el, doc)):
            if row[:2] == [pkg.sub_no, pkg.pkg_no] and len(row) == 3 and row[2].isdigit():
                if "应答保证金" in "".join(el.itertext()):
                    pkg.deposit_yuan = float(row[2])
                    kt.deposit_mode = "按包保证金"
    for name in ("价格文件", "商务文件", "技术文件"):
        if name in body:
            trm.submission_table.append(
                SubmissionItem(
                    item=name,
                    section=name,
                    channels=["投标工具"],
                    port="第五章 · 核对平台上传及补充递交要求",
                )
            )


def apply_quote(path: Path, pkg: PackageTRM, batch: str = "", source: str = "") -> QuoteSpecSource | None:
    if not pkg.pkg_name or pkg.materials:
        return None
    label = f"{pkg.sub_no}{pkg.pkg_no}：{pkg.pkg_name}"
    candidate = None
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in book:
            rows = sheet.values
            titles = ["".join(str(c or "") for c in next(rows, ())).strip() for _ in range(2)]
            if label not in "".join(titles):
                continue
            header = list(next(rows, ()))
            if header[:4] != ["序号", "物资名称", "数量", "单位"]:
                continue
            if pkg.materials or candidate:
                # 保留原报价提取行为，但多张候选表不可用作响应依据。
                return None
            numbers = []
            row_numbers = []
            unnumbered = False
            for line, row in enumerate(rows, 4):
                if not row or not str(row[0]).isdigit():
                    if any(c is not None for c in row[1:4]):
                        unnumbered = True
                    continue
                numbers.append(int(row[0]))
                row_numbers.append(line)
                if row[1] and row[2] is not None and row[3]:
                    pkg.materials.append(
                        Material(
                            sub_no=pkg.sub_no,
                            pkg=pkg.pkg_no,
                            desc=str(row[1]),
                            qty=str(row[2]),
                            unit=str(row[3]),
                        )
                    )
            pkg.quote_rows = len(numbers)
            if len(pkg.materials) != len(numbers) or numbers != list(range(1, len(numbers) + 1)):
                pkg.conflicts.append("报价表序号不连续或物资名称、数量、单位缺失")
            elif (
                not unnumbered and batch and pkg.sub_no and pkg.pkg_no and titles == [batch, label]
                and all(m.desc.strip() and m.qty.strip() and m.unit.strip() for m in pkg.materials)
                and any(re.search(r"规格|型号|技术参数|参数[：:]|图号", m.desc) for m in pkg.materials)
            ):
                candidate = QuoteSpecSource(source=source, sheet=sheet.title, rows=row_numbers)
    finally:
        book.close()
    return candidate


def reference_details(root: str, specs: list[SpecDoc], project: str, candidate: QuoteSpecSource) -> None:
    """同编号的封面和正文会合并，先保留指向采购文件的原句与封面项目差异。"""
    for spec in sorted(specs, key=lambda sd: sd.n_paragraphs):
        doc = docx_utils.load(str(Path(root) / spec.source))
        if not candidate.reference:
            candidate.reference = spec.source
            candidate.reference_text = extract.spec_reference_text(doc)
        for paragraph in doc.paragraphs:
            text = paragraph.text.strip()
            match = re.match(r"^项目名称[：:]\s*(.+)", text)
            if match and project and match[1] != project and match[1] not in candidate.other_projects:
                candidate.other_projects.append(match[1])
