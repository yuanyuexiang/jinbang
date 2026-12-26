"""多分标同号包、同编号不同分册的端到端最小样例，只使用合成文档。"""
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from jb_agents.draft_context import requirement_sources
from jb_agents.preflight import generation_issues
from jb_docgen.builder import GenContext, append_spec_responses
from jb_docgen.techparams import product_for_spec
from jb_kb.models import CompanyProfile, Product
from jb_parser import legacy_word, package_files, parse, unpack
from jb_parser.trm import PackageTRM
from openpyxl import Workbook

CODE = "D123-123456789-00001"
FOLDER = f"技术规范书/附件（{CODE}）"
EQUIPMENT = ["检测单元", "报警单元"]


def _data(doc):
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


@pytest.fixture
def batch(tmp_path, monkeypatch):
    def volumes(source, budget, deadline):
        # RAR 二进制解包由 test_spec_rar 另测。模拟解包后的两个旧版 Word 文件。
        target = source.with_suffix("")
        target.mkdir()
        for name in EQUIPMENT:
            (target / (name + ".doc")).write_bytes(legacy_word._OLE + name.encode())
        return [(name + ".doc", 32) for name in EQUIPMENT]

    def convert(source):
        body = Document()
        body.add_paragraph("1 产品技术要求")
        for i in range(11):
            body.add_paragraph(f"（{i + 1}）{source.stem}须符合指标{i + 1}")
        return _data(body)

    monkeypatch.setattr(unpack, "_extract_rar", volumes)
    monkeypatch.setattr(legacy_word, "_convert", convert)
    path = tmp_path / "batch.zip"
    with ZipFile(path, "w") as outer:
        for i, sub in enumerate(["测试设备甲", "测试设备乙"]):
            main = Document()
            main.add_paragraph("测试项目公开招标采购")
            main.add_paragraph("招标编号：1234-GK567")
            main.add_paragraph(sub)
            cover = Document()
            cover.add_paragraph("技术规范专用部分")
            goods = Workbook()
            goods.active.append(["分标编号", "包名称", "物资描述", "数量", "技术规范编码"])
            for n in (1, 2):
                for equipment in EQUIPMENT:
                    goods.active.append([f"654321-1234567-000{i}", f"包{n}", equipment, n, CODE])
            payload = BytesIO()
            with ZipFile(payload, "w") as package:
                package.writestr("采购文件.docx", _data(main))
                package.writestr(f"货物清单_1234-GK567_{sub}20260101_010101_123.xlsx", _data(goods))
                package.writestr(f"{FOLDER}/扉页.docx", _data(cover))
                package.writestr(f"{FOLDER}/明细.rar", b"rar")
            outer.writestr(f"{sub}/包1_完整招标文件_123.zip", payload.getvalue())
    return str(path)


def test_volumes_keep_common_id_without_losing_originals(batch, tmp_path):
    trm = parse(batch, str(tmp_path / "trm"))
    assert len(trm.packages) == 2
    pkg = next(p for p in trm.packages if p.sub_name == "测试设备乙")
    assert not [i for i in generation_issues(trm, pkg) if i["blocking"]]
    assert [m.spec_id for m in pkg.materials] == [CODE, CODE]
    assert [m.pkg for m in pkg.materials] == ["包1", "包1"]
    assert [s.spec_id for s in pkg.spec_docs] == [CODE, CODE]
    files = package_files(batch, pkg, workdir=str(tmp_path / "read"))
    assert Document(files.main_doc).paragraphs[-1].text == "测试设备乙"
    assert set(files.spec_docs) == {s.source for s in pkg.spec_docs}
    sources, warnings = requirement_sources(trm, pkg, files.spec_docs)
    assert not warnings
    for i, name in enumerate(EQUIPMENT):
        assert name in sources[f"req-spec-{i}-1"]
        assert pkg.spec_docs[i].source.endswith(name + ".doc")
    proposal = Document()
    ctx = GenContext(trm, pkg, CompanyProfile(name="测试企业"), spec_paths=files.spec_docs)
    append_spec_responses(proposal, proposal.add_paragraph()._p, ctx)
    for name in EQUIPMENT:
        assert sum(f"{name}须符合指标1" == p.text[3:] for p in proposal.paragraphs) == 1
    assert not ctx.notes
    # 选择一个产品不得给同编号的另一项货物自动承诺参数。
    first, second = pkg.spec_docs
    first.title, second.title = EQUIPMENT
    product = Product(name=first.title)
    assert product_for_spec(pkg, first, product) == product
    assert product_for_spec(pkg, second, product) is None


def test_missing_or_ambiguous_evidence_does_not_select_a_sibling(batch, tmp_path):
    with pytest.raises(ValueError, match="不唯一"):
        package_files(batch, PackageTRM(pkg_no="包1"), workdir=str(tmp_path / "ambiguous"))
    trm = parse(batch, str(tmp_path / "trm"))
    pkg = next(p for p in trm.packages if p.sub_name == "测试设备乙")
    pkg.sources["goods_list_xlsx"] = ["其他清单.xlsx"]
    with pytest.raises(ValueError, match="来源不一致"):
        package_files(batch, pkg, workdir=str(tmp_path / "missing"))


def test_partial_conversion_is_not_a_complete_spec(batch, tmp_path, monkeypatch):
    convert = legacy_word._convert

    def partial(source):
        if source.stem == EQUIPMENT[1]:
            raise ValueError("转换失败")
        return convert(source)

    monkeypatch.setattr(legacy_word, "_convert", partial)
    trm = parse(batch, str(tmp_path / "parse"))
    for pkg in trm.packages:
        assert len(pkg.spec_docs) == 1
        assert any(i["blocking"] and "报警单元.doc" in i["message"]
                   for i in generation_issues(trm, pkg))


def test_bad_word_and_missing_converter_cannot_be_mistaken_for_content(tmp_path, monkeypatch):
    word = tmp_path / "spec.doc"
    word.write_bytes(b"not a doc")
    with pytest.raises(ValueError, match="格式"):
        legacy_word.readable_word(word, str(tmp_path))
    word.write_bytes(legacy_word._OLE)
    monkeypatch.setattr(legacy_word.shutil, "which", lambda _: None)
    with pytest.raises(ValueError, match="LibreOffice"):
        legacy_word.readable_word(word, str(tmp_path))
