"""母版切片装配：用合成的"招标文件六章"docx 验证切片、跨 run 填空、表格行填充、媒体清理与回退（不依赖样本）。"""
import io
import os
import struct
import zipfile

import docx
import pytest
from docx.shared import Pt
from jb_docgen import generate
from jb_docgen import master as M
from jb_kb.models import Certificate, CompanyProfile, FinancialYear, Performance, Person, Product
from jb_parser.trm import TRM, PackageTRM, SpecDoc, SpecParamRow


def _png() -> bytes:
    """1x1 PNG（母版价格段里的图片，切片后应被清掉）。"""
    import zlib
    raw = b"\x00\xff\x00\x00"
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _table(d, rows):
    t = d.add_table(rows=len(rows), cols=len(rows[0]))
    for r, vals in enumerate(rows):
        for c, v in enumerate(vals):
            t.rows[r].cells[c].text = v
    return t


def _master(path: str) -> str:
    d = docx.Document()
    d.add_paragraph("第一章  招标公告")
    d.add_paragraph("公告正文")
    d.add_paragraph("第六章  投标文件格式")
    d.add_paragraph("价格文件")
    d.add_paragraph("投标函")
    d.add_paragraph("致：招标人")
    d.add_paragraph().add_run().add_picture(io.BytesIO(_png()))
    d.add_paragraph("商务文件")
    d.add_paragraph("（一）商务偏差表（可在投标工具直接选择无/有偏差，上传投标工具路径：商务文件-按钮“编辑”）")
    d.add_paragraph("1.商务偏差表（格式）")
    _table(d, [["序号", "招标文件条目号", "招标文件条款", "投标文件条款", "偏差说明"], ["", "", "", "", ""], ["", "", "", "", ""],
               ["投标人声明：针对本招标标的，除本表所列偏差外完全响应。", "", "", "", ""]])
    d.add_paragraph("投标人基本情况表1")
    _table(d, [["投标人名称", "", "", ""], ["注册地址", "", "邮政编码", ""],
               ["法定代表人（单位负责人）", "姓名", "", "技术职称"],
               ["统一社会信用代码", "", "高级职称人员", ""], ["成立时间", "", "员工总人数：", ""]])
    d.add_paragraph("7.财务状况")
    # 真实表头"年份/财务指标"横跨两列（序号列 + 指标列），年份列与数据列靠网格列对齐
    _table(d, [["年份\n财务指标", "年份\n财务指标", "XX年", "XX年", "XX年", "平均"], ["1", "注册资本金", "", "", "", ""],
               ["2", "资产总额", "", "", "", ""], ["2", "资产负债率＝负债总额÷资产总额×100%", "", "", "", ""],
               ["4", "营业收入净额", "", "", "", ""], ["5", "净利润", "", "", "", ""]])
    d.add_paragraph("企业营业执照（或事业单位法人证书或其他组织登记证书）副本")
    d.add_paragraph("6.1符合招标公告投标人资格要求的证明文件")
    d.add_paragraph("法定代表人（单位负责人）授权委托书")
    p = d.add_paragraph()
    r1 = p.add_run("_____________（投标人名称）为中华人民共和国合法企业，法定地址：")
    r1.font.size = Pt(14)
    p.add_run("。")
    p = d.add_paragraph()
    p.add_run("________________（营业执照法定代表人（单位负责人））特授权")
    p.add_run("__________")
    p.add_run("代表我方全权办理XX（招标编号）（分标编号及名称）（包号）（包名称）项目的投标。")
    d.add_paragraph("投标人名称：")
    d.add_paragraph("地址：")
    d.add_paragraph("投标人：（盖章）")
    d.add_paragraph("职务：____________")
    d.add_paragraph("三、技术文件")
    d.add_paragraph("1.技术偏差表")
    d.add_paragraph("项目名称：项目编号：分标名称：分标编号：包名称：包号：")
    _table(d, [["序号", "偏差事项", "招标文件要求", "投标文件响应", "偏差说明"], ["", "", "", "", ""], ["", "", "", "", ""],
               ["", "其他", "", "", ""], ["投标人声明：除本表所列偏差外完全响应。", "", "", "", ""]])
    d.add_paragraph("供货及运行业绩表")
    _table(d, [["序号", "产品型式", "工程名称", "数量（单位）或金额（万元）", "投运时间", "联系人及电话", "备注"],
               ["", "", "", "", "", "", ""], ["编制说明：按投运时间倒序。", "", "", "", "", "", ""]])
    d.add_paragraph("2.技术特性参数表（格式）")
    _table(d, [["技术特性参数表（格式）", "", "", "", ""], ["项目单位：", "项目名称：", "", "", ""],
               ["序号", "名称", "单位", "招标人要求值", "投标人保证值"], ["1", "", "", "", ""], ["2", "", "", "", ""],
               ["…", "", "", "", ""], ["编制说明：保证值须填具体数值。", "", "", "", ""]])
    d.add_paragraph("8.售后服务保障及承诺")
    d.add_paragraph("14.认证证书（格式）")
    _table(d, [["信息事项", "认证机构", "证书编号", "认证事项范围", "有效期限"], ["", "", "", "", ""], ["…….", "", "", "", ""]])
    d.add_paragraph("主要技术人员（格式）")
    _table(d, [["序号", "岗位", "现担任职务/专业", "工作经历", "通讯电话和地址", "备注"],
               ["1", "技术总负责人", "", "", "", ""], ["2", "生产进度负责人", "", "", "", ""], ["", "", "", "", "", ""]])
    d.save(path)
    return path


