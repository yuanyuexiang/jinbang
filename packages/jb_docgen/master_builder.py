"""母版驱动装配：在招标文件"文件格式"章的商务段/技术段切片上原位填空，产出与国网格式一致的投标文件。

与 builder（自建版式）的分工：本模块只在"母版可用"时装配；某一段找不到或装配异常，generate()
退回 builder 自建版式并写入 notes。事实字段仍只来自档案/TRM，缺失写【待补充】（导出阻断不变）。

填充策略（对应 docs/国网真实招标文件结构分析.md §3.3/§6 的实测版式）：
- 段落：第六章原文 pattern（builder.fill_blanks）+ "标签：" 行补值（master.label_subs），跨 run 先合并；
- 表格：标签|值 式表（基本情况表）按标签填右格；清单式表（偏差/业绩/人员/认证/技术参数）按表头关键词映射列，
  不够的行克隆模板行；多本规范书时整表克隆；
- 扫描件：按格式块标题锚点插图（知识库附件），无图写【待补充】；写作 Agent 草稿与话术插到对应标题后。
"""
from __future__ import annotations

import copy
import os
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from jb_kb.selection import certificate_validity

from . import commercial_document as forms
from . import master as M
from .builder import (
    TECHNICAL_HEADER,
    TECHNICAL_ROW,
    GenContext,
    append_spec_responses,
    fill_blanks,
    iter_markdown,
    narrative_reference,
    review_technical_deviation,
    spec_label,
    technical_caption,
    technical_fields,
    technical_rows,
)
from .commercial import deviation
from .cover import shared
from .evidence import certificates_for, general_certificates, insert_credit
from .evidence import insert_scans as _insert_scans
from .financials import fill as _fill_financials
from .financials import reports
from .placeholders import todo
from .techparams import TechParamResult, fill_spec, product_for_spec
from .techparams import star_text as _star

_ANY = re.compile(r"^[\s\S]+$")


def _s(v) -> str:
    return "" if v is None else str(v)


def _wan(v) -> str:
    if v is None:
        return ""
    num = int(v) if isinstance(v, float) and v.is_integer() else v
    return f"{num}万元"


# ---------- 段落填空 ----------

def _labels(ctx: GenContext) -> dict[str, str]:
    k, p, b = ctx.profile, ctx.pkg, ctx.trm
    proj = p.project_name or b.batch_name
    raw = {
        "投标人名称": k.name, "应答人名称": k.name, "投标人": k.name, "应答人": k.name, "单位名称": k.name,
        "地址": k.address, "单位地址": k.address, "注册地址": k.address,
        "电话": k.phone, "联系电话": k.phone, "联系人": k.contact, "网址": k.website,
        "授权代表姓名": k.authorized_rep, "授权代表职务": k.authorized_rep_title,
        "法定代表人（单位负责人）或授权代表": k.authorized_rep or k.legal_person,
        "项目名称": proj,
        "项目编号": p.demand_details.get("采购项目编号") or b.batch_no,
        "采购项目编号": p.demand_details.get("采购项目编号", ""),
        "招标编号": b.batch_no, "采购编号": b.batch_no,
        "项目单位": p.project_unit,
        "分标编号": p.sub_no, "分标": p.sub_no, "分标名称": p.sub_name, "货物类别": p.sub_name,
        "包号": p.pkg_no, "包名称": p.pkg_name or p.demand_details.get("包名称"),
        "分包编号": p.pkg_no, "分包": p.pkg_no,
        "员工总人数": _s(k.staff_total), "统一社会信用代码": k.credit_code,
    }
    return {key: v for key, v in raw.items() if v or key in _COMPANY_LABELS}


# 企业事实标签：值来自企业资料（页面可补），缺失时写【待补充】而不是留白；采购侧标签保持原样。
_COMPANY_LABELS = frozenset((
    "投标人名称", "应答人名称", "投标人", "应答人", "单位名称", "地址", "单位地址", "注册地址",
    "电话", "联系电话", "联系人", "网址", "授权代表姓名", "授权代表职务",
    "法定代表人（单位负责人）或授权代表", "员工总人数", "统一社会信用代码",
))


def _subs(ctx: GenContext) -> list:
    return [(_ANY, lambda m: fill_blanks(m.group(0), ctx))] + M.label_subs(
        _labels(ctx), missing=lambda label: todo(f"企业{label}"))


# ---------- 扫描件 ----------


def _cover(ctx: GenContext, kind: str) -> list[tuple[str, bool]]:
    p, b = ctx.pkg, ctx.trm
    return [
        ("投标文件" if b.terminology == "投标" else "应答文件", True),
        (ctx.need(b.batch_name, "采购批次名称"), True),
        (f"（{kind}）", True),
        (f"项目名称：{ctx.need(p.project_name or b.batch_name, '项目名称')}", False),
        (f"{'招标编号' if b.terminology == '投标' else '采购编号'}：{ctx.need(b.batch_no, '招标编号')}", False),
        *([(f"采购项目编号：{p.demand_details['采购项目编号']}", False)]
          if p.demand_details.get('采购项目编号') else []),
        (f"分标编号：{p.sub_no}".strip(), False),
        (f"分标名称：{p.sub_name}".strip(), False),
        (f"包号：{p.pkg_no}", False),
        (f"包名称：{ctx.need(p.pkg_name or p.demand_details.get('包名称'), '包名称')}", False),
        (f"投标人：{ctx.need(ctx.profile.name, '投标人名称')}（盖单位章）", False),
        ("法定代表人（单位负责人）或其授权代表人：　　　　（签字）", False),
        ("日期：　　　　年　　月　　日", False),
    ]


# ---------- 商务文件 ----------

