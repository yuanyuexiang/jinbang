"""脱敏最小案例。真实招标包只在本机存在时回归，所有产物写入 pytest 临时目录。"""

import zipfile
from pathlib import Path

import pytest
from docx import Document
from jb_agents.preflight import generation_issues
from jb_docgen import generate
from jb_docgen.builder import GenContext, fill_blanks
from jb_docgen.commercial import Commercial, score_items, validate_evidence
from jb_docgen.commercial_document import qualifications
from jb_docgen.financials import fill
from jb_docgen.master import blank_form_tables, carve
from jb_docgen.navigation import add_navigation
from jb_kb.models import Certificate, CompanyProfile, FinancialYear
from jb_kb.selection import MaterialSelection
from jb_parser import package_files, parse, scoring
from jb_parser.docx_utils import split_chapters
from jb_parser.normalize import extract_announcement_terms
from jb_parser.trm import TRM, KeyTerms, PackageTRM, ScoringItem, ScoringTemplate, SpecDoc
from openpyxl import Workbook
from PIL import Image

LOCAL = Path(__file__).resolve().parents[1] / "客户相关"
GOODS = next(LOCAL.glob("常用配件*完整采购文件*"), None)
SERVICE = next(LOCAL.glob("生成使用*/招标文件/*.zip"), None)


def table(doc, rows):
    tbl = doc.add_table(rows=len(rows), cols=len(rows[0]))
    for row, values in zip(tbl.rows, rows):
        for cell, text in zip(row.cells, values):
            cell.text = text
    return tbl


@pytest.mark.parametrize("time", ["09:30", "9时30分", "上午9：30"])
def test_deadline(time):
    kt = KeyTerms()
    extract_announcement_terms("应答文件提交的截止时间为2026年12月18日" + time, kt)
    assert kt.bid_deadline == "2026-12-18 09:30"


def test_date_and_reference_only():
    kt = KeyTerms()
    extract_announcement_terms("应答文件提交的截止时间为2026年11月31日12:00", kt)
    assert kt.bid_deadline is None
    t = TRM(batch_name="批次", batch_no="B")
    p = PackageTRM(
        pkg_no="包3", sub_name="分标", spec_docs=[SpecDoc(n_paragraphs=18, reference_only=True)]
    )
    assert [i["code"] for i in generation_issues(t, p)] == ["spec_missing"]
    ctx = GenContext(t, p, CompanyProfile())
    assert "包名称：【待补充" in fill_blanks("包名称：  招标文件", ctx)
    p.pkg_name = "标的名称"
    assert "包名称：标的名称招标文件" == fill_blanks("包名称：  招标文件", ctx)


def test_unnumbered_format_requires_three_parts():
    d = Document()
    for text in (
        "第四章 技术规范书",
        "第五章 应答文件格式。",
        "单独成册",
        "应答文件格式",
        "一、价格文件",
        "二、商务文件",
    ):
        d.add_paragraph(text)
    assert split_chapters(d)[-1].start == 1
    d.add_paragraph("三、技术文件")
    assert split_chapters(d)[-1].start == 3


def test_different_sources_must_not_select_first(tmp_path):
    files = []
    for i in ["甲", "乙"]:
        d = Document()
        d.add_paragraph(i)
        files.append(tmp_path / (i + ".docx"))
        d.save(files[-1])
    archive = tmp_path / "input.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for n, path in enumerate(files):
            z.write(path, f"{n}/测试采购文件.docx")
    t = parse(str(archive), str(tmp_path / "parsed"))
    assert any(x["code"] == "source_conflict" for x in generation_issues(t, t.packages[0]))
    with pytest.raises(ValueError, match="不唯一"):
        package_files(str(archive), t.packages[0], workdir=str(tmp_path / "unpack"))


def test_index_and_continuation_do_not_become_factors(tmp_path):
    wb = Workbook()
    wb.active.title = "汇总"
    wb.active.append(["分标", "商务模板名称", "技术模板名称"])
    wb.active.append(["01-服务", "A：通用", "B：专项"])
    for key in ("A", "B"):
        sheet = wb.create_sheet(key)
        for row in [
            [key],
            ["项目", "评审要素", "评分标准"],
            ["组", "成果（0-1分）", "按原件"],
            [None, None, "核对范围"],
            ["返回"],
        ]:
            sheet.append(row)
    path = tmp_path / "index.xlsx"
    wb.save(path)
    pkg = PackageTRM(sub_name="01-服务", demand_details={"是否应用绩效评价结果": "是"})
    assert scoring.indexed_templates(path, "普通.xlsx", pkg) == []
    both = scoring.indexed_templates(path, "适用于应用绩效评价结果.xlsx", pkg)
    assert [s.kind for s in both] == ["biz", "tech"]
    assert len(both[0].items) == 1
    assert both[0].items[0].content == "按原件\n核对范围"