def _spec(spec_id="9999-500000001-00001"):
    return SpecDoc(spec_id=spec_id, structured=True, param_rows=[
        SpecParamRow(row=1, name="授权", required="★配置网络设备授权不小于256个", star=True),
        SpecParamRow(row=2, name="衰减", required="≤0.21"),
    ])


def _profile():
    return CompanyProfile(
        bid_context={'commercial': {'business_deviation':'无偏差', 'technical_deviation':'无偏差'}},
        name="测试企业", credit_code="9100X", address="南京市", legal_person="张三", founded="2010-01-01",
        authorized_rep="李四", authorized_rep_title="经理", senior_engineers=3, staff_total=80,
        certificates=[Certificate(name="质量管理体系认证证书", cert_type="体系认证", number="Q-001", issuer="认证中心",
                                  valid_until="2027-01-01"),
                      Certificate(name="营业执照", cert_type="证照")],
        personnel=[Person(name="王五", position="主任", title="高级工程师", major="通信", credentials=["身份证", "职称证书"])],
        performances=[Performance(project="项目A", buyer="国网某公司", amount_wan=120, signed_date="2025-01-01",
                                  commissioned_date="2025-06-01", evidence=["合同", "发票"], product_model="NM-2000")],
        financials=[FinancialYear(year="2024", revenue_wan=5000, net_profit_wan=300, asset_wan=8000, liability_ratio="40%"),
                    FinancialYear(year="2023", revenue_wan=4000, net_profit_wan=200, asset_wan=7000, liability_ratio="42%")],
        products=[Product(model="T-1", name="综合网管", category="综合网管",
                          params={"网络设备授权": "512个", "衰减系数": "13.2"})])


def _trm_pkg():
    trm = TRM(batch_name="测试批次", batch_no="T-2026-01")
    pkg = PackageTRM(sub_no="分标1", sub_name="综合网管", pkg_no="包1", pkg_name="包1", project_name="测试项目",
                     spec_docs=[_spec(), _spec("9999-500000001-00002")])
    return trm, pkg


def _text(path):
    d = docx.Document(path)
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for r in t.rows:
            parts.append(" | ".join(c.text for c in r.cells))
    return "\n".join(parts), d


def test_split_parts_and_carve(tmp_path):
    path = _master(str(tmp_path / "m.docx"))
    parts = M.split_parts(docx.Document(path))
    assert set(parts) == {"price", "commercial", "technical"}
    com = M.carve(path, "commercial")
    texts = [p.text for p in com.paragraphs]
    assert texts[0] == "商务文件" and "投标函" not in texts and "三、技术文件" not in texts
    assert "第一章  招标公告" not in texts
    assert not com.inline_shapes and all(r.reltype.split("/")[-1] != "image" for r in com.part.rels.values())


