"""根据原件的段落、表格和签署角色装配本包已核实的事实。"""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import date

from docx.oxml.ns import qn
from docx.table import _Row
from docx.text.paragraph import Paragraph
from jb_kb.expiry import _parse
from jb_kb.selection import certificate_validity

from . import master as M
from .commercial import PROOFS, TAX, score_items, validity_issue
from .evidence import certificates_for, insert_scans
from .placeholders import todo


def _replace(p, pattern, text):
    M.fill_paragraph(p, [(re.compile(pattern), lambda _: text)])


def _omit(first, stop):
    node = first._p
    while node is not None and node is not stop._p:
        after = node.getnext()
        if node.xpath("./w:pPr/w:sectPr"):
            Paragraph(node, first._parent).clear()
        else:
            node.getparent().remove(node)
        node = after


def _identity(doc, ctx, anchor, auth):
    last = anchor._p
    node = last.getnext()
    while node is not None and node.tag == qn("w:p"):
        following = node.getnext()
        if node.xpath("./w:pPr/w:sectPr"):
            break
        text = "".join(t.text or "" for t in node.iter(qn("w:t")))
        if (text and "身份证" not in text) or len(text) > 180:
            break
        if "身份证" in text and node.xpath(".//w:txbxContent") and not node.xpath(".//a:blip"):
            node.getparent().remove(node)
        elif text or node.xpath(".//w:drawing|.//w:pict"):
            break
        node = following
    for label, ids in [
        ("法定代表人", auth.get("legal_attachments", [])),
        ("被授权人", auth.get("attachments", [])),
    ]:
        if label == "被授权人" and auth.get("mode") == "legal":
            continue
        title = label + "身份证明正反面"
        last = M.insert_paragraph_after(doc, last, title)._p
        last = insert_scans(ctx, doc, last, ids, title)
    ctx.identity_inserted = True


def authorization(doc, ctx):
    k, t, p = ctx.profile, ctx.trm, ctx.pkg
    auth = k.bid_context.get("authorization", {})
    agent = M.find_paragraph(doc, r"^1[.．、]法定代表人.*授权委托书.*委托代理人签字", 400)
    legal = M.find_paragraph(doc, r"^法定代表人身份证明（.*法人自己响应.*否则无需提交", 250)
    if agent is None or legal is None:
        return
    stop = M.find_paragraph(doc, r"^(?:2[.．、]联合体协议书|（二）)", 600, after=legal)
    mode = auth.get("mode")
    if stop is None or agent._p not in legal._p.itersiblings(preceding=True):
        return
    if mode == "legal":
        _omit(agent, legal)
    elif mode == "agent":
        _omit(legal, stop)
    else:
        M.insert_paragraph_after(doc, agent._p, todo("法定代表人本人响应或委托代理及身份证明"))
        return
    node = (legal if mode == "legal" else agent)._p
    while node is not None and node is not stop._p:
        if node.tag == qn("w:p"):
            para = Paragraph(node, doc._body)
            text = M.norm(para.text)
            if text.startswith("致："):
                _replace(para, "（采购人）", ctx.need(t.purchaser, "采购人"))
            if "（响应供应商名称）" in text:
                _replace(para, r"[_\s]*（响应供应商名称）", k.name)
            if "代表我方全权办理" in text:
                scope = " ".join(
                    ctx.need(v, key)
                    for v, key in [
                        (p.project_name, "项目名称"),
                        (t.batch_no, "采购编号"),
                        (p.sub_no, "分标编号"),
                        (p.pkg_no, "包号"),
                    ]
                )
                _replace(para, r"_+（项目名称）\s*（采购编号）\s*（分标编号）\s*（包号）", scope)
            if text.startswith("为") and "（批次名称）" in text:
                _replace(
                    para,
                    r"_+（批次名称）\s*（采购编号）",
                    ctx.need(t.batch_name, "采购批次名称") + " " + ctx.need(t.batch_no, "采购编号"),
                )
            if text.startswith("姓名：") and "身份证号码" in text:
                for label, value in [
                    ("姓名", k.legal_person),
                    ("性别", k.legal_person_gender),
                    ("年龄", k.legal_person_age),
                    ("职务", k.legal_person_title),
                    ("身份证号码", k.legal_person_id_no),
                ]:
                    _replace(
                        para,
                        label + r"：_*",
                        label + "：" + ctx.need(value, "法定代表人" + label) + "  ",
                    )
            elif re.fullmatch("职务：_+", text):
                _replace(para, "_+", ctx.need(k.legal_person_title, "授权人法定代表人职务"))
            elif text.startswith("地址：_"):
                _replace(para, "_+", ctx.need(k.address, "法定地址"))
            elif re.match("响应供应商(名称)?：", text):
                _replace(para, r"：_*", "：" + k.name + " ")
            elif text.startswith("附：") and "身份证" in text:
                _identity(doc, ctx, para, auth)
                break
        node = node.getnext()


