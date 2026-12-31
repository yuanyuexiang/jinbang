"""脱敏转引型技术附件、报价明细匹配、旧项目回读和逐行响应。"""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pytest
from bid_fixtures import appoint_people
from docx import Document
from jb_agents.preflight import generation_issues
from jb_docgen import preparation, traceability
from jb_kb.models import CompanyProfile
from jb_parser import parse
from jb_parser.trm import TRM, PackageTRM
from jb_store import Project, session
from openpyxl import Workbook

BATCH = "测试企业小型配件采购项目"


def test_unrelated_package_preserves_legacy_fingerprint():
    data = TRM(packages=[PackageTRM(pkg_no="包1")]).model_dump()
    pkg, = data["packages"]
    assert "quote_spec" not in pkg and "use_quote_spec" not in pkg


def _bytes(doc):
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _sample(tmp_path, variant=""):
    main = Document()
    main.add_paragraph(BATCH)
    main.add_paragraph("采购编号：TEST-123")
    notice = Document()
    notice.add_paragraph(BATCH)
    notice.add_paragraph("邀请函")
    table = notice.add_table(rows=2, cols=4)
    for row, texts in zip(table.rows, [
        ("分标编号", "分标名称", "分包编号", "包名称"), ("标1", "配件", "包1", "配件"),
    ]):
        for cell, value in zip(row.cells, texts):
            cell.text = value
    sheet = Workbook()
    ws = sheet.active
    ws.append(["另一采购批次" if variant == "batch" else BATCH])
    ws.append(["标1包1：配件" + ("扩展" if variant == "label" else "")])
    ws.append(["序号", "物资名称", "数量", "单位", "报价"])
    ws.append([1, "接头" if variant == "generic" else "接头，型号：A", 2, "个", 987654])
    if variant == "unnumbered":
        ws.append([None, "未编号项", 3, "件"])
    ws.append([3 if variant == "gap" else 2, "配套螺钉", 4, "颗"])
    if variant == "duplicate":
        sheet.copy_worksheet(ws)
    nested = BytesIO()
    spec = Document()
    spec.add_paragraph("具体技术规范详见采购文件。")
    with ZipFile(nested, "w") as inner:
        inner.writestr("正文.docx", _bytes(spec))
        if variant == "unreadable":
            inner.writestr("损坏正文.docx", b"bad")
        if variant == "full":
            full = Document()
            for i in range(12):
                full.add_paragraph(f"专用要求第{i+1}条")
            inner.writestr("专用要求.docx", _bytes(full))
    path = tmp_path / "example.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("采购文件.docx", _bytes(main))
        archive.writestr("采购公告.docx", _bytes(notice))
        archive.writestr("附件-报价明细表.xlsx", _bytes(sheet))
        if variant == "different":
            ws["B4"] = "接头，型号：B"
            archive.writestr("另一版报价明细表.xlsx", _bytes(sheet))
        if variant != "absent":
            archive.writestr("技术规范书.zip", nested.getvalue())
    return path


@pytest.mark.parametrize("variant", [
    "batch", "label", "generic", "unnumbered", "gap", "duplicate", "different", "absent",
    "unreadable", "full",
])
def test_no_unsafe_substitution(tmp_path, variant):
    t = parse(str(_sample(tmp_path, variant)), str(tmp_path / "parse"))
    pkg, = t.packages
    assert not pkg.quote_spec
    pkg.use_quote_spec = True
    assert not pkg.uses_quote_spec
    blocking = [issue for issue in generation_issues(t, pkg) if issue["blocking"]]
    if variant == "full":
        assert not blocking and not pkg.spec_docs[0].reference_only
    else:
        assert "spec_missing" in {issue["code"] for issue in blocking}


def test_legacy_review_and_company_response(client, tmp_path):
    path = _sample(tmp_path)
    t = parse(str(path), str(tmp_path / "parse"))
    pkg, = t.packages
    assert pkg.quote_spec and pkg.quote_spec.rows == [4, 5]
    assert any(i["field"] == "use_quote_spec" for i in generation_issues(t, pkg))
    legacy = t.model_dump()
    for key in ("quote_spec", "use_quote_spec"):
        legacy["packages"][0].pop(key)
    with path.open("rb") as file:
        upload = client.post("/api/projects", files={"file": (path.name, file, "application/zip")})
    pid = upload.json()["id"]
    url = f"/api/projects/{pid}"
    with session() as s:
        s.get(Project, pid).trm = legacy
    for name in ("甲企业", "乙企业"):
        assert client.put(f"/api/profiles/{name}", json={"name": name}).status_code == 200
    params = {"profile": "甲企业", "pkg_index": 0}
    draft = dict(params, with_draft=False, allow_incomplete=True)
    assert client.post(url + "/generate", params=draft).status_code == 409
    review = client.get(url + "/purchase-review").json()
    data = review["value"]
    source = data["packages"][0]
    assert source["quote_spec"]["rows"] == [4, 5] and not source["use_quote_spec"]
    source["use_quote_spec"] = True
    for forged in ("materials", "quote_spec"):
        changed = deepcopy(data)
        changed["packages"][0][forged] = [] if forged == "materials" else None
        assert client.put(url + "/trm", json=changed).status_code in (400, 409, 422)
    result = client.put(url + "/trm", params={"revision": review["revision"]}, json=data)
    assert result.status_code == 200, result.text

    def state(company="甲企业"):
        return client.get(url + "/preparation", params=dict(params, profile=company)).json()

    def save(answers, confirmed=False):
        facts = dict(source="产品资料", quote_basis_confirmed=confirmed, quote_responses=answers)
        return client.put(url + "/preparation/commercial", params=params,
                          json={"revision": state()["revision"], "data": facts})

    assert [i["line"] for i in state()["quote_items"]] == [4, 5]
    with session() as s:
        appoint_people(s, s.get(Project, pid), '甲企业')
    assert save({"row_9": "型号A"}).status_code >= 400
    assert save({"row_4": "完全响应"}).status_code >= 400
    assert save({"row_4": "甲接头A", "row_5": "  "}).status_code == 200
    assert "还有 1 项" in str(state()["readiness"]["confirmations"])
    assert client.post(url + "/generate", params=dict(draft, allow_incomplete=False)).status_code == 409
    response = client.post(url + "/generate", params=draft)
    assert response.status_code == 202, response.text
    task = client.get("/api/tasks/" + response.json()["task_id"]).json()
    assert task["status"] == "done" and task["result"]["summary"]["export_blocked"]
    filename = next(f for f in task["result"]["files"] if "技术文件" in f)
    doc = Document(BytesIO(client.get(url + "/files/" + filename).content))
    table, = [tb for tb in doc.tables if "我方技术响应" in tb.rows[0].cells[-1].text]
    assert table.rows[1].cells[-1].text == "甲接头A"
    assert "待补充" in table.rows[2].cells[-1].text and "987654" not in doc.element.body.xml
    assert save({"row_4": "甲接头A", "row_5": "甲螺钉M5"}, True).status_code == 200
    assert "物资清单" not in str(state()["readiness"]["confirmations"])
    assert not state("乙企业")["facts"]["commercial"]["confirmation"]
    with session() as s:
        p = s.get(Project, pid)
        records = [x for x in traceability.catalog(p, 0) if x["group"] == "specification"]
        assert len(records) == 2 and "第4行" in records[0]["source"]
        assert not preparation.apply_facts(p, 0, CompanyProfile(name="乙企业")).bid_context["commercial"]