def test_generate_from_master(tmp_path):
    master = _master(str(tmp_path / "m.docx"))
    trm, pkg = _trm_pkg()
    res = generate(trm, pkg, _profile(), str(tmp_path / "out"), master_docx=master)
    assert res.mode == {"commercial": "master", "technical": "master"}, res.notes

    text, d = _text(res.commercial_path)
    # 切片 + 指引行删除 + 封面
    assert "投标函" not in text.split("商务文件")[1][:50] and "上传投标工具路径" not in text
    assert d.paragraphs[0].text == "投标文件"
    # 跨 run 填空保留原有 run 边界与字号，不再整段合并
    p = next(p for p in d.paragraphs if "（投标人名称）为中华人民共和国" in p.text)
    assert p.text == "测试企业（投标人名称）为中华人民共和国合法企业，法定地址：南京市。"
    assert len(p.runs) == 2 and p.runs[0].font.size == Pt(14)
    assert p.runs[0].text == "测试企业（投标人名称）为中华人民共和国合法企业，法定地址：南京市"
    assert p.runs[1].text == "。"
    assert "特授权李四" in text and "T-2026-01（招标编号）" in text and "职务：经理" in text
    # 标签行：空的补值，已有内容不动
    assert "投标人名称：测试企业" in text and "地址：南京市" in text and "投标人：（盖章）" in text
    # 基本情况表 / 财务表 / 偏差表
    assert "投标人名称 | 测试企业" in text and "统一社会信用代码 | 9100X | 高级职称人员 | 3" in text
    assert "姓名 | 张三" in text and "员工总人数：80" in text
    assert "2024年 | 2023年 | XX年 | 平均" in text and "资产总额 | 8000万元 | 7000万元 |" in text
    assert "资产负债率＝负债总额÷资产总额×100% | 40% | 42%" in text and "净利润 | 300万元" in text
    assert "1 | / | / | / | 无偏差" in text and "投标人声明" in text
    # 扫描件待补充 + 证书清单
    assert "【待补充：营业执照扫描件插入】" in text and "质量管理体系认证证书（有效期至 2027-01-01）" in text

    text, d = _text(res.technical_path)
    assert "商务偏差表" not in text and d.paragraphs[0].text == "投标文件"
    assert "项目名称：测试项目项目编号：T-2026-01分标名称：综合网管分标编号：分标1包名称：包1包号：包1" in text
    # 有实际偏差时同样只填固定首行，详细结果留在系统中。
    assert text.count("1 | / | / | / | 无偏差") == 1 and "参数表第2行 衰减" not in text
    assert " | 其他 | " in text and "投标人声明" in text
    assert len(res.tech_params) == 2 and all(r.deviations for r in res.tech_params)
    assert '冲突' in res.technical_conflict and res.technical_conflict in res.notes
    assert not any("技术偏差表" in s for v in res.layout_issues.values() for s in v)
    # 参数表：两本规范书 → 模板表克隆，保证值为具体值；模板序号/省略号行被数据替换
    params = [t for t in d.tables if len(t.rows) > 2 and "投标人保证值" in " ".join(c.text for c in t.rows[2].cells)]
    assert len(params) == 2 and "技术规范书 9999-500000001-00002" in text
    assert "1 | 授权 |  | ★配置网络设备授权不小于256个 | 512个" in text and "… | " not in text
    # 业绩 / 人员 / 认证按表头映射
    # 业绩"产品型式"取该合同自身记录，不能用本次投标产品型号 T-1 代填
    assert "1 | NM-2000 | 项目A | 120万元 | 2025-06-01" in text and "项目A 的合同扫描件" in text
    assert "T-1 | 项目A" not in text
    # 未确认岗位的人不能沿用格式表预设的"技术总负责人"；无人安排的预设岗位明确标出
    assert "1 | 【待补充：王五 本项目岗位】 | 王五（主任 / 通信） |" in text
    assert "【待补充：格式表预设岗位尚未安排人员：技术总负责人、生产进度负责人】" in text
    assert "质量管理体系认证证书 | 认证中心 | Q-001 |  | 2027-01-01" in text
    assert "售后服务保障及承诺（话术库暂无审核通过的段落）" in text
    assert res.export_blocked
    with zipfile.ZipFile(res.technical_path) as z:
        assert not [n for n in z.namelist() if n.startswith("word/media/")]