def test_unit_precision_average_zero_and_founded_exception():
    d = Document()
    d.add_paragraph("金额单位：元")
    tbl = table(
        d,
        [
            ["财务指标", "XX年", "XX年", "XX年", "平均"],
            ["注册资本金", "", "", "", ""],
            ["流动比率＝流动资产/流动负债", "", "", "", ""],
            ["速动比率=（流动资产-存货）÷流动负债", "", "", "", ""],
            ["营业利润率＝营业利润÷营业收入净额×100％", "", "", "", ""],
        ],
    )
    cp = CompanyProfile(
        founded="2023年3月1日",
        financials=[
            FinancialYear(
                year=str(y),
                capital_wan=v,
                current_asset_wan=20,
                current_liability_wan=10,
                inventory_wan=2,
                revenue_wan=0,
                operating_profit_wan=10,
            )
            for y, v in [(2025, 123.45), (2024, 123.450002), (2022, 99)]
        ],
    )
    ctx = GenContext(TRM(financial_years=[2023, 2024, 2025], since_founded=True), PackageTRM(), cp)
    fill(d, ctx)
    assert [c.text for c in tbl.rows[1].cells][1:] == [
        "1234500元",
        "1234500.02元",
        "不适用（成立次年起）",
        "1234500.01元",
    ]
    assert tbl.cell(2, 4).text == "2.00" and tbl.cell(3, 4).text == "1.80"
    assert "待补充" in tbl.cell(4, 1).text and "待补充" in tbl.cell(4, 4).text


def test_score_proof_scope_and_deadline():
    t = TRM(
        key_terms=KeyTerms(bid_deadline="2026-12-18 09:30"),
        scoring_templates=[
            ScoringTemplate(
                name="附件", kind="biz", items=[ScoringItem(element="成果", content="按凭证")]
            )
        ],
    )
    p = PackageTRM()
    cp = CompanyProfile(
        certificates=[
            Certificate(
                id="one",
                cert_type="商务评分证明",
                name="证书",
                attachments=["proof"],
                valid_until="2026-12-18",
            )
        ]
    )
    data = Commercial(source="原件", support={"item_1": ["one"]}).model_dump()
    validate_evidence(data, cp, MaterialSelection(), {"proof"}, t, p)
    for allowed, ids in [(None, set()), ([], {"proof"})]:
        with pytest.raises(ValueError, match="已审核"):
            validate_evidence(data, cp, MaterialSelection(certificates=allowed), ids, t, p)
    cp.certificates[0].valid_until = "2026-12-17"
    with pytest.raises(ValueError, match="已过期"):
        validate_evidence(data, cp, MaterialSelection(), {"proof"}, t, p)


def test_fixed_hint_is_not_evidence_and_multiple_rows_clone(tmp_path):
    d = Document()
    tbl = table(
        d,
        [["证书注册号", "认证事项范围", "有效期限", "相关附件"], ["", "", "", "附件附于表格下方"]],
    )
    assert blank_form_tables(d)
    img = tmp_path / "img.png"
    Image.new("RGB", (32, 32)).save(img)
    cp = CompanyProfile(
        certificates=[
            Certificate(
                name="ISO",
                number=n,
                scope="范围",
                cert_type="体系认证",
                valid_until=until,
                attachments=["img"],
            )
            for n, until in [("A", "2026-03-01"), ("B", "2026-04-01"), ("X", "2026-02-28")]
        ]
    )
    ctx = GenContext(
        TRM(key_terms=KeyTerms(bid_deadline="2026-03-01 09:00")),
        PackageTRM(),
        cp,
        attachment_paths={"img": str(img)},
    )
    assert qualifications(d, ctx)
    assert [row.cells[0].text for row in tbl.rows[1:]] == ["A", "B"]
    assert len(d.inline_shapes) == 2 and not blank_form_tables(d)
    assert any("已过期" in p.text for p in d.paragraphs)