def letters(doc, ctx):
    t, k = ctx.trm, ctx.profile
    data = k.bid_context.get("commercial", {})
    party = M.find_paragraph(doc, r"^\d+[.．、].*三方约定", 220)
    if party is not None:
        end = M.find_paragraph(doc, r"^\d+[.．、].*十不准", 180, after=party)
        if data.get("tripartite") is False and end is not None:
            _omit(party, end)
        elif data.get("tripartite") is not True:
            M.insert_paragraph_after(doc, party._p, todo("三方约定适用性及签章"))
    signed = date.fromisoformat(data["signed_on"]) if data.get("signed_on") else None
    formatted = f"{signed.year}年{signed.month}月{signed.day}日" if signed else ""
    for para in M.iter_paragraphs(doc):
        text = M.norm(para.text)
        if text.startswith("（采购人名称）："):
            _replace(para, "（采购人名称）", ctx.need(t.purchaser, "采购人"))
        if "参与贵公司（批次名称）" in text:
            _replace(para, r"（批次名称）\s*", ctx.need(t.batch_name, "采购批次名称"))
        if re.fullmatch("响应供应商(全称|（公章）)：_*", text):
            _replace(para, "：_*", "：" + k.name)
        if formatted and re.fullmatch(r"(日期：)?[_X]*年[_X]*月[_X]*日", text):
            if para._p.xpath('.//w:br[@w:type="page"]'):
                # 日期尾部常与下一节的分页符同段，不能重建 run 丢失分页。
                nodes = list(para._p.iter(qn("w:t")))
                if nodes:
                    nodes[0].text = ("日期：" if text.startswith("日期：") else "") + formatted
                    for node in nodes[1:]:
                        node.text = ""
            else:
                _replace(para, r"[_X\s]*年[_X\s]*月[_X\s]*日", formatted)


def _row(table, template, last):
    clone = deepcopy(template._tr)
    last._tr.addnext(clone)
    return _Row(clone, table)


def officers(table, ctx):
    k = ctx.profile
    rows = list(table.rows)
    for i, row in enumerate(rows):
        cells = M.distinct_cells(row)
        if len(cells) == 1 and M.norm(cells[0].text).rstrip("：:") == "单位概况":
            M.set_cell_text(
                cells[0],
                "单位概况："
                + ctx.need(k.overview if k.overview_verified else "", "审核后的单位概况"),
            )
        if [M.norm(c.text) for c in cells[-4:]] != ["姓名", "职务及职称", "年龄", "专业"]:
            continue
        blanks = []
        for item in rows[i + 1 :]:
            tail = M.distinct_cells(item)
            if len(tail) < 4 or any(c.text.strip() for c in tail[-4:]):
                break
            blanks.append(item)
        if not blanks:
            continue
        while len(blanks) < len(k.officers):
            blanks.append(_row(table, blanks[0], blanks[-1]))
        for data_row, person in zip(blanks, k.officers or [None]):
            values = [person.name, person.title, person.age, person.major] if person else [""] * 4
            for cell, label, value in zip(
                M.distinct_cells(data_row)[-4:], ("姓名", "职务及职称", "年龄", "专业"), values
            ):
                M.set_cell_text(cell, ctx.need(value, "企业行政和技术负责人" + label))


def equity(doc, table, ctx):
    k = ctx.profile
    data = k.bid_context.get("commercial", {})
    for i, row in enumerate(table.rows):
        if [M.norm(c.text) for c in M.distinct_cells(row)] != ["分标名称", "包号", "股东名称"]:
            continue
        if len(table.rows) <= i + 1:
            break
        first = last = table.rows[i + 1]
        same = data.get("same_bid") or todo("股东及自然人控股企业同标同包参投情况")
        for j, name in enumerate(same.splitlines()):
            if not name.strip():
                continue
            if j:
                last = _row(table, first, last)
            values = ("", "", name) if name == "无" else (ctx.pkg.sub_name, ctx.pkg.pkg_no, name)
            for c, value in zip(M.distinct_cells(last), values):
                M.set_cell_text(c, value)
        break
    anchor = M.find_paragraph(doc, r"^(?:\d+[.．、])?股权关系查询截图")
    if anchor is None:
        ids = (
            k.bid_context.get("commercial_evidence", {}).get("shareholders")
            or k.shareholder_attachments
        )
        if ids:
            insert_scans(ctx, doc, table._tbl, ids, "股东信息查询截图")
        return
    last = anchor._p
    for key in ("registry_proof", "other_proof"):
        last = _proof(doc, last, ctx, data.get(key), PROOFS[key])


def _proof(doc, last, ctx, key, kind):
    c = next(
        (
            x
            for x in ctx.profile.certificates
            if key and x.id == key and x.status == "approved" and x.cert_type == kind
        ),
        None,
    )
    if not c:
        return M.insert_paragraph_after(doc, last, todo(kind + "及附件"))._p
    label = f"{kind} · {c.name}" + (f"（{c.valid_from}）" if c.valid_from else "")
    last = M.insert_paragraph_after(doc, last, label)._p
    return insert_scans(ctx, doc, last, c.attachments, kind)