def _fill_basic_info(doc, ctx: GenContext) -> None:
    k = ctx.profile
    t = M.find_table(doc, ["投标人名称", "应答人名称", "单位名称", "单位地址及邮编", "注册地址", "统一社会信用代码", "成立时间"], min_hits=2)
    if t is None:
        return
    cap = _wan(k.registered_capital_wan)
    M.set_kv_cells(t, {
        "投标人名称": k.name, "应答人名称": k.name, "单位名称": k.name,
        "注册地址": k.address, "单位地址及邮编": k.address, "单位地址": k.address,
        "联系人": k.contact, "电话": k.phone, "网址": k.website, "E-mail": k.email,
        "单位性质": k.company_type, "开户银行及账号": k.bank,
        "成立时间": k.founded, "统一社会信用代码": k.credit_code,
        "注册资金": cap, "注册资本": cap, "开户银行": k.bank, "经营范围": k.business_scope,
        "高级职称人员": _s(k.senior_engineers), "中级职称人员": _s(k.engineers),
        "员工总数": ctx.need(_s(k.staff_total), "企业员工总数及统计日期"),
        "其中：技术人员数": ctx.need(_s(k.staff_technical), "企业技术人员数及统计日期"),
        "高级工程师": ctx.need(_s(k.senior_engineers), "企业高级工程师人数"),
        "工程师": ctx.need(_s(k.engineers), "企业工程师人数"),
        "注册资金（万元）": cap,
        "企业资质等级": '；'.join(f'{c.name}：{c.level}' for c in general_certificates(k)
                                if '资质' in c.name and c.level),
        "助理工程师": _s(k.assistant_engineers), "技术员": _s(k.technicians),
        **{label: (f'不适用（{value.reason}）' if value.not_applicable and value.reason
                   else value.value) for label, value in k.registration.items()},
        "法定代表人（单位负责人）": k.legal_person, "法定代表人": k.legal_person, "技术负责人": k.legal_or_admin,
    }, row_scoped={"法定代表人": {"姓名": k.legal_person}, "技术负责人": {"姓名": k.legal_or_admin}},
        # 下列三项沿用表后"未核实字段"的集中标记，其余映射字段缺失时在格内写【待补充】。
        missing=lambda label: None if label in ('企业资质等级', '助理工程师', '技术员')
        else todo(f"企业基本情况表：{label}"))
    forms.officers(t, ctx)
    if any(getattr(k, field) is not None for field in ('staff_total', 'staff_technical', 'senior_engineers', 'engineers')):
        M.insert_paragraph_after(doc, t._tbl,
                                 '人员统计日期：' + (k.staff_as_of or todo('企业人员统计日期'))
                                 + '；统计依据：' + (k.staff_source or todo('企业人员统计依据')))
    # 此类母版还包含未结构化的管理信息，不能把未填空表当成已完成。
    remaining = []
    for row in t.rows:
        cells = M.distinct_cells(row)
        for i, cell in enumerate(cells[:-1]):
            key = M.norm(cell.text).rstrip('：:')
            if key in ('主管部门', '批准部门', '批准文号', '企业资质等级', '助理工程师', '技术员') and not cells[i + 1].text.strip():
                remaining.append(key)
    if remaining:
        M.insert_paragraph_after(doc, t._tbl, todo('企业基本情况表未核实字段：' + '、'.join(remaining)))
    owners = M.find_table(doc, ['股东或上级管理单位名称', '出资金额', '出资比例'], min_hits=3, head_rows=1)
    if owners is not None and M.data_rows(owners):
        if k.shareholders:
            M.fill_by_header(owners, [{'name': x.name, 'amount': _wan(x.amount_wan) or todo(f'{x.name}出资金额'),
                                      'ratio': f'{x.ratio:g}%' if x.ratio is not None else todo(f'{x.name}出资比例'),
                                      'control': {True:'是', False:'否'}.get(x.controlling, todo(f'{x.name}股东是否控股'))}
                                     for x in k.shareholders],
                             [('股东或上级管理单位名称', 'name'), ('出资金额', 'amount'), ('出资比例', 'ratio'), ('是否控股', 'control')])
        else:
            M.insert_paragraph_after(doc, owners._tbl, todo('股东或上级管理单位名称、出资金额及出资比例'))
        forms.equity(doc, owners, ctx)


def _cert_section(ctx: GenContext, doc, anchor_el, title: str, certs: list):
    last = M.insert_heading_after(doc, anchor_el, title, level=3)._p
    if not certs:
        return M.insert_paragraph_after(doc, last, todo(f"{title}"))._p
    for c in certs:
        line = c.name + f"（{certificate_validity(c) or todo(c.name + '有效期')}）"
        last = M.insert_paragraph_after(doc, last, line)._p
        last = _insert_scans(ctx, doc, last, c.attachments, c.name)
    return last


def _major_heading(paragraph, text):
    if re.match(r'^（[一二三四五六七八九十]+）(?:法定代表人|商务偏差表|技术偏差表|专项响应文件|基本资料|'
                r'资质证书|财务状况|股权关系|相关承诺函件|补充材料|项目团队情况)', text):
        M.mark_heading(paragraph, 1)
        return True
    if text in ('基本资料', '相关承诺函件'):
        M.mark_heading(paragraph, 1)
        return True
    return False


def _commercial_headings(doc, format_blocks) -> None:
    """恢复长商务格式标题的层级；短标题抽取结果不能充当完整章节目录。"""
    titles = {M.norm(block.title) for block in format_blocks}
    topics = (
        '法定代表人身份证明', 'ISO系列认证证书', '安全生产许可证', '建筑业企业资质证书',
        '其他资格证书', '特定关系公司响应合法性承诺函', '采购人、招标代理机构与响应供应商三方约定',
        '供应商参与国家电网有限公司投标行为“十不准”承诺书', '小规模纳税人官方证明材料',
        '已标价的工程量清单或预算或报价明细表', '公章对响应专用章授权书',
        '法定代表人（单位负责人）授权委托书', '商务偏差表', '响应保证保险格式',
        '响应保证金', '响应保证金银行保函格式', '汇款凭证', '银行基本账户证明扫描件',
        '响应供应商与国家电网公司系统人员关系说明', '响应供应商基本情况表',
        '企业法人营业执照', '有效的税务登记证明',
        '符合采购文件响应供应商资格要求的证明文件',
        '符合第一章响应供应商资格要求的证明文件', '查询报告及截图', '财务状况',
        '采购文件“响应供应商须知前附表附件', '企业名称变更', '联合体协议书',
        'XX年财务信息审核结果凭证单', '公章对投标专用章授权书',
    )
    for paragraph in doc.paragraphs:
        # 章名后的条件和填报说明保留在正文，避免整段说明被收进目录域。
        match = re.match(r'^((?:（一）法定代表人.*授权委托书|2[.．]联合体协议书|'
                         r'3[.．]企业名称变更|4[.．]小规模纳税人官方证明材料))'
                         r'(（(?:如|若).+)$', paragraph.text.strip())
        if match and len(match[2]) > 30 and M.fill_paragraph(
                paragraph, [(re.compile(re.escape(match[2])), '')]):
            M.insert_paragraph_after(doc, paragraph._p, match[2])
        text = M.norm(paragraph.text)
        if _major_heading(paragraph, text):
            continue
        match = re.match(r'^(\d+(?:\.\d+)*)[.．、]?\s*(.+)$', text)
        title = match[2] if match else text
        # 只匹配明确的格式名称，不能把保险条款、填表说明等编号正文提升为标题。
        known = title in titles or any(
            title == topic or title.startswith(topic + '（') or title.startswith(topic + '(')
            for topic in topics
        ) or title.startswith('采购文件“响应供应商须知前附表附件')
        if not known:
            continue
        level = min(3, 2 + match[1].count('.')) if match else 2
        M.mark_heading(paragraph, level)


