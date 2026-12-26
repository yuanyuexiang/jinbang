"""旧版货物批次只读补缺。两个分标都有包 1，旧数据仅收录了规范封面。"""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from docx import Document
from jb_docgen import purchase_review, traceability
from jb_parser import PackageFiles, parse
from jb_parser.classify import GOODS_LIST_XLSX, SPEC_DOC
from jb_parser.trm import Material, SpecDoc
from jb_store import Project, session
from openpyxl import Workbook

BATCH = "4321-GK087"


def _bytes(document):
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


@pytest.fixture()
def archive(tmp_path):
    path = tmp_path / "test.zip"
    main = Document()
    main.add_paragraph("测试物资公开招标采购项目")
    main.add_paragraph(f"招标编号：{BATCH}")
    with ZipFile(path, "w") as batch:
        for i, name in enumerate(("测试甲设备", "测试乙设备"), 1):
            spec_id = f"A001-500000001-0000{i}"
            sheet = Workbook()
            sheet.active.append(["分标编号", "包名称", "物资描述", "数量", "技术规范书ID"])
            sheet.active.append([f"{BATCH}-10{i}", "包1", name, 3, spec_id])
            sheet.active.append([f"{BATCH}-10{i}", "包2", "其他物资", 4, ""])
            cover = Document()
            cover.add_paragraph("技术规范封面")
            body = Document()
            for j in range(15):
                body.add_paragraph(f"{name}第{j + 1}条要求")
            data = BytesIO()
            with ZipFile(data, "w") as pkg:
                pkg.writestr("招标文件.docx", _bytes(main))
                pkg.writestr(f"货物清单_{BATCH}_{name}20260102_090800_001.xlsx", _bytes(sheet))
                pkg.writestr(f"技术规范书/封面({spec_id}).docx", _bytes(cover))
                pkg.writestr(f"技术规范书/正文({spec_id}).docx", _bytes(body))
            batch.writestr(f"{i}/包1_完整招标文件_12{i}.zip", data.getvalue())
    legacy = parse(str(path), str(tmp_path / "parse"))
    for pkg in legacy.packages:
        pkg.sub_name = pkg.sub_no = pkg.identity_source = ""
        pkg.materials = [pkg.materials[0], Material(pkg="包2", desc="其他物资", qty="4")]
        pkg.materials[0].spec_id = ""
        cover = next(source for source in pkg.sources[SPEC_DOC] if "封面" in source)
        pkg.sources[SPEC_DOC] = [cover]
        pkg.spec_docs = [SpecDoc(source=cover, spec_id=pkg.spec_docs[0].spec_id, n_paragraphs=1)]
    return SimpleNamespace(zip_path=str(path), trm=legacy.model_dump(), trm_confirmed=None, results={})


def test_review_and_source_preview_share_verified_originals(client, archive):
    draft = deepcopy(archive.trm)
    draft["packages"][0]["sub_name"] = "已核对名称"
    draft["packages"][0]["project_unit"] = "手工填写"
    with session() as s:
        p = Project(filename="test.zip", zip_path=archive.zip_path, status="parsed",
                    trm=archive.trm, results={"purchase_draft": draft})
        s.add(p)
        s.flush()
        url = f"/api/projects/{p.id}"
    review = client.get(url + "/purchase-review").json()
    assert review["draft"] and not any(i["blocking"] for row in review["issues"] for i in row)
    value = review["value"]
    a, b = value["packages"]
    assert (a["sub_name"], a["project_unit"]) == ("已核对名称", "手工填写")
    assert (b["sub_no"], b["sub_name"]) == (f"{BATCH}-102", "测试乙设备")
    for i, pkg in enumerate((a, b)):
        material, = pkg["materials"]
        doc, = pkg["spec_docs"]
        assert material["pkg"] == "包1" and material["spec_id"] == doc["spec_id"]
        assert "正文" in doc["source"] and doc["source"] in pkg["sources"][SPEC_DOC]
        source = client.get(url + "/source-document", params={"pkg_index": i, "source": "spec:0"})
        assert source.status_code == 200, source.text
        assert source.json()["blocks"][0]["text"] == material["desc"] + "第1条要求"
    with session() as s:
        persisted = s.get(Project, p.id)
        assert persisted.trm == archive.trm and persisted.results["purchase_draft"] == draft
    forged = deepcopy(value)
    forged["packages"][0]["spec_docs"] = b["spec_docs"]
    assert client.put(url + "/trm", json=forged).status_code == 409
    b["sub_name"] = ""
    saved = client.put(url + "/trm", params={"draft": True, "revision": review["revision"]}, json=value)
    assert saved.status_code == 200, saved.text
    current = client.get(url + "/purchase-review").json()
    assert current["value"] == value and current["revision"] != review["revision"]
    assert client.put(url + "/trm", params={"revision": review["revision"]}, json=value).status_code == 409
    b["sub_name"] = "复核名称"
    assert client.put(url + "/trm", params={"revision": current["revision"]}, json=value).status_code == 200
    assert client.get(url + "/purchase-review").json()["value"] == value