def test_fallback_when_master_has_no_parts(tmp_path):
    plain = docx.Document()
    plain.add_paragraph("没有格式章的文档")
    plain.save(str(tmp_path / "plain.docx"))
    trm, pkg = _trm_pkg()
    res = generate(trm, pkg, _profile(), str(tmp_path / "out"), master_docx=str(tmp_path / "plain.docx"))
    assert res.mode == {"commercial": "plain", "technical": "plain"}
    assert sum("退回自建版式" in note for note in res.notes) == 2
    assert os.path.exists(res.commercial_path) and os.path.exists(res.technical_path)
    text, out = _text(res.technical_path)
    assert "项目名称：测试项目　分标名称：综合网管　包号：包1" in text
    assert "参数表第2行 衰减" not in text and all(r.deviations for r in res.tech_params)
    table = M.find_table(out, ["采购文件条目号", "偏差说明"])
    assert [c.text for c in table.rows[1].cells] == ["1", "/", "/", "/", "无偏差"]
    assert len(table.rows) == 9 and all(not c.text for r in table.rows[2:] for c in r.cells)
    assert not any("技术偏差表" in s for v in res.layout_issues.values() for s in v)


def test_attachment_pictures(tmp_path):
    img = tmp_path / "lic.png"
    img.write_bytes(_png())
    master = _master(str(tmp_path / "m.docx"))
    prof = _profile()
    prof.certificates[1].attachments = ["a1"]
    prof.certificates[0].attachments = ["a2"]
    trm, pkg = _trm_pkg()
    (tmp_path / "scan.docx").write_bytes(b"not an image")
    res = generate(trm, pkg, prof, str(tmp_path / "out"), master_docx=master,
                   attachment_paths={"a1": str(img), "a2": str(tmp_path / "scan.docx")})
    text, d = _text(res.commercial_path)
    assert "【待补充：营业执照扫描件插入】" not in text and len(d.inline_shapes) == 1
    assert "scan.docx 非图片/PDF 格式" in text


@pytest.mark.parametrize("line", ["价格文件", "1.价格文件", "一、价格文件", "三、技术文件", "3.技术文件", "2.商务文件"])
def test_part_separator_variants(line):
    assert M.PART_PAT.match(M.norm(line))


def test_procurement_deviation_fills_original_table():
    from jb_docgen.master_builder import _fill_deviation

    doc = docx.Document()
    table = _table(doc, [
        ['序号', '采购文件条目号', '采购文件条款', '响应文件条款', '偏差说明'],
        ['', '', '', '', ''],
        ['投标人声明：除本表列明偏差外接受其余技术条件', '', '', '', ''],
    ])
    from jb_docgen.builder import GenContext
    _fill_deviation(doc, [], GenContext(TRM(), PackageTRM(), _profile()))
    assert len(doc.tables) == 1
    assert [c.text for c in table.rows[1].cells] == ['1', '/', '/', '/', '无偏差']
    assert '投标人声明' in table.rows[2].cells[0].text