def build_commercial(ctx: GenContext, master_path: str, out_path: str) -> bool:
    doc = M.carve(master_path, "commercial")
    if doc is None:
        ctx.notes.append("母版未切出商务文件段，商务文件退回自建版式")
        return False
    k = ctx.profile
    reference = k.bid_context.get('commercial_evidence', {})
    M.prepare_composition(doc)
    M.remove_guidance(doc)
    from .optional_sections import apply_optional_sections
    apply_optional_sections(doc, ctx)
    forms.authorization(doc, ctx)
    forms.letters(doc, ctx)
    _commercial_headings(doc, ctx.trm.format_blocks)
    M.fill_all(doc, _subs(ctx))
    _fill_basic_info(doc, ctx)

    t = M.find_table(doc, ["条目号", "条款", "偏差说明"])
    if t is not None:
        M.fill_by_header(t, [{"item": "/", "req": "/", "resp": "/", "note": deviation(ctx, "business")}],
                         [("条目", "item"), ("招标文件条款|采购文件条款", "req"),
                          ("投标文件条款|应答文件条款|响应文件条款", "resp"),
                          ("偏差说明", "note")])

    from .relationships import apply_master
    apply_master(doc, ctx)

    fin_tbl = _fill_financials(doc, ctx)
    if fin_tbl is not None:
        last = fin_tbl._tbl
        if k.financials:
            for n, (year, f, na) in enumerate(reports(ctx.trm, k), 1):
                if na:
                    continue
                if not f:
                    last = M.insert_paragraph_after(doc, last, todo(f"{year}年度审计报告缺失或重复"))._p
                    continue
                last = M.insert_heading_after(doc, last, f"{n}. {year}年度比较数据（非独立审计）" if f.report_kind == "comparative" else f"{n}. 审计报告{year}年度", level=2)._p
                ids = reference.get('financial_' + f.year.rstrip('年'), f.attachments)
                last = _insert_scans(ctx, doc, last, ids, f"{f.year}年度审计报告")
        else:
            M.insert_paragraph_after(doc, last, todo("近三年财务审计报告"))

    has_tables = forms.qualifications(doc, ctx)
    biz = certificates_for(k, "business")
    tax = certificates_for(k, "tax")
    system = certificates_for(k, "system")
    other = certificates_for(k, "other")
    p = M.find_paragraph(doc, r"^(企业法人|企业)?营业执照", max_len=60)
    if p is not None:
        _insert_scans(ctx, doc, p._p, reference.get('business_license',
                      [a for c in biz for a in c.attachments]), "营业执照")
    p = M.find_paragraph(doc, r"^有效的税务登记证明", max_len=40)
    if p is not None:
        _insert_scans(ctx, doc, p._p, reference.get('tax_license',
                      [a for c in tax for a in c.attachments]), "税务登记证明")
    p = M.find_paragraph(doc, r"^(6\.1|\d\.\d)?符合.*资格要求的证明文件", max_len=60)
    if p is not None and not has_tables:
        if 'qualification' in reference:
            _insert_scans(ctx, doc, p._p, reference['qualification'], '企业资质与认证证明')
        else:
            last = _cert_section(ctx, doc, p._p, "企业资质等级证书", other)
            _cert_section(ctx, doc, last, "企业管理体系认证证书", system)
    p = M.find_paragraph(doc, r"查询报告及截图", max_len=40)
    if p is not None:
        last = p._p
        if 'credit' in reference:
            _insert_scans(ctx, doc, last, reference['credit'], '信用查询报告及截图')
        else:
            insert_credit(ctx, doc, last)
    p = M.find_paragraph(doc, r"^基本账户证明", max_len=30)
    if p is not None:
        bank = certificates_for(k, "bank")
        bank_ids = reference.get('bank', [a for c in bank for a in c.attachments])
        if bank_ids:
            # 已有实件时移除母版的粘贴位置提示，避免大图后提示独占一页。
            node = p._p.getnext()
            while node is not None and node.tag == qn('w:p'):
                paragraph = Paragraph(node, doc._body)
                text = paragraph.text.strip()
                if re.match(r'^\d+[.．、]', text):
                    break
                following = node.getnext()
                if (text.lstrip('（(').startswith('此处粘')
                        and '基本存款账户信息' in text):
                    if node.xpath('.//w:sectPr'):
                        paragraph.clear()
                    else:
                        node.getparent().remove(node)
                node = following
        _insert_scans(ctx, doc, p._p, bank_ids, "银行基本账户证明")
    forms.supplements(doc, ctx)
    for key, pattern, title in (
        ('scoring', r'商务评分标准.*支撑材料', '商务评分支撑材料'),
        ('name_change', r'企业名称变更', '企业名称变更证明'),
    ):
        anchor = M.find_paragraph(doc, pattern, max_len=400)
        ids = reference.get(key) if not k.bid_context.get('commercial') else []
        if key == 'name_change' and 'commercial' not in k.bid_context and not ids:
            ids = k.name_change_attachments
        if anchor is not None and ids:
            _insert_scans(ctx, doc, anchor._p, ids, title)

    if not M.has_cover(doc) and not shared(doc, master_path, ctx, "商务文件"):
        M.prepend_cover(doc, _cover(ctx, "商务文件"))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    doc.save(out_path)
    return True