def _category(c):
    text = c.cert_type + c.name
    for pattern, group in [
        ("体系认证|ISO", "认证事项范围"),
        ("安全生产", "许可范围"),
        ("建筑业|建筑工程|施工资质", "资质等级"),
        ("承装|电力设施", "许可等级"),
    ]:
        if re.search(pattern, text, re.I):
            return group
    return "证书名称"


def qualifications(doc, ctx):
    k = ctx.profile
    certs = certificates_for(k, "system") + certificates_for(k, "other")
    deadline = _parse((k.bid_context.get("deadline") or ctx.trm.key_terms.bid_deadline or "")[:10])
    found = False
    for table in doc.tables:
        if len(table.rows) != 2:
            continue
        heads = [M.norm(c.text) for c in M.distinct_cells(table.rows[0])]
        if not {"相关附件", "有效期限"}.issubset(heads):
            continue
        group = next(
            (
                key
                for key in ["证书名称", "许可等级", "资质等级", "许可范围", "认证事项范围"]
                if key in heads
            ),
            None,
        )
        if not group:
            continue
        found = True
        last = table._tbl
        template = table.rows[1]
        rows = [template]
        matching = [c for c in certs if _category(c) == group and c.status == "approved"]
        valid = []
        for c in matching:
            issue = validity_issue(c, deadline)
            if issue:
                last = M.insert_paragraph_after(doc, last, todo(c.name + "：" + issue))._p
            else:
                valid.append(c)
        if not valid:
            ctx.notes.append(f"资质表（{group}）无已选用的有效证书，请核对是否适用")
            continue
        while len(rows) < len(valid):
            rows.append(_row(table, template, rows[-1]))
        for row, c in zip(rows, valid):
            fields = {
                "企业名称": k.name,
                "证书注册号": c.number,
                "证书编号": c.number,
                "证书名称": c.name,
                "认证时间": c.valid_from,
                "认证机构": c.issuer,
                "发证机关": c.issuer,
                "认证事项范围": c.scope,
                "许可范围": c.scope,
                "资质类别": c.scope,
                "许可类别": c.scope,
                "资质等级": c.level,
                "许可等级": c.level,
                "有效期限": certificate_validity(c),
            }
            for head, cell in zip(heads, M.distinct_cells(row)):
                if head in fields:
                    M.set_cell_text(cell, ctx.need(fields[head], c.name + head))
            last = insert_scans(ctx, doc, last, c.attachments, c.name)
    return found


def supplements(doc, ctx):
    k = ctx.profile
    data = k.bid_context.get("commercial", {})
    anchor = M.find_paragraph(doc, r"商务评分标准.*支撑材料", 400)
    if anchor is not None:
        last = anchor._p
        items = score_items(ctx.trm, ctx.pkg)
        if not items:
            M.insert_paragraph_after(doc, last, todo("适用的商务评分细则与支撑材料"))
        shown = set()
        for n, item in enumerate(items, 1):
            key = item["key"]
            ids = data.get("support", {}).get(key, [])
            if not ids and key in data.get("checked", []):
                continue
            last = M.insert_heading_after(doc, last, f"2.{n} {item['element']}", level=3)._p
            if not ids:
                last = M.insert_paragraph_after(
                    doc, last, todo("商务评分核对：" + item["element"])
                )._p
            for cid in ids:
                if cid in shown:
                    name = next((c.name for c in k.certificates if c.id == cid), "")
                    last = M.insert_paragraph_after(doc, last, f"参见前附证明《{name}》")._p
                else:
                    last = _proof(doc, last, ctx, cid, "商务评分证明")
                    shown.add(cid)
    change = M.find_paragraph(doc, r"^(?:\d+[.．、])?企业名称变更", 400)
    tax = M.find_paragraph(doc, r"^(?:\d+[.．、])?小规模纳税人官方证明", 400)
    if change is not None:
        reason = data.get("name_change")
        last = M.insert_paragraph_after(
            doc, change._p, reason or todo("企业更名情况及证明抬头一致性")
        )._p
        if reason and reason != "无":
            _proof(doc, last, ctx, data.get("change_proof"), "更名证明")
        nxt = M.find_paragraph(doc, r"^\d+[.．、]", 400, after=change)
        if nxt is not None:
            nxt.paragraph_format.page_break_before = True
    if tax is not None:
        kind = data.get("tax")
        if kind == "general":
            last = M.insert_paragraph_after(doc, tax._p, "不适用（一般纳税人）")._p
            if data.get("tax_proof"):
                other = M.find_paragraph(doc, r"^\d+[.．、]其他$", after=tax)
                if other is not None:
                    _proof(doc, other._p, ctx, data["tax_proof"], TAX[kind])
                else:
                    M.insert_paragraph_after(doc, last, todo("一般纳税人证明独立附录位置"))
        elif kind in TAX:
            _proof(doc, tax._p, ctx, data.get("tax_proof"), TAX[kind])
        else:
            M.insert_paragraph_after(doc, tax._p, todo("本包纳税人身份与税率优惠适用性"))
