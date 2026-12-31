"""列表工作流摘要的隔离、正式门禁一致性与批量成本。"""

import os
from pathlib import Path

import docx
import pytest
from bid_fixtures import appoint_people
from jb_docgen import dashboard, workflow
from jb_kb import repo
from jb_kb.models import Certificate, CompanyProfile
from jb_parser.trm import TRM, PackageTRM, SpecDoc
from jb_store import Profile, Project, Task, get_engine, session
from sqlalchemy import event

URL = "/api/dashboard/workflows"


def _project(s, count=2, confirmed=True):
    t = TRM(
        batch_name="示例项目",
        batch_no="DEMO",
        packages=[
            PackageTRM(
                sub_no=f"标{i + 1}",
                sub_name="设备",
                pkg_no="包1",
                spec_docs=[SpecDoc(source="原件机密", n_paragraphs=14)],
                budget_yuan=1234567,
                max_price="报价明细保密",
            )
            for i in range(count)
        ],
    ).model_dump()
    p = Project(
        filename="采购文件.zip",
        zip_path="不存在的模拟原件.zip",
        trm=t,
        trm_confirmed=t if confirmed else None,
        status="confirmed" if confirmed else "parsed",
    )
    s.add(p)
    s.flush()
    return p


def _generate(s, project, index, company, review=True):
    from jb_api.main import UPLOAD_DIR

    if not s.get(Profile, company):
        repo.save_profile(
            s,
            company,
            CompanyProfile(
                name=company, certificates=[Certificate(name="示例证照", number="证件号码保密")]
            ),
        )
    appoint_people(s, project, company, index)
    task = Task(
        project_id=project.id,
        kind="generate",
        status="done",
        result={"draft_markdown": "正文保密"},
    )
    s.add(task)
    s.flush()
    directory = Path(UPLOAD_DIR) / project.id / "out"
    directory.mkdir(exist_ok=True, parents=True)
    file = directory / f"文件名保密-{task.id}.docx"
    doc = docx.Document()
    doc.add_paragraph("示例技术文件")
    doc.save(file)
    artifact = {
        "id": task.id,
        "pkg_index": index,
        "pkg_no": "包1",
        "profile": company,
        "created_at": task.created_at.isoformat(),
        "files": {file.name: workflow.file_hash(file)},
        "input_hash": workflow.inputs(s, project, company, index)[2],
    }
    if review:
        artifact["review"] = {
            "generation_id": task.id,
            "blocked": False,
            "rules_hash": workflow.rules_hash(s),
            "markdown": "审查正文保密",
        }
    workflow.save_artifact(project, artifact)
    return task.id, file


def _request(client, *ids):
    result = client.post(URL, json={"project_ids": ids})
    assert result.status_code == 200, result.text
    for secret in ("保密", "原件机密", "1234567", "EXCEPTION_DETAILS"):
        assert secret not in result.text
    return result.json()


def _same_as_workflow(client, pid, package):
    flow = client.get(
        f"/api/projects/{pid}/workflow",
        params={"pkg_index": package["pkg_index"], "profile": package["profile"] or ""},
    ).json()
    for key in ("pkg_index", "result_key", "profile", "generation_id", "next_action", "can_export"):
        assert package[key] == flow[key]
    assert {i["code"] for i in package["issues"]} == {i["code"] for i in flow["issues"]}


def test_limit_auth_order_and_unavailable(client):
    assert _request(client) == []
    for ids in (["a"] * 21, ["../a"], [""], [123]):
        assert client.post(URL, json={"project_ids": ids}).status_code == 422
    with session() as s:
        p, empty = _project(s, 1, False), _project(s, 0)
        broken = _project(s, 1)
        broken.trm_confirmed = {"packages": "EXCEPTION_DETAILS"}
    rows = _request(client, empty.id, "missing", p.id, p.id, broken.id)
    assert [r["project_id"] for r in rows] == [empty.id, "missing", p.id, broken.id]
    assert all(not rows[i]["packages"] and rows[i]["error"] for i in (0, 1, 3))
    assert rows[2]["packages"][0]["next_action"] == "confirm_trm"
    client.headers.pop("Authorization")
    assert client.post(URL, json={"project_ids": [p.id]}).status_code == 401


def test_ungenerated_preflight_and_project_tasks(client):
    with session() as s:
        p = _project(s, 3)
        t = TRM.model_validate(p.trm_confirmed)
        t.packages[1].spec_docs = []
        t.packages[2].conflicts = ["报价明细保密"]
        p.trm_confirmed = t.model_dump()
        s.add(Task(project_id=p.id, kind="suggest", status="running"))
    (row,) = _request(client, p.id)
    assert row["error"] is None
    a, b, c = row["packages"]
    _same_as_workflow(client, p.id, a)
    assert a["next_action"] == "prepare" and a["profile"] is None and not a["can_export"]
    assert b["next_action"] == c["next_action"] == "confirm_trm"
    assert b["issues"][0]["code"] == "spec_missing"
    assert c["issues"][0]["code"] == "source_conflict"
    with session() as s:
        s.add(Task(project_id=p.id, kind="generate", status="queued"))
    (row,) = _request(client, p.id)
    assert all(pkg["next_action"] == "wait" for pkg in row["packages"])