def test_technical_deviation_preserves_master_on_export(tmp_path):
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    master = _master(str(tmp_path / 'deviation.docx'))
    doc = docx.Document(master)
    original = M.find_table(doc, ['偏差事项', '偏差说明'])
    headers = ['序号', '采购文件条目号', '采购文件条款', '响应文件条款', '偏差说明']
    table = _table(doc, [headers] + [[''] * 5 for _ in range(9)])
    original._tbl.getparent().replace(original._tbl, table._tbl)
    table.style = 'Table Grid'
    table.autofit = False
    table.rows[1].height = Pt(18)
    table.rows[1].height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    for cell in table.rows[1].cells:
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next = True
        run = p.runs[0] if p.runs else p.add_run()
        run.bold = True
        run.font.size = Pt(12)
    declaration = '响应供应商声明：除本表列明偏差外，接受其余技术条件。'
    table.cell(9, 0).merge(table.cell(9, 4)).text = declaration
    doc.save(master)
    trm, pkg = _trm_pkg()
    pkg.spec_docs = []
    result = generate(trm, pkg, _profile(), str(tmp_path / 'out'), master_docx=master)
    assert result.mode['technical'] == 'master', result.notes
    out = docx.Document(result.technical_path)
    tables = [t for t in out.tables if '偏差说明' in [c.text for c in t.rows[0].cells]]
    assert len(tables) == 1
    actual = tables[0]
    assert len(actual.rows) == 10
    assert [c.text for c in actual.rows[0].cells] == headers
    assert [c.text for c in actual.rows[1].cells] == ['1', '/', '/', '/', '无偏差']
    assert all(not c.text for row in actual.rows[2:9] for c in row.cells)
    assert actual.cell(9, 0).text == declaration
    assert len(M.distinct_cells(actual.rows[9])) == 1
    assert actual.rows[1].height == Pt(18)
    assert actual.rows[1].height_rule == WD_ROW_HEIGHT_RULE.EXACTLY
    assert actual.style.style_id == table.style.style_id
    assert [c.width for c in actual.columns] == [c.width for c in table.columns]
    for cell in actual.rows[1].cells:
        p = cell.paragraphs[0]
        assert p.alignment == WD_ALIGN_PARAGRAPH.CENTER
        assert p.paragraph_format.keep_with_next
        assert p.runs[0].bold and p.runs[0].font.size == Pt(12)
    assert not table.cell(1, 0).text


def test_technical_deviation_is_idempotent():
    from jb_docgen.builder import GenContext
    from jb_docgen.master_builder import _fill_deviation

    doc = docx.Document()
    table = _table(doc, [
        ['序号', '采购文件条目号', '采购文件条款', '响应文件条款', '偏差说明'],
        ['1', '/', '/', '/', '无偏差'],
        ['', '', '', '', ''],
    ])
    ctx = GenContext(TRM(), PackageTRM(), _profile())
    before = table._tbl.xml
    _fill_deviation(doc, [], ctx)
    assert table._tbl.xml == before and len(doc.tables) == 1
    table.cell(1, 2).text = '须逐条应答的既有条款'
    _fill_deviation(doc, [], ctx)
    assert table._tbl.xml == before and len(doc.tables) == 1
    assert ctx.notes and not doc.paragraphs


@pytest.mark.parametrize(('declared', 'conflict'), [
    ('', False), ('有偏差', True), ('存在技术偏差，详见附件', True),
    ('无偏差', False), ('无技术偏差。', False), ('没有偏差', False),
])
def test_technical_fixed_row_for_every_declaration(declared, conflict):
    from jb_docgen.builder import GenContext
    from jb_docgen.master_builder import _fill_deviation, technical_deviation_issues

    trm, pkg = _trm_pkg()
    profile = _profile()
    profile.bid_context['commercial']['technical_deviation'] = declared
    ctx = GenContext(trm, pkg, profile)
    doc = docx.Document()
    doc.add_paragraph('技术偏差表（须逐项响应）')
    doc.add_paragraph('项目名称：____分标名称：____包号：____')
    table = _table(doc, [
        ['序号', '采购文件条目号', '采购文件条款', '响应文件条款', '偏差说明'],
        ['1', '旧条目', '旧条款', '旧响应', '有偏差'],
        ['', '', '', '', ''],
    ])
    _fill_deviation(doc, [], ctx)
    assert [c.text for c in table.rows[1].cells] == ['1', '/', '/', '/', '无偏差']
    assert len(doc.paragraphs) == 2 and len(doc.tables) == 1
    assert doc.paragraphs[1].text == '项目名称：测试项目分标名称：综合网管包号：包1'
    assert not ctx.todos and any('逐条' in note for note in ctx.notes)
    assert bool(ctx.technical_conflict) is conflict
    assert not technical_deviation_issues(doc, ctx)
    doc.paragraphs[1].text = doc.paragraphs[1].text.replace('包1', '包2')
    table.cell(1, 4).text = '被改写'
    issues = technical_deviation_issues(doc, ctx)
    assert any('包号' in s for s in issues) and any('首行' in s for s in issues)