def test_four_levels_and_duplicate_caption(tmp_path):
    d = Document()
    d.add_page_break()
    for i, caption in enumerate(
        ["（一）股权关系", "1.股权关系说明表", "股权关系说明表", "1.1 核实记录", "1.1.1 证明"], 1
    ):
        d.add_heading(caption, min(i, 4))
    path = tmp_path / "t.docx"
    d.save(path)
    assert add_navigation(path) and not add_navigation(path)
    d = Document(path)
    assert len(d.element.xpath(".//w:hyperlink")) == 4
    assert d.element.xpath('.//w:instrText[contains(., "1-4")]')
    assert d.styles["TOC 4"].element.xpath("./w:pPr/w:ind/@w:leftChars") == ["300"]


@pytest.mark.skipif(GOODS is None, reason="未提供本地物资包")
@pytest.mark.parametrize("prefix", ["", "完整采购文件/"])
def test_local_material_variants(tmp_path, prefix):
    path = tmp_path / "local.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for item in GOODS.iterdir():
            if item.is_file() and not item.name.startswith("."):
                archive.write(item, prefix + item.name)
    t = parse(str(path), str(tmp_path / "unpack"))
    p = t.packages[0]
    assert p.pkg_no and p.sub_no and p.project_unit and p.pkg_name and p.qualification
    assert p.quote_rows == len(p.materials) == 111
    assert p.max_price == "无" and p.deposit_yuan == 5000 and p.scoring_ref.weight_price == 100
    assert t.key_terms.bid_deadline == "2026-12-18 09:30"
    assert t.key_terms.registration_deadline == "2026-12-17 09:30"
    assert t.key_terms.response_deadline == "2026-12-16 17:00"
    assert t.key_terms.clarify_deadline.startswith("2026-12-16 09:30")
    assert [i["code"] for i in generation_issues(t, p) if i["blocking"]] == ["spec_missing"]
    assert p.quote_spec and p.quote_spec.rows == list(range(4, 115))
    assert p.quote_spec.other_projects and p.quote_spec.reference_text == "具体技术规范详见采购文件。"
    p.use_quote_spec = True
    assert not [i for i in generation_issues(t, p) if i["blocking"]]
    f = package_files(str(path), p, workdir=str(tmp_path / "files"))
    assert all(carve(f.main_doc, k) is not None for k in ("commercial", "technical"))
    result = generate(t, p, CompanyProfile(name="测试企业"), str(tmp_path / "out"),
                      master_docx=f.main_doc, spec_paths=f.spec_docs)
    assert result.mode["technical"] == "master" and result.export_blocked
    assert not result.layout_issues
    document = Document(result.technical_path)
    response, = [tbl for tbl in document.tables if len(tbl.rows) == 112]
    assert sum(c.width for c in response.columns) <= min(
        s.page_width - s.left_margin - s.right_margin for s in document.sections
    ) + 5 * 635  # Word 按 twip 取整
    assert "按照技术规范书的要求" in "".join(response._tbl.getprevious().getprevious().itertext())
    assert "货物组件材料配置表" in "".join(response._tbl.getnext().itertext())
    assert [row.cells[1].text for row in response.rows[1:]] == [m.desc for m in p.materials]
    assert all("待补充" in row.cells[-1].text for row in response.rows[1:])
    assert p.quote_spec.other_projects[0] not in document.element.body.xml


@pytest.mark.skipif(SERVICE is None, reason="未提供本地服务包")
def test_local_service_package(tmp_path):
    t = parse(str(SERVICE), str(tmp_path / "unpack"))
    p = t.packages[0]
    assert p.duration_days == 365 and p.allow_consortium is False
    assert any(q.performance_req for q in p.qualification)
    assert len(score_items(t, p)) == 10 and len({i["group"] for i in score_items(t, p)}) == 4
    assert len(next(x for x in t.scoring_templates if x.kind == "tech").items) == 7
    assert t.financial_years == [2023, 2024, 2025]
    f = package_files(str(SERVICE), p, workdir=str(tmp_path / "files"))
    cp = CompanyProfile(
        name="测试企业",
        legal_person="测试甲",
        legal_person_title="董事长",
        authorized_rep="测试乙",
        authorized_rep_title="销售经理",
        bid_context={
            "authorization": {"mode": "legal", "name": "测试甲"},
            "commercial": {
                "same_bid": "无",
                "name_change": "无",
                "tax": "general",
                "reuse_cover": True,
                "omit_relation_table": True,
            },
        },
    )
    res = generate(
        t,
        p,
        cp,
        str(tmp_path / "output"),
        master_docx=f.main_doc,
        spec_paths=f.spec_docs,
        relationship_confirmation={"status": "none"},
    )
    assert set(res.mode.values()) == {"master"}
    d = Document(res.commercial_path)
    tech = Document(res.technical_path)
    text = "\n".join(x.text for x in d.paragraphs)
    assert "商务文件" in [x.text for x in d.paragraphs[:10]]
    assert "技术文件" in [x.text for x in tech.paragraphs[:10]]
    assert "职务：董事长" in text and "职务：销售经理" not in text
    assert "本企业员工与国家电网公司系统人员关系说明表" not in text
    assert "（八）补充材料" in text and "不适用（一般纳税人）" in text
    assert "商务偏差核对" in d.tables[0].cell(1, 4).text
    assert [c.text for c in tech.tables[0].rows[1].cells] == ["1", "/", "/", "/", "无偏差"]
    assert any("技术偏差尚未全部核实" in note for note in res.notes)
    assert tech.element.xpath('.//w:instrText[contains(., "JBHeading4")]')