def test_manual_confirmation_can_still_be_saved(client, archive):
    confirmed = deepcopy(archive.trm)
    confirmed["packages"][0].update(sub_no="人工编号", sub_name="人工名称")
    confirmed["packages"][1]["materials"][0]["qty"] = "7"
    draft = deepcopy(confirmed)
    draft["packages"][0]["sub_name"] = ""
    with session() as s:
        p = Project(filename="test.zip", zip_path=archive.zip_path, status="confirmed",
                    trm=archive.trm, trm_confirmed=confirmed, results={"purchase_draft": draft})
        s.add(p)
        s.flush()
        url = f"/api/projects/{p.id}"
    review = client.get(url + "/purchase-review").json()
    a, b = review["value"]["packages"]
    assert not a["sub_name"] and a["sub_no"] == "人工编号"
    assert b["materials"] == draft["packages"][1]["materials"]
    assert client.put(url + "/trm", params={"draft": True}, json=review["value"]).status_code == 200
    assert client.get(url + "/trm", params={"confirmed": True}).json() == confirmed


def test_same_id_parts_are_saved_and_previewed_by_path(client, archive, tmp_path, monkeypatch):
    parsed = parse(archive.zip_path, str(tmp_path / "parts"))
    pkg = parsed.packages[1]
    spec_id = pkg.spec_docs[0].spec_id
    pkg.spec_docs = []
    files = PackageFiles()
    for name in ("通用部分", "专用部分"):
        source = f"规范附件/{name}.doc"
        pkg.sources[SPEC_DOC].append(source)
        pkg.spec_docs.append(SpecDoc(source=source, spec_id=spec_id, n_paragraphs=12))
        converted = tmp_path / (name + ".docx")
        doc = Document()
        doc.add_paragraph(name + "原文")
        doc.save(converted)
        files.spec_docs[source] = str(converted)
    # 模拟转换后的原件和旧版按编号索引的结果，不能把第二份规范也定位到第一份。
    files.spec_docs[spec_id] = files.spec_docs[pkg.spec_docs[0].source]
    monkeypatch.setattr(purchase_review, "parse", lambda *_: parsed)
    monkeypatch.setattr(traceability, "package_files", lambda *a, **k: files)
    with session() as s:
        p = Project(filename="test.zip", zip_path=archive.zip_path, status="parsed", trm=archive.trm)
        s.add(p)
        s.flush()
        url = f"/api/projects/{p.id}"
    review = client.get(url + "/purchase-review").json()
    value = review["value"]
    docs = value["packages"][1]["spec_docs"]
    assert len(docs) == 2 and docs[0]["spec_id"] == docs[1]["spec_id"] == spec_id
    for i, name in enumerate(("通用部分", "专用部分")):
        result = client.get(url + "/source-document", params={"pkg_index": 1, "source": f"spec:{i}"})
        assert result.status_code == 200 and result.json()["filename"] == name + ".doc"
        assert result.json()["blocks"][0]["text"] == name + "原文"
    docs.reverse()
    assert client.put(url + "/trm", json=value).status_code == 409
    docs.reverse()
    assert client.put(url + "/trm", json=value).status_code == 200
    assert client.get(url + "/purchase-review").json()["value"] == value


def test_partial_or_unrelated_body_is_not_accepted(archive, tmp_path, monkeypatch):
    parsed = parse(archive.zip_path, str(tmp_path / "partial"))
    parsed.packages[0].conflicts = ["另一个分册无法读取"]
    parsed.packages[1].spec_docs[0].spec_id = "其他规范编号"
    monkeypatch.setattr(purchase_review, "parse", lambda *_: parsed)
    review = purchase_review.editor(archive)
    assert any(i["blocking"] and i["code"] == "source_conflict" for i in review["issues"][0])
    assert any(i["blocking"] and i["code"] == "spec_missing" for i in review["issues"][1])
    assert all("封面" in pkg.spec_docs[0].source for pkg in review["value"].packages)


def test_cached_review_is_isolated_and_invalidated_on_source_change(archive):
    value = purchase_review.editor(archive)["value"]
    value.packages[0].spec_docs.clear()
    value.packages[0].materials[0].qty = "99"
    restored = purchase_review.editor(archive)["value"].packages[0]
    assert restored.materials[0].qty == "3" and "正文" in restored.spec_docs[0].source
    Path(archive.zip_path).write_bytes(b"invalid test zip")
    review = purchase_review.editor(archive)
    assert review["value"].warnings and not review["value"].packages[0].sub_name
    assert any(issue["code"] == "spec_missing" for issue in review["issues"][0])


def test_rejects_mismatched_and_ambiguous_sources(archive):
    def unchanged():
        assert purchase_review.editor(archive)["value"].model_dump() == archive.trm

    original = archive.trm
    for field, altered in (("qty", "99"), ("desc", "另一物资"), ("spec_id", "其他编号")):
        archive.trm = deepcopy(original)
        for pkg in archive.trm["packages"]:
            pkg["materials"][0][field] = altered
        unchanged()
    archive.trm = deepcopy(original)
    a, b = archive.trm["packages"]
    a["sources"][GOODS_LIST_XLSX] = b["sources"][GOODS_LIST_XLSX]
    unchanged()
    archive.trm = deepcopy(original)
    archive.trm["packages"].reverse()
    unchanged()
    archive.trm = deepcopy(original)
    for pkg in archive.trm["packages"]:
        pkg["sources"][SPEC_DOC] = ["另一规范封面.docx"]
    unchanged()
    archive.trm = deepcopy(original)
    archive.trm["batch_no"] = "OTHER"
    unchanged()