# ---------- 技术文件 ----------

_PARAM_COLS = [("名称|参数", "name"), ("单位", "unit"), ("要求值|需求值|表述", "req"), ("保证值|响应", "resp")]
_PARAM_HEADER = ["序号", "参数名称", "单位", "项目需求值或表述", "投标人保证值"]


def _param_records(sd, r: TechParamResult) -> list[dict]:
    return [{"name": row.name, "unit": row.unit, "req": _star(row),
             "resp": resp.response} for row, resp in zip(sd.param_rows, r.responses)]


def _fill_params(doc, ctx: GenContext, results: list[TechParamResult]):
    """填技术特性参数表；返回参数区最后一个元素（规范书逐条响应接在其后）。"""
    if ctx.pkg.uses_quote_spec:
        from .quote_response import append_quote_response

        heading = M.find_paragraph(doc, r"^(?:\d+[.．、])?技术特性参数表")
        if heading is None:
            heading = M.insert_heading_after(doc, M.last_body_element(doc), "技术特性参数表", level=2)
        anchor = heading._p
        following = anchor.getnext()
        if following is not None and following.tag == qn("w:p"):
            text = M.norm(Paragraph(following, doc._body).text)
            if re.match(r"^按照技术规范书的要求[，,]逐条进行响应", text):
                anchor = following
        return append_quote_response(doc, anchor, ctx)
    specs = list(zip(ctx.pkg.spec_docs, results))
    tpl = M.find_table(doc, ["要求值", "保证值"]) or M.find_table(doc, ["需求值", "保证值"])
    if tpl is None:
        source_section = M.find_paragraph(doc, r"^\d+[.．、].*采购文件.*技术规范书.*其他应提交")
        if source_section is not None and not any(sd.param_rows for sd, _ in specs):
            return source_section._p
        p = M.find_paragraph(doc, r"技术特性参数表|技术参数")
        last = p._p if p is not None else M.last_body_element(doc)
        for sd, r in specs:
            last = M.insert_heading_after(doc, last, f"技术规范书 {spec_label(ctx.pkg, sd)}", level=2)._p
            if sd.param_rows:
                rows = [[str(i + 1), x["name"], x["unit"], x["req"], x["resp"]] for i, x in enumerate(_param_records(sd, r))]
                last = M.insert_table_after(doc, last, _PARAM_HEADER, rows)._tbl
            else:
                last = M.insert_paragraph_after(doc, last, narrative_reference(ctx, sd))._p
        return last
    pristine = copy.deepcopy(tpl._tbl)
    last = tpl._tbl
    for i, (sd, r) in enumerate(specs):
        if i == 0:
            t = tpl
            prev = tpl._tbl.getprevious()
            if prev is not None and len(specs) > 1:
                M.insert_paragraph_after(doc, prev, f"技术规范书 {spec_label(ctx.pkg, sd)}", bold=True)
        else:
            last = M.insert_paragraph_after(doc, last, f"技术规范书 {spec_label(ctx.pkg, sd)}", bold=True)._p
            new = copy.deepcopy(pristine)
            last.addnext(new)
            t = Table(new, tpl._parent)
        last = t._tbl
        if sd.param_rows:
            if not M.fill_by_header(t, _param_records(sd, r), _PARAM_COLS):
                rows = [[str(j + 1), x["name"], x["unit"], x["req"], x["resp"]] for j, x in enumerate(_param_records(sd, r))]
                last = M.insert_table_after(doc, last, _PARAM_HEADER, rows, like=t)._tbl
        else:
            last = M.insert_paragraph_after(doc, last, narrative_reference(ctx, sd))._p
    return last


# 仅在技术偏差表的表头区域替换这三项。其他标签只用来确定字段边界。
_CAPTION_KEYS = ("采购项目名称", "招标项目名称", "项目名称", "分标名称", "包号",
                 "项目编号", "采购项目编号", "招标编号", "采购编号", "分标编号", "包名称",
                 "项目单位", "投标人名称", "应答人名称", "响应供应商名称", "供应商名称", "日期",
                 "投标人", "应答人", "响应供应商", "签字", "签章", "备注", "说明", "联系人", "电话")
_CAPTION_LABEL = re.compile("(" + "|".join(r"\s*".join(k) for k in _CAPTION_KEYS) + r")\s*[:：]")


def _caption_slots(text):
    labels = list(_CAPTION_LABEL.finditer(text))
    for i, match in enumerate(labels):
        key = M.norm(match[1])
        if key.endswith("项目名称"):
            key = "项目名称"
        if key not in ("项目名称", "分标名称", "包号"):
            continue
        start = match.end()
        end = labels[i + 1].start() if i + 1 < len(labels) else len(text)
        raw = text[start:end]
        # 不把同段的下一行、附注或非目标标签当成旧值一起覆盖。
        suffix = re.search(r"[\r\n]|[（(](?:盖章|签字|签章|加盖|填写|如有)|"
                           r"[，,；;\t　 ]+[^，,；;：:\s]{1,16}[：:]", raw)
        if suffix:
            raw = raw[:suffix.start()]
        # 保留分隔空格、制表符、手动换行及标点。空标签在冒号后直接补值。
        value = raw.rstrip(" \t\r\n\u3000，,、；;。")
        if value.strip():
            start += len(value) - len(value.lstrip())
        yield key, start, match.end() + len(value)


def _caption_paragraphs(doc, table, index):
    for node in table._tbl.itersiblings(preceding=True):
        if node.tag != qn("w:p"):
            break
        p = Paragraph(node, doc._body)
        text = M.norm(p.text)
        if "技术偏差表" in text:
            yield p
            break
        if "商务偏差表" in text:
            break
        if text and not _CAPTION_LABEL.search(text) and not re.search(r"逐[条项]|^说明|^注[：:]", text):
            break
        yield p
    for row in table.rows[:index]:
        for cell in M.distinct_cells(row):
            yield from cell.paragraphs