def test_technical_selected_package_and_split_caption(tmp_path):
    from jb_docgen.builder import GenContext
    from jb_docgen.master_builder import _fill_deviation, technical_deviation_issues

    first = PackageTRM(sub_no='A', sub_name='其他分标', pkg_no='包01', project_name='其他项目')
    selected = PackageTRM(sub_no='B', sub_name='线路运维', pkg_no='包01', project_name='东区标段',
                          demand_details={'招标项目标段名称': '东区标段', '采购项目名称': '年度运维采购项目',
                                          '分标编号': 'B', '包号': '包01'})
    ctx = GenContext(TRM(packages=[first, selected]), selected, _profile())
    doc = docx.Document()
    outside = doc.add_paragraph('项目名称：其他表格项目')
    doc.add_paragraph('技术偏差表')
    p = doc.add_paragraph()
    p.add_run('项 目').bold = True
    p.add_run('名称:')
    p.add_run('____').underline = True
    p.add_run('\t项目编号：保持原值　分标名')
    p.add_run('称：旧分标\t包 号：')
    p.add_run('旧包')
    _table(doc, [['序号', '招标文件条目号', '招标文件条款', '投标文件条款', '偏差说明'], [''] * 5])
    _fill_deviation(doc, [], ctx)
    before = p._p.xml
    _fill_deviation(doc, [], ctx)
    assert p._p.xml == before and outside.text == '项目名称：其他表格项目'
    assert p.text == '项 目名称:年度运维采购项目\t项目编号：保持原值　分标名称：线路运维\t包 号：包01'
    assert p.runs[0].bold and p.runs[2].underline
    path = tmp_path / 'selected.docx'
    doc.save(path)
    assert not technical_deviation_issues(docx.Document(path), ctx)


def test_technical_missing_or_conflicting_values():
    from jb_docgen.builder import GenContext, technical_fields
    from jb_parser.trm import PrenoticeClause

    pkg = PackageTRM(pkg_no='001', sub_name='服务', project_name='甲包', pkg_name='甲包')
    ctx = GenContext(TRM(batch_name='普通批次'), pkg, _profile())
    assert '项目名称缺失' in technical_fields(ctx)['项目名称']
    ctx.trm.batch_name = '项目名称：年度服务采购项目'
    assert technical_fields(ctx) == {'项目名称': '年度服务采购项目', '分标名称': '服务', '包号': '001'}
    ctx.trm.prenotice = [PrenoticeClause(name='项目名称', content='项目甲')]
    pkg.demand_details = {'采购项目名称': '项目乙', '分标名称': '设备', '包号': '002'}
    assert all('冲突' in v and '待补充' in v for v in technical_fields(ctx).values())


def test_technical_protected_declaration_is_preserved():
    from jb_docgen.builder import GenContext
    from jb_docgen.master_builder import _fill_deviation, technical_deviation_issues

    doc = docx.Document()
    table = _table(doc, [['序号', '采购文件条目号', '采购文件条款', '响应文件条款', '偏差说明'], [''] * 5])
    table.cell(1, 0).merge(table.cell(1, 4)).text = '响应供应商声明：保留原文'
    ctx = GenContext(*_trm_pkg(), _profile())
    before = table._tbl.xml
    _fill_deviation(doc, [], ctx)
    assert table._tbl.xml == before and len(doc.tables) == 1 and not doc.paragraphs
    assert technical_deviation_issues(doc, ctx)