def test_identity_and_special_proofs_are_never_generic_certificates():
    from jb_docgen.evidence import certificates_for, general_certificates

    cp = CompanyProfile(
        certificates=[
            Certificate(name="甲", cert_type="身份证明"),
            Certificate(name="一般纳税人税务证明", cert_type="一般纳税人证明"),
            Certificate(name="国家企业信用信息公示系统", cert_type="股权公示截图"),
            Certificate(name="股东控制关系", cert_type="股权第三方截图"),
            Certificate(name="更名", cert_type="更名证明"),
            Certificate(name="科研", cert_type="商务评分证明"),
            Certificate(name="未审核", status="draft"),
        ]
    )
    assert not general_certificates(cp)
    for kind in ("credit", "tax", "bank", "other", "business", "system"):
        assert not certificates_for(cp, kind)


def test_signer_choice_inserts_both_scans_and_keeps_signature_line(tmp_path):
    from jb_docgen.commercial_document import authorization, letters

    d = Document()
    for text in (
        "1. 法定代表人（单位负责人）授权委托书（委托代理人签字）",
        "致：（采购人）",
        "代表我方全权办理_____（项目名称）\t（采购编号）\t（分标编号）（包号）项目",
        "授权人（法定代表人）签名：______",
        "职务：_______",
        "附：有效的法定代表人身份证复印件及授权代表人身份证复印件正反面",
        "法定代表人身份证明（法人自己响应的，否则无需提交）",
        "姓名：_____性别：_____年龄：_____职务：_____身份证号码：",
        "2.联合体协议书",
        "2.采购人、招标代理机构与响应供应商三方约定",
        "保留签署原文",
        "3.供应商“十不准”承诺书",
        "（采购人名称）：",
        "响应供应商全称：",
    ):
        d.add_paragraph(text)
    img = tmp_path / "check.png"
    Image.new("RGB", (40, 40)).save(img)
    cp = CompanyProfile(
        name="单位甲",
        legal_person_title="董事长",
        authorized_rep_title="经理",
        bid_context={
            "commercial": {"tripartite": False},
            "authorization": {
                "mode": "agent",
                "attachments": ["agent"],
                "legal_attachments": ["legal"],
            },
        },
    )
    ctx = GenContext(
        TRM(purchaser="采购单位", batch_no="P1234"),
        PackageTRM(sub_no="S01", pkg_no="包2", project_name="采购项目", project_unit="业主"),
        cp,
        attachment_paths={"agent": str(img), "legal": str(img)},
    )
    authorization(d, ctx)
    letters(d, ctx)
    text = "\n".join(p.text for p in d.paragraphs)
    assert "采购项目 P1234 S01 包2" in text and "职务：董事长" in text
    assert "签名：______" in text and "响应供应商全称：单位甲" in text
    assert "身份证号码" not in text and "三方约定" not in text and "保留签署原文" not in text
    assert "十不准" in text and "致：采购单位" in text and "业主" not in text
    assert ctx.identity_inserted and len(d.inline_shapes) == 2


def test_toc_with_tables_is_scoped_to_real_headings(tmp_path):
    d = Document()
    d.add_page_break()
    d.add_heading("（一）资质证书", level=1)
    tbl = table(d, [["证号"], ["不应收录的编号"]])
    tbl.cell(1, 0).paragraphs[0].style = "Heading 1"
    d.add_heading("注：请核对证书有效期", level=2)
    path = tmp_path / "book.docx"
    d.save(path)
    assert add_navigation(path)
    doc = Document(path)
    assert len(doc.element.xpath(".//w:hyperlink")) == 1
    assert doc.element.xpath('.//w:instrText[contains(., "JBHeading4,4")]')