def _fill_caption(paragraphs, ctx):
    slots = [(p, list(_caption_slots(p.text))) for p in paragraphs]
    if not any(fields for _, fields in slots):
        return
    values = technical_fields(ctx)
    for p, fields in slots:
        # 逆序修改，前一个字段的偏移量不受后面替换长度的影响。
        for key, start, end in reversed(fields):
            ctx.technical_labels[key] = values[key]
            if p.text[start:end] != values[key]:
                pattern = re.compile(rf"(?<=\A[\s\S]{{{start}}})[\s\S]{{{end - start}}}")
                M.fill_paragraph(p, [(pattern, lambda _, v=values[key]: v)])


def _technical_header(table):
    headers = (
        ('序号',),
        ('采购文件条目号', '招标文件条目号', '对应条款', '偏差事项'),
        ('采购文件条款', '招标文件条款', '采购文件要求', '招标文件要求'),
        ('响应文件条款', '投标文件条款', '应答文件条款', '投标文件响应',
         '应答文件响应', '响应文件响应', '投标响应'),
        ('偏差说明',),
    )
    for index, row in enumerate(table.rows[:3]):
        labels = [M.norm(c.text) for c in M.distinct_cells(row)]
        if len(labels) == 5 and all(v in names for v, names in zip(labels, headers)):
            return index
    return None


def _technical_tables(doc):
    for table in doc.tables:
        index = _technical_header(table)
        if index is None:
            continue
        # 采购文件可能在技术段同时附上同列名的商务表样。
        for node in table._tbl.itersiblings(preceding=True):
            if node.tag != qn("w:p"):
                break
            heading = M.norm(Paragraph(node, doc._body).text)
            if "技术偏差表" in heading:
                break
            if "商务偏差表" in heading:
                index = None
                break
        if index is not None:
            yield table, index


def _technical_issue(ctx, message):
    if message not in ctx.technical_issues:
        ctx.technical_issues.append(message)
        ctx.notes.append(message)


def _fill_deviation(doc, results: list[TechParamResult], ctx: GenContext) -> None:
    """规范 001 只填原表第一行，偏差明细和风险保留在系统审查记录。"""
    review_technical_deviation(ctx, results)
    matches = list(_technical_tables(doc))
    if len(matches) > 1:
        _technical_issue(ctx, "发现多张技术偏差表，请核对母版中的重复表格")
        return
    if not matches:
        if M.find_table(doc, ["偏差说明", "偏差事项", "偏差表"], min_hits=1) is not None:
            _technical_issue(ctx, "技术偏差表列结构与五列格式不一致，请核对原表")
            return
        heading = M.find_paragraph(doc, r"技术偏差表")
        anchor = heading._p if heading is not None else M.last_body_element(doc)
        if anchor is None:
            anchor = doc.add_heading("技术偏差表", level=2)._p
        elif heading is None:
            anchor = M.insert_heading_after(doc, anchor, "技术偏差表")._p
        # 母版只有标题和待填标签时，复用原来的标签行。
        labels = []
        for node in anchor.itersiblings():
            if node.tag != qn("w:p"):
                break
            p = Paragraph(node, doc._body)
            if p.text.strip() and not _CAPTION_LABEL.search(p.text):
                break
            if _CAPTION_LABEL.search(p.text):
                labels.append(p)
                anchor = node
        if not labels:
            ctx.technical_labels = technical_fields(ctx)
            anchor = M.insert_paragraph_after(doc, anchor, technical_caption(ctx.technical_labels))._p
        table = M.insert_table_after(doc, anchor, TECHNICAL_HEADER, technical_rows())
        index = 0
    else:
        table, index = matches[0]
    ctx.technical_row_count = len(table.rows)
    paragraphs = list(_caption_paragraphs(doc, table, index))
    _fill_caption(paragraphs, ctx)
    instructions = [p.text for p in paragraphs] + [c.text for r in table.rows for c in M.distinct_cells(r)]
    if any(re.search(r"逐[条项].{0,6}(?:响应|应答|填写|填报)", M.norm(s)) for s in instructions):
        message = "技术偏差表含逐条填写要求，请核对固定声明“无偏差”与采购文件的要求。"
        if message not in ctx.notes:
            ctx.notes.append(message)
    target = table.rows[index + 1] if index + 1 < len(table.rows) else None
    cells = M.distinct_cells(target) if target is not None else []
    if (len(cells) != 5 or target._tr.xpath('.//w:vMerge | .//w:tbl | ' + M._CELL_PROTECTED)
            or any(len(c.paragraphs) != 1 or '声明' in c.text for c in cells)):
        _technical_issue(ctx, "技术偏差表首行缺失、合并或含受保护内容，请核对原表")
        return
    for cell, value in zip(cells, TECHNICAL_ROW):
        if cell.text == value:
            continue
        p = cell.paragraphs[0]
        if p.text:
            M.fill_paragraph(p, [(_ANY, lambda _, v=value: v)])
        elif p.runs:
            p.runs[0].text = value
        else:
            p.add_run(value)


def technical_deviation_issues(doc, ctx: GenContext) -> list[str]:
    """在排版和目录处理结束后，从保存的 Word 重新核对目标表及其上方字段。"""
    if ctx.technical_issues:
        return list(ctx.technical_issues)
    matches = list(_technical_tables(doc))
    if len(matches) != 1:
        return ["技术偏差表缺失、重复或表头发生变化，请核对技术文件"]
    table, index = matches[0]
    issues = []
    if len(table.rows) != ctx.technical_row_count:
        issues.append("技术偏差表行数发生变化，请核对留白及声明")
    row = table.rows[index + 1] if len(table.rows) > index + 1 else None
    if row is None or tuple(c.text for c in M.distinct_cells(row)) != TECHNICAL_ROW:
        issues.append("技术偏差表首行与规定的 1｜/｜/｜/｜无偏差 不一致")
    fields = {}
    for p in _caption_paragraphs(doc, table, index):
        for key, start, end in _caption_slots(p.text):
            fields.setdefault(key, set()).add(p.text[start:end])
    for key, value in ctx.technical_labels.items():
        if fields.get(key) != {value}:
            issues.append(f"技术偏差表{key}与当前项目或所选包不一致，请核对")
    return issues