def test_service_performance_preserves_original_columns():
    from jb_docgen.builder import GenContext
    from jb_docgen.master_builder import _fill_performances

    doc = docx.Document()
    doc.add_paragraph('业绩文件')
    headers = ['项目法人（服务对象单位名称）', '项目名称', '项目规模', '服务范围',
               '服务期间年月至年月', '项目目前进度', '服务人员人数（高峰/平均）',
               '建设单位联系人及电话（服务对象联系信息）']
    table = _table(doc, [headers, [''] * len(headers)])
    trm, pkg = _trm_pkg()
    ctx = GenContext(trm=trm, pkg=pkg, profile=_profile(), product=None)
    _fill_performances(doc, ctx)
    assert len(doc.tables) == 1
    assert [c.text for c in table.rows[0].cells] == headers
    values = [c.text for c in table.rows[1].cells]
    assert values[:3] == ['国网某公司', '项目A', '120万元']
    assert all('待补充' in v for v in values[3:])
    assert '2025-01-01' not in values[4]  # 签约日不能当成服务开始日期


def test_standalone_upload_guidance_removed_but_requirements_preserved():
    doc = docx.Document()
    doc.add_paragraph('（上传投标工具路径：商务文件-按钮“文件上传”）')
    doc.add_paragraph('项目团队情况')
    doc.add_paragraph('注：需提供合同和发票证明材料。')
    assert M.remove_guidance(doc) == 1
    assert [p.text for p in doc.paragraphs] == ['项目团队情况', '注：需提供合同和发票证明材料。']


def test_service_personal_resumes_cloned_and_filled_without_inventing_history():
    from jb_docgen.builder import GenContext
    from jb_docgen.master_builder import _fill_personnel

    doc = docx.Document()
    doc.add_paragraph('拟委任的主要人员汇总表')
    _table(doc, [['层级', '职务', '姓名', '职称', '专业'], ['', '', '', '', '']])
    doc.add_paragraph('主要人员简历表')
    _table(doc, [['层级', '', '', '', '', ''],
                 ['姓名', '', '性别', '', '年龄', ''],
                 ['学历', '', '参加工作时间', '', '工作年限', ''],
                 ['主要资历、经验及承担过的项目', '', '', '', '', '']])
    doc.add_paragraph('简历表后的原始说明')
    profile = CompanyProfile(name='测试企业', personnel=[
        Person(id='a', name='甲', title='工程师', education='本科'),
        Person(id='b', name='乙', title='工程师', education='专科'),
    ], bid_context={'team': {'members': [{'person_id': 'a', 'role': '项目负责人'},
                                       {'person_id': 'b', 'role': '技术服务人员'}]}})
    trm, pkg = _trm_pkg()
    _fill_personnel(doc, GenContext(trm=trm, pkg=pkg, profile=profile, product=None))
    assert len(doc.tables) == 3
    a, b = doc.tables[1:]
    assert a.rows[1].cells[1].text == '甲'
    assert b.rows[1].cells[1].text == '乙'
    assert a.rows[0].cells[1].text == '项目负责人'
    assert b.rows[0].cells[1].text == '其他主要人员'
    assert a.rows[2].cells[1].text == '本科'
    assert '待补充' in a.rows[2].cells[3].text
    assert '待补充' in a.rows[2].cells[5].text
    assert doc.paragraphs[-1].text == '简历表后的原始说明'


def _personnel_rows(path):
    d = docx.Document(path)
    table = next(t for t in d.tables if t.rows[0].cells[1].text == "岗位")
    return [" | ".join(c.text for c in r.cells) for r in table.rows[1:]], d


def test_performance_model_missing_is_marked_not_borrowed(tmp_path):
    master = _master(str(tmp_path / "m.docx"))
    trm, pkg = _trm_pkg()
    profile = _profile()
    profile.performances[0].product_model = ""
    res = generate(trm, pkg, profile, str(tmp_path / "out"), master_docx=master)
    text, _ = _text(res.technical_path)
    assert "1 | 【待补充：项目A 供货产品型式】 | 项目A |" in text and "T-1 | 项目A" not in text
    profile.performances[0].material_category = "综合网管"
    res = generate(trm, pkg, profile, str(tmp_path / "out2"), master_docx=master)
    assert "1 | 综合网管 | 项目A |" in _text(res.technical_path)[0]


