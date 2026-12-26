"""老式货物规范的合并表头、投标人响应栏及项目单位选填表。"""
import pytest
from docx import Document
from docx.oxml import OxmlElement
from jb_docgen import master
from jb_docgen.placeholders import scan_docx
from jb_docgen.spec_response import append_spec, respond_table
from jb_kb.models import Product
from jb_parser.extract import extract_spec


def _values(row, texts):
    for cell, value in zip(master.distinct_cells(row), texts):
        cell.text = value


def _table(doc, cols):
    table = doc.add_table(rows=12, cols=cols)
    column = cols - 2
    table.cell(0, 0).merge(table.cell(0, cols - 1)).text = "1．技术特性参数表"
    table.cell(1, 0).merge(table.cell(1, 2)).text = "项目单位："
    table.cell(1, 3).merge(table.cell(1, cols - 1)).text = "项目名称："
    table.cell(2, 0).merge(table.cell(2, column - 1)).text = "项目货物需求"
    table.cell(2, column).merge(table.cell(2, cols - 1)).text = "投标人响应（既有验证）值"
    if cols == 7:
        for i in range(3, 10):
            table.cell(i, 3).merge(table.cell(i, 4))
    rows = [
        ("序号", "参数名称", "单位", "数值/要求", "数值", "备 注"),
        ("1", "基础要求（*）", "—", "—", "—", "—"),
        ("1.1", "外形", "—", "说明外形", "—", ""),
        ("1.2", "端口数量", "路", "≥8路", "", ""),
        ("1.3", "整机参数", "—", "主机1台，电源2组", "", "原注"),
        ("1.4", "电源模块", "个", "≥2个", "既有内容", ""),
        ("1.5", "容量", "GB", "≥5GB", "", ""),
    ]
    for i, values in enumerate(rows, 3):
        _values(table.rows[i], values)
    table.cell(10, 0).merge(table.cell(10, cols - 1)).text = "注：不得变更项目要求"
    table.cell(11, 0).text = "填写\n规定"
    table.cell(11, 1).merge(table.cell(11, cols - 1)).text = "注明验证依据"
    return table


@pytest.mark.parametrize("columns", (6, 7))
@pytest.mark.parametrize("with_product", (False, True))
def test_goods_response_only_changes_empty_value_cells(tmp_path, columns, with_product):
    doc = Document()
    table = _table(doc, columns)
    path = tmp_path / "技术规范书.docx"
    doc.save(path)
    spec = extract_spec(str(path), path.name)
    assert [row.name for row in spec.param_rows] == ["端口数量", "整机参数", "容量"]
    assert all(row.star for row in spec.param_rows)
    before = [[cell._tc.xml for cell in row.cells] for row in table.rows]
    product = Product(params={"端口数量": "16路", "电源": "3组", "容量": "null"}) if with_product else None
    following = []
    assert respond_table(table, product, following=following) == 3
    assert len(table.columns) == columns
    for i, row in enumerate(table.rows):
        for j, cell in enumerate(row.cells):
            if i in (6, 7, 9) and j == columns - 2:
                if i == 6 and with_product:
                    assert cell.text == "16路"
                else:
                    assert cell.text.startswith("【待补充：") and "主机1台" not in cell.text
            else:
                assert cell._tc.xml == before[i][j]
    assert any("报告值或实测值" in message for message in following)
    assert any("项目单位、项目名称" in message for message in following)


def test_protected_cell_leaves_a_blocking_reminder_after_the_table(tmp_path):
    doc = Document()
    table = _table(doc, 7)
    cell = table.cell(6, 5)
    cell.paragraphs[0].add_run()._r.append(OxmlElement("w:sym"))
    src = tmp_path / "old.docx"
    doc.save(src)
    dest = Document()
    append_spec(dest, dest.add_paragraph("原件")._p, str(src), None, "规范", preserve_columns=True)
    result = tmp_path / "output.docx"
    dest.save(result)
    copied = Document(result).tables[0].cell(6, 5)
    assert not copied.text and copied._tc.xpath(".//w:sym")
    assert any("端口数量" in item and "原件内容" in item for item in scan_docx(str(result)))


def test_components_and_buyer_options_preserve_original_tables():
    doc = Document()
    components = doc.add_table(rows=5, cols=9)
    components.cell(0, 0).merge(components.cell(0, 8)).text = "2．组件材料配置表"
    components.cell(2, 5).merge(components.cell(2, 8)).text = "投标人（唯一确定）响应"
    _values(components.rows[4], ("1", "测试组件", "原件要求", "件", "5", "", "", "", ""))
    options = doc.add_table(rows=3, cols=5)
    _values(options.rows[0], ("项目单位：见清单", "项目名称：见清单"))
    _values(options.rows[1], ("序号", "参数名称", "单位", "项目需求标准选项值", "项目需求值或表述"))
    _values(options.rows[2], ("1", "长度", "米", "A", ""))
    selection = doc.add_table(rows=2, cols=2)
    _values(selection.rows[0], ("2.1组件材料选填表", ""))
    _values(selection.rows[1], ("1", ""))
    for table in (components, options, selection):
        before = table._tbl.xml
        following = []
        assert respond_table(table, None, following=following) == 0
        assert table._tbl.xml == before
        if table is components:
            assert len(following) == 1 and "测试组件" in following[0] and "待补充" in following[0]
        else:
            assert not following