def _fill_performances(doc, ctx: GenContext) -> None:
    k = ctx.profile
    # 产品型式是该历史合同的事实，只取业绩记录本身；本次投标产品型号不能代填。
    recs = [{"model": x.product_model or x.material_category or todo(f"{x.project} 供货产品型式"),
             "project": x.project, "buyer": x.buyer or todo("买方"),
             "amount": _wan(x.amount_wan) or todo("合同金额"), "done": x.commissioned_date or todo("投运时间"),
             "signed": x.signed_date or todo(f"历史业绩《{x.project}》签约日期"), "voltage": x.voltage_level or None,
             "contact": x.contact or todo(f"{x.project} 联系人及电话"),
             "evidence": "/".join(x.evidence), "remark": "",
             "scope": x.service_scope or todo(f"{x.project} 服务范围"),
             "period": x.service_period or todo(f"{x.project} 服务起止时间"),
             "progress": x.progress or todo(f"{x.project} 当前进度"),
             "staff": x.staffing or todo(f"{x.project} 服务人员高峰及平均人数")}
            for x in k.performances]
    colmap = [("产品型式|物料|产品名称|设备", "model"), ("工程名称|项目名称", "project"),
              ("项目单位|项目法人|买方|采购人|用户|业主", "buyer"), ("金额|规模", "amount"), ("投运|验收|完成|交货", "done"),
              ("服务范围", "scope"), ("服务期间", "period"), ("目前进度", "progress"),
              ("服务人员人数", "staff"),
              ("签约|签订|合同日期|合同时间", "signed"), ("电压", "voltage"), ("联系", "contact"),
              ("证明|支撑|附件", "evidence"), ("备注", "remark")]
    t = (M.find_table(doc, ["项目法人", "服务范围", "服务期间"], min_hits=3)
         or M.find_table(doc, ["工程名称", "投运时间", "产品型式"])
         or M.find_table(doc, ["项目名称", "合同金额", "项目单位", "业绩"], min_hits=3))
    if t is not None and (not recs or M.fill_by_header(t, recs, colmap)):
        last = t._tbl
    else:
        p = M.find_paragraph(doc, r"业绩")
        last = M.insert_heading_after(doc, p._p if p is not None else M.last_body_element(doc), "供货及运行业绩表", level=2)._p
        last = M.insert_table_after(doc, last, ["序号", "项目名称", "买方", "签约时间", "金额（万元）", "证明材料"],
                                    [[str(i + 1), x["project"], x["buyer"], x["signed"], x["amount"], x["evidence"]]
                                     for i, x in enumerate(recs)], like=t)._tbl
    if not recs:
        M.insert_paragraph_after(doc, last, todo("业绩清单及合同/发票扫描件"))
        return
    for x in k.performances:
        last = M.insert_heading_after(doc, last, x.project, level=3)._p
        if x.attachments:
            last = _insert_scans(ctx, doc, last, x.attachments, f"{x.project} 业绩证明")
        else:
            for ev in x.evidence or ["合同", "发票"]:
                last = M.insert_paragraph_after(doc, last, f"{ev}：{todo(f'{x.project} 的{ev}扫描件')}")._p