def test_prescribed_roles_follow_confirmed_team_only(tmp_path):
    master = _master(str(tmp_path / "m.docx"))
    trm, pkg = _trm_pkg()
    profile = _profile()
    profile.personnel = [Person(id="p1", name="王五", title="高级工程师"),
                         Person(id="p2", name="赵六", position="主管", major="电力", title="工程师"),
                         Person(id="p3", name="钱七", title="工程师"),
                         Person(id="p4", name="孙八", title="助理工程师")]
    profile.bid_context = {"team": {"members": [{"person_id": "p2", "role": "技术总负责人", "available": True}],
                                    "arrival_commitment": False}}
    res = generate(trm, pkg, profile, str(tmp_path / "out"), master_docx=master)
    rows, d = _personnel_rows(res.technical_path)
    assert len(rows) == 1 and rows[0].startswith("1 | 技术总负责人 | 赵六（主管 / 电力）")
    assert not any(name in d.element.body.xml for name in ("王五", "钱七", "孙八"))
    # 离线已选名单仍可能只有部分历史岗位；保留对缺项和扩行的回归。
    profile.bid_context = {"reference_assignments": {"p2": {"role": "技术总负责人"}}}
    res = generate(trm, pkg, profile, str(tmp_path / "reference"), master_docx=master)
    rows, d = _personnel_rows(res.technical_path)
    # 已确认的技术总负责人排在预设行；其余人只写待补充，克隆行不复制第 1 行的预设岗位
    assert rows[0].startswith("1 | 技术总负责人 | 赵六（主管 / 电力）")
    assert rows[1].startswith("2 | 【待补充：王五 本项目岗位】 | 王五")
    assert rows[3].startswith("4 | 【待补充：孙八 本项目岗位】 | 孙八")
    assert sum("技术总负责人" in row for row in rows) == 1
    text = "\n".join(p.text for p in d.paragraphs)
    assert "【待补充：格式表预设岗位尚未安排人员：生产进度负责人】" in text


def test_missing_company_facts_are_marked_not_left_blank(tmp_path):
    master = _master(str(tmp_path / "m.docx"))
    trm, pkg = _trm_pkg()
    profile = _profile()
    profile.address, profile.credit_code = "", ""
    res = generate(trm, pkg, profile, str(tmp_path / "out"), master_docx=master)
    text, _ = _text(res.commercial_path)
    # "标签：" 行与基本情况表：企业资料缺失写【待补充】，补资料后重新生成即可清零
    assert "地址：【待补充：企业地址】" in text and "投标人名称：测试企业" in text
    assert "注册地址 | 【待补充：企业基本情况表：注册地址】" in text
    assert "统一社会信用代码 | 【待补充：企业基本情况表：统一社会信用代码】" in text
    assert res.docx_todos[os.path.basename(res.commercial_path)]


def test_blank_form_tables_flags_unfilled_forms_only():
    from jb_rules import Context, review

    d = docx.Document()
    _table(d, [["姓名", "单位", "性别", "职称或职务", "承担的主要工作"],          # 服务团队表：行标签 + 全空
               ["负责人", "", "", "", ""], ["主要技术服务人员", "", "", "", ""]])
    _table(d, [["序号", "项目名称", "规定工期（天）", "响应工期（天）"],           # 工期表：只有序号
               ["1", "", "", ""], ["…", "", "", ""]])
    _table(d, [["序号", "项目名称", "金额"], ["1", "项目A", ""]])              # 已填写一部分
    _table(d, [["投标人：（盖章）", ""], ["日期：", ""]])                       # 两列签章表
    found = M.blank_form_tables(d)
    assert found == ["姓名｜单位｜性别｜职称或职务｜承担的主要工作", "序号｜项目名称｜规定工期（天）｜响应工期（天）"]

    trm, pkg = _trm_pkg()
    rep = review(Context(trm=trm, pkg=pkg, profile=_profile(), blank_tables={"技术文件.docx": found}))
    hit = [f for f in rep.findings if f.rule_id == "DOC-05"]
    assert len(hit) == 1 and hit[0].level == "需人工" and "2 张表未填写" in hit[0].message
    assert not any(f.rule_id == "DOC-05" and f.level == "否决" for f in rep.findings)