def test_newest_company_repeat_package_and_invalidations(client):
    with session() as s:
        p = _project(s)
        _generate(s, p, 0, "甲企业")
        latest, _ = _generate(s, p, 0, "乙企业", review=False)
        other, _ = _generate(s, p, 1, "甲企业")
    (row,) = _request(client, p.id)
    assert row["error"] is None
    a, b = row["packages"]
    assert [a["result_key"], b["result_key"]] == ["0:标1:包1", "1:标2:包1"]
    assert (a["profile"], a["generation_id"], a["next_action"]) == ("乙企业", latest, "review")
    assert b["generation_id"] == other and b["can_export"]
    for pkg in (a, b):
        _same_as_workflow(client, p.id, pkg)
    assert client.put("/api/config/rules/DOC-01", json={"enabled": False}).status_code == 200
    updated = _request(client, p.id)[0]["packages"][1]
    _same_as_workflow(client, p.id, updated)
    assert updated["next_action"] == "review" and not updated["can_export"]
    assert client.patch(f"/api/projects/{p.id}", json={"deadline": "2030-01-01 12:00"}).is_success
    stale = _request(client, p.id)[0]["packages"][1]
    _same_as_workflow(client, p.id, stale)
    assert stale["next_action"] == "prepare"
    assert 'confirmation_stale' in {i['code'] for i in stale['issues']}


def test_no_cross_project_or_corrupt_artifact(client):
    with session() as s:
        p, wrong, unsafe = _project(s, 1), _project(s, 1), _project(s, 1)
        _generate(s, p, 0, "甲企业")
        wrong.results = p.results
        tid, file = _generate(s, unsafe, 0, "乙企业")
        artifact = workflow.artifacts(unsafe)[tid]
        workflow.save_artifact(unsafe, {**artifact, "files": {f"../{file.name}": ""}})
    bad, traversal, good = _request(client, wrong.id, unsafe.id, p.id)
    assert all(r["error"] and not r["packages"] for r in (bad, traversal))
    assert good["packages"][0]["can_export"]


def test_file_cache_and_same_size_edit_with_restored_mtime(client, monkeypatch):
    with session() as s:
        p = _project(s, 1)
        _, file = _generate(s, p, 0, "甲企业")
    original = workflow.file_hash
    reads = []

    def tracked(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(workflow, "file_hash", tracked)
    for _ in range(2):
        assert _request(client, p.id)[0]["packages"][0]["can_export"]
    assert len(reads) == 1
    stat = file.stat()
    with file.open("r+b") as stream:
        stream.write(b"X")
    os.utime(file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    changed = _request(client, p.id)[0]["packages"][0]
    assert len(reads) == 2
    assert not changed["can_export"] and changed["next_action"] == "regenerate"
    assert "file_changed" in {i["code"] for i in changed["issues"]}


@pytest.mark.parametrize("generated", [False, True])
def test_bounded_read_only_queries(client, generated):
    from jb_api.main import UPLOAD_DIR

    with session() as s:
        p = _project(s, 6)
        if generated:
            for index in range(6):
                _generate(s, p, index, f"企业{index}")
            profile = s.get(Profile, "企业0")
            profile.data = {**profile.data, "personnel": []}  # 旧格式，禁止查询时自动迁移。
    queries = []

    def record(_conn, _cursor, sql, *_args):
        queries.append(sql)

    event.listen(get_engine(), "before_cursor_execute", record)
    try:
        with session() as s:
            (row,) = dashboard.summarize(s, [p.id], UPLOAD_DIR)
    finally:
        event.remove(get_engine(), "before_cursor_execute", record)
    assert row.error is None and len(row.packages) == 6
    assert all(pkg.can_export == generated for pkg in row.packages)
    assert all(q.lstrip().startswith("SELECT") for q in queries)
    assert len(queries) <= (12 if generated else 2)
    assert all("tasks.result" not in sql for sql in queries)


def test_openapi_and_unknown_profile(client):
    schema = client.get("/openapi.json").json()
    operation = schema["paths"][URL]["post"]
    assert "requestBody" in operation
    output = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert output["type"] == "array" and output["items"]["$ref"].endswith("/ProjectSummary")
    assert (
        schema["components"]["schemas"]["WorkflowRequest"]["properties"]["project_ids"]["maxItems"]
        == 20
    )
    with session() as s:
        project = _project(s, 1)
        _generate(s, project, 0, "企业甲")
        profile = s.get(Profile, "企业甲")
        profile.data = {"name": "企业甲", "personnel": 42}
    package = _request(client, project.id)[0]["packages"][0]
    assert not package["can_export"] and package["next_action"] == "prepare"
    assert any(i["code"] == "inputs_missing" for i in package["issues"])


def test_active_then_placeholders_after_review(client):
    with session() as s:
        p = _project(s, 1)
        tid, file = _generate(s, p, 0, "企业甲")
        document = docx.Document(file)
        document.add_paragraph("【待补充：原件机密】")
        document.save(file)
        artifact = workflow.artifacts(p)[tid]
        workflow.save_artifact(p, {**artifact, "files": {file.name: workflow.file_hash(file)}})
        activity = Task(project_id=p.id, kind="parse", status="running")
        s.add(activity)
    package = _request(client, p.id)[0]["packages"][0]
    assert package["next_action"] == "wait"
    assert not package["can_export"]
    with session() as s:
        s.get(Task, activity.id).status = "done"
    package = _request(client, p.id)[0]["packages"][0]
    _same_as_workflow(client, p.id, package)
    assert not package["can_export"] and package["next_action"] == "resolve"
    assert any(i["code"] == "placeholders" for i in package["issues"])