def _fill_personnel(doc, ctx: GenContext) -> None:
    k = ctx.profile
    colmap = [("姓名", "name"), ("现担任职务|职务/职称", "title"), ("^职务$", "role"),
              ("职称", "title"), ("专业", "major"), ("学历", "education"),
              ("证号", "number"), ("级别", "grade"), ("资格|证书|证明", "cred"),
              ("层级", "tier"), ("岗位", "post"), ("工作经历|经历|年限", "exp"),
              ("通讯|电话|联系", "contact"), ("备注", "remark")]
    t = M.find_table(doc, ["岗位", "姓名", "职称", "层级", "现担任职务", "拟委任"])
    fields = M.header_fields(t, colmap) if t is not None else set()
    recs = []
    def assignment(person):
        saved = k.bid_context.get("reference_assignments", {}).get(person.id, {})
        member = next((m for m in k.bid_context.get("team", {}).get("members", [])
                       if m.get("person_id") == person.id and person.id), {})
        role = saved.get("role") or member.get("role")
        tier = saved.get("tier") or (("项目负责人" if role == "项目负责人"
                                      else "其他主要人员") if role else None)
        return role, tier

    def dated(value, as_of):
        def day(text):
            match = re.search(r"(\d{4})[-年/.](\d{1,2})[-月/.](\d{1,2})", text or "")
            return tuple(map(int, match.groups())) if match else None
        target = day(ctx.trm.key_terms.bid_deadline or ctx.trm.key_terms.bid_deadline_text)
        return value if target is not None and day(as_of) == target else None

    for x in k.personnel:
        title = x.title or todo(f"{x.name}职称")
        role, tier = assignment(x)
        # 岗位只写本包已确认的安排；不能沿用格式表预填的岗位（那会把未安排的人写成"技术总负责人"）。
        recs.append({"name": x.name, "title": title if "name" in fields else f"{x.name}（{title}）",
                     "role": role or todo(f"{x.name} 本项目职务"),
                     "tier": tier or todo(f"{x.name} 本项目岗位及层级"),
                     "post": role or todo(f"{x.name} 本项目岗位"),
                     "major": x.major or None, "education": x.education or None,
                     "number": x.qualification_number or todo(f"{x.name} 资格证书编号"),
                     "grade": x.qualification_level or todo(f"{x.name} 资格证书级别"),
                     "cred": x.qualification_name or "、".join(x.credentials) or None,
                     "exp": todo(f"{x.name} 工作经历"),
                     "contact": todo(f"{x.name} 联系方式"), "remark": "", "_role": M.norm(role or "")})
    # 格式表按行预设岗位时：已确认该岗位的人排到对应行；无人安排的预设岗位明确标出，不静默删除。
    prescribed = [r for r in M.column_texts(t, colmap, "post") if r] if t is not None else []
    uncovered: list[str] = []
    if prescribed:
        order = {r: i for i, r in enumerate(prescribed)}
        recs.sort(key=lambda rec: order.get(rec["_role"], len(order)))
        covered = {rec["_role"] for rec in recs}
        uncovered = [r for r in prescribed if r not in covered]
    if t is not None and (not recs or M.fill_by_header(t, recs, colmap)):
        last = t._tbl
        if uncovered:
            last = M.insert_paragraph_after(
                doc, last, todo("格式表预设岗位尚未安排人员：" + "、".join(uncovered)))._p
    else:
        p = M.find_paragraph(doc, r"技术人员|项目经理|项目团队|主要人员")
        last = M.insert_heading_after(doc, p._p if p is not None else M.last_body_element(doc), "主要技术人员", level=2)._p
        last = M.insert_table_after(doc, last, ["序号", "姓名", "职务/职称", "专业", "证件材料"],
                                    [[str(i + 1), x.name, x.title or todo(f"{x.name}职称"), x.major, "、".join(x.credentials)]
                                     for i, x in enumerate(k.personnel)], like=t)._tbl
    if not recs:
        M.insert_paragraph_after(doc, last, todo("拟投入人员清单及七件套材料"))
        return
    resume = M.find_table(doc, ["姓名", "学历", "参加工作时间"], min_hits=3,
                          head_rows=3)
    resume_template = None
    if resume is not None:
        resume_template = copy.deepcopy(resume._tbl)
        last = resume._tbl.getprevious()
        resume._tbl.getparent().remove(resume._tbl)
    for x in k.personnel:
        last = M.insert_heading_after(doc, last, x.name,
                                      level=4 if resume_template is not None else 3)._p
        if resume_template is not None:
            element = copy.deepcopy(resume_template)
            last.addnext(element)
            personal = Table(element, doc._body)
            # 项目岗位只取本包已确认安排，不把企业职称当成项目职务。
            _, tier = assignment(x)
            age = dated(x.age, x.age_as_of)
            years = dated(x.working_years, x.working_years_as_of)
            M.set_kv_cells(personal, {
                "姓名": x.name,
                "层级": tier or todo(f"{x.name} 本项目岗位及层级"),
                "学历": x.education or todo(f"{x.name} 学历"),
                "性别": x.gender or todo(f"{x.name} 性别"),
                "年龄": str(age) if age is not None else todo(f"{x.name} 年龄及计算基准日"),
                "参加工作时间": x.first_employment or todo(f"{x.name} 参加工作时间"),
                "工作年限": f"{years:g}年" if years is not None else todo(f"{x.name} 工作年限及依据"),
            })
            last = element
            history = [{"project": record.project or todo(f"{x.name} 个人项目名称"),
                        "scale": record.scale or todo(f"{x.name} 个人项目规模"),
                        "period": record.period or todo(f"{x.name} 个人项目起止时间"),
                        "role": record.role or todo(f"{x.name} 个人项目技术职务"),
                        "awards": record.awards}
                       for record in x.project_experiences]
            if not history or not M.fill_by_header(personal, history, [
                ("项目名称", "project"), ("规模", "scale"), ("起止", "period"),
                ("技术职务", "role"), ("获奖", "awards"),
            ]):
                last = M.insert_paragraph_after(
                    doc, last, todo(f"{x.name} 主要资历及承担项目明细与证明材料")
                )._p
        if x.attachments:
            labels = k.bid_context.get("attachment_labels", {})
            groups = []
            for aid in x.attachments:
                label = labels.get(aid, "")
                if not groups or groups[-1][0] != label:
                    groups.append((label, []))
                groups[-1][1].append(aid)
            for label, ids in groups:
                if label:
                    last = M.insert_paragraph_after(doc, last, label, bold=True)._p
                last = _insert_scans(ctx, doc, last, ids, f"{x.name} {label or '证件材料'}")
        else:
            for c in (x.credentials or ["身份证", "学历证", "职称证书", "社保证明", "劳动合同"]):
                last = M.insert_paragraph_after(doc, last, f"{c}：{todo(f'{x.name} 的{c}扫描件')}")._p


def _fill_certs(doc, ctx: GenContext) -> None:
    k = ctx.profile
    certs = certificates_for(k, "system") or general_certificates(k)
    t = M.find_table(doc, ["信息事项", "认证机构", "证书编号", "认证事项"])
    if t is None:
        anchor = M.find_paragraph(doc, r"^\d+[.．、]\s*履约能力及质量保证措施")
        if anchor is not None:
            last = M.insert_heading_after(doc, anchor._p, "企业基本情况与资质信息", level=3)._p
            rows = [[label, str(value), "—", "营业执照及企业证明材料"] for label, value in (
                ("企业全称", k.name), ("成立时间", k.founded),
                ("注册资金", _wan(k.registered_capital_wan)), ("注册地址", k.address),
                ("法定代表人", k.legal_person), ("企业性质", k.company_type),
            ) if value]
            selected = certificates_for(k, "system") + certificates_for(k, "other")
            rows.extend([[c.name, "；".join(value for value in (c.level, c.number) if value),
                          certificate_validity(c) or todo(f"{c.name}有效期"),
                          c.issuer or todo(f"{c.name}核发机构")] for c in selected])
            table = M.insert_table_after(doc, last,
                                         ["信息事项", "基本内容", "有效期限", "核发机构或证明依据"], rows)
            M.insert_paragraph_after(doc, table._tbl, "相关企业资质及认证证明见商务文件对应资质证明章节。")
        return
    recs = [{"name": c.name, "issuer": c.issuer or todo(f"{c.name}认证机构"), "number": c.number or todo(f"{c.name}证书编号"),
             "scope": c.scope or None, "valid": certificate_validity(c).removeprefix("有效期至 ") or todo(f"{c.name}有效期"), "level": c.level or None} for c in certs]
    colmap = [("范围", "scope"), ("信息事项|证书名称|名称|认证事项", "name"), ("机构|发证", "issuer"), ("编号", "number"),
              ("有效期", "valid"), ("等级", "level")]
    if not recs:
        M.insert_paragraph_after(doc, t._tbl, todo("体系认证证书"))
        return
    M.fill_by_header(t, recs, colmap)
    last = t._tbl
    for c in certs:
        last = M.insert_paragraph_after(doc, last, c.name)._p
        last = _insert_scans(ctx, doc, last, c.attachments, c.name)


def _insert_drafts(doc, ctx: GenContext) -> None:
    p = ctx.pkg
    if not ctx.drafts and not p.scope:
        return
    anchor = M.find_paragraph(doc, r"技术方案|服务方案|技术评分标准|评分标准.*支撑材料|需求响应")
    last = anchor._p if anchor is not None else M.last_body_element(doc)
    if anchor is None:
        last = M.insert_heading_after(doc, last, "技术/服务方案" if ctx.drafts else "项目需求响应", level=2)._p
    if p.scope:
        last = M.insert_paragraph_after(doc, last, "招标范围：" + p.scope)._p
    if not ctx.drafts:
        M.insert_paragraph_after(doc, last, todo("总体技术/服务方案（由写作 Agent 依据评分项起草）"))
        return
    has_bullet = M._style_or_none(doc, "List Bullet") is not None
    default_anchor = last
    # 服务母版要求的章节不能留空，而把全部正文堆在评分支撑章节。
    routes = [
        (r"项目理解|需求分析|总体评价", r"^\d+[.．、]\s*对项目的理解"),
        (r"进度|工期|工作规划|总体.*方案|服务方案|技术方案", r"^\d+[.．、]\s*工作规划描述"),
        (r"履约|服务能力|质量|安全|保密", r"^\d+[.．、]\s*履约能力及质量保证措施"),
        (r"售后|培训|服务承诺", r"^\d+[.．、]\s*服务承诺"),
        (r"团队|人员配置", r"^\d+[.．、]\s*项目团队情况"),
    ]
    tails = {}
    for sec in ctx.drafts:
        destination = next((M.find_paragraph(doc, target) for keywords, target in routes
                            if re.search(keywords, sec.title)), None)
        nested = destination is not None
        if nested:
            key = destination._p
            last = tails.get(key, key)
        else:
            key = None
            last = tails.get(None, default_anchor)
        last = M.insert_heading_after(doc, last, sec.title, level=3 if nested else 2)._p
        for kind, level, text in iter_markdown(sec.text, section_title=sec.title):
            if kind == "h":
                last = M.insert_heading_after(doc, last, text,
                                              level=min(level + (2 if nested else 1), 4))._p
            elif kind == "table":
                table = M.insert_table_after(doc, last, text[0], text[1:])
                for row in table.rows:
                    row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
                table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
                last = table._tbl
            elif kind == "li":
                last = M.insert_paragraph_after(doc, last, text if has_bullet else "• " + text,
                                                style="List Bullet" if has_bullet else None)._p
            else:
                last = M.insert_paragraph_after(doc, last, text)._p
        tails[key] = last
    commitment = M.find_paragraph(doc, r"^\d+[.．、]\s*服务承诺")
    if commitment is not None and commitment._p not in tails:
        approved = [b for b in ctx.profile.boilerplates if b.approved and b.topic == "售后服务"]
        cursor = commitment._p
        for item in approved:
            cursor = M.insert_paragraph_after(doc, cursor, item.text)._p
        if not approved:
            M.insert_paragraph_after(doc, cursor, todo("本项目服务承诺及后续服务安排"))


def _technical_headings(doc) -> None:
    """将母版中明确的技术章节标为标题，供目录及分页使用。"""
    topics = ("技术偏差表", "技术特性参数表", "业绩文件", "项目团队情况", "对项目的理解", "工作规划描述",
              "履约能力及质量保证措施", "服务承诺", "采购文件", "资质业绩凭证单", "工期响应表", "其他")
    for paragraph in doc.paragraphs:
        if _major_heading(paragraph, M.norm(paragraph.text)):
            continue
        match = re.match(r"^\d+[.．、]\s*(.*)", paragraph.text.strip())
        if match and match.group(1).startswith(topics):
            M.fill_paragraph(
                paragraph, [(re.compile(r"[（(]如有[，,]\s*格式自拟[）)]"), "")]
            )
            M.mark_heading(paragraph, 2)
        elif re.match(r"^表[12]\s*.*(?:人员汇总表|人员简历表)", paragraph.text.strip()):
            M.mark_heading(paragraph, 3)


def _insert_boilerplates(doc, ctx: GenContext) -> None:
    for topic, pat, heading in (("售后服务", r"售后服务", "售后服务保障及承诺"), ("质量保证", r"质量保证", "质量保证措施方案"),
                                ("培训", r"技术服务|培训", "技术服务，包括培训、安装指导等")):
        covered = {"售后服务": r"售后|服务承诺", "质量保证": r"质量", "培训": r"培训"}[topic]
        if any(re.search(covered, section.title) and section.text.strip()
               for section in ctx.drafts or []):
            continue  # 话术库是正文的备选来源，不能在已有方案旁制造“话术缺失”。
        anchor = M.find_paragraph(doc, pat, max_len=40)
        if anchor is None:
            continue
        last = anchor._p
        bps = [b for b in ctx.profile.boilerplates if b.topic == topic and b.approved]
        if not bps:
            M.insert_paragraph_after(doc, last, todo(f"{heading}（话术库暂无审核通过的段落）"))
            continue
        for b in bps:
            last = M.insert_paragraph_after(doc, last, b.text)._p


def build_technical(ctx: GenContext, master_path: str, out_path: str) -> tuple[bool, list[TechParamResult]]:
    doc = M.carve(master_path, "technical")
    if doc is None:
        ctx.notes.append("母版未切出技术文件段，技术文件退回自建版式")
        return False, []
    M.prepare_composition(doc)
    M.remove_guidance(doc)
    _technical_headings(doc)
    forms.letters(doc, ctx)
    forms.supplements(doc, ctx)
    M.fill_all(doc, _subs(ctx))
    results = [] if ctx.pkg.uses_quote_spec else [
        fill_spec(sd, product_for_spec(ctx.pkg, sd, ctx.product)) for sd in ctx.pkg.spec_docs
    ]
    _fill_deviation(doc, results, ctx)
    last = _fill_params(doc, ctx, results)
    dedicated = M.find_paragraph(doc, r"^\d+[.．、].*采购文件.*技术规范书.*其他应提交")
    if dedicated is not None and last is dedicated._p:
        append_spec_responses(doc, last, ctx, section_level=3, include_heading=False,
                              preserve_columns=True)
    else:
        append_spec_responses(doc, last, ctx, preserve_columns=True)
    _fill_performances(doc, ctx)
    _fill_personnel(doc, ctx)
    _fill_certs(doc, ctx)
    _insert_drafts(doc, ctx)
    _insert_boilerplates(doc, ctx)
    if not M.has_cover(doc) and not shared(doc, master_path, ctx, "技术文件"):
        M.prepend_cover(doc, _cover(ctx, "技术文件"))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    doc.save(out_path)
    return True, results
