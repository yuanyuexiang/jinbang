"""正式导出的 API 回归：真实规则引擎 + 合成文档，不依赖客户样本或 PDF 服务。"""
from pathlib import Path

import docx
import pytest
from bid_fixtures import appoint_people
from jb_docgen import GenResult
from jb_docgen.placeholders import scan_docx
from jb_parser.trm import TRM, PackageTRM, SpecDoc, SubmissionItem
from jb_store import Project, Task, session


@pytest.fixture()
def bid(client, tmp_path, monkeypatch):
    from jb_api import main

    body = {"text": "已核对的投标正文"}

    def generate(trm, pkg, profile, out_dir, *args, **kwargs):
        paths = []
        for kind in ("商务", "技术"):
            path = Path(out_dir) / f"{kind}文件_{pkg.sub_no}{pkg.pkg_no}.docx"
            d = docx.Document()
            d.core_properties.author = "测试作者"
            d.add_paragraph(profile.name + "\n" + body["text"])
            d.save(path)
            paths.append(str(path))
        return GenResult(*paths, docx_todos={Path(p).name: scan_docx(p) for p in paths},
                         technical_conflict=body.get('technical_conflict', ''),
                         layout_issues={Path(paths[0]).name: [body['layout_issue']]}
                         if body.get('layout_issue') else {})

    monkeypatch.setattr("jb_docgen.generate", generate)
    client.put("/api/profiles/测试企业", json={"name": "测试企业"})
    trm = TRM(batch_name="合成采购", batch_no="TEST001",
              packages=[PackageTRM(sub_no="A", sub_name="服务A", pkg_no="包1",
                                   spec_docs=[SpecDoc(source="合成正文", n_paragraphs=20)]),
                        PackageTRM(sub_no="B", sub_name="服务B", pkg_no="包1",
                                   spec_docs=[SpecDoc(source="合成正文", n_paragraphs=20)])],
              submission_table=[SubmissionItem(section="商务文件", item="基本情况")]).model_dump()
    with session() as s:
        p = Project(filename="合成.zip", zip_path="", trm=trm, trm_confirmed=trm,
                    status="confirmed")
        s.add(p)
        s.flush()
        pid = p.id
        folder = Path(main.UPLOAD_DIR) / pid
        folder.mkdir(parents=True)
        p.zip_path = str(folder / "合成.zip")
        for index in range(2):
            appoint_people(s, p, '测试企业', index)
    return {"client": client, "id": pid, "url": f"/api/projects/{pid}", "folder": folder,
            "body": body, "trm": trm}


def generate(bid, index=0):
    c, url = bid["client"], bid["url"]
    r = c.post(url + "/generate", params={"profile": "测试企业", "pkg_index": index})
    assert r.status_code == 202, r.text
    task = c.get("/api/tasks/" + r.json()["task_id"]).json()
    assert task["status"] == "done", task
    return task["result"]["files"][0]


def review(bid, index=0):
    return bid["client"].post(bid["url"] + "/review",
                              params={"profile": "测试企业", "pkg_index": index})


def export(bid, filename, **params):
    r = bid["client"].post(bid["url"] + "/export",
                           params={"filename": filename, "pdf": False, **params})
    assert r.status_code == 200, r.text
    return r.json()


def state(bid, index=0):
    return bid["client"].get(bid["url"] + "/workflow", params={"pkg_index": index}).json()


def test_confirmation_review_and_force_gate(bid):
    with session() as s:
        s.get(Project, bid["id"]).trm_confirmed = None
    name = generate(bid)
    assert "采购信息尚未核对，请先核对并保存采购信息" in export(bid, name)["blocked_by"]
    assert review(bid).status_code == 409
    bid["client"].put(bid["url"] + "/trm", json=bid["trm"])
    assert "当前标书尚未检查，请先检查投标文件" in export(bid, name)["blocked_by"]
    assert review(bid).json()["blocked"] is False
    assert export(bid, name, force=True)["ok"] is False
    assert export(bid, name)["ok"] is True


def test_layout_issue_blocks_formal_but_keeps_draft_download(bid):
    bid['body']['layout_issue'] = '未能应用采购文件规定的格式'
    name = generate(bid)
    assert review(bid).json()['blocked'] is False
    assert state(bid)['generation']['summary']['layout_issues'][name] == [
        '未能应用采购文件规定的格式'
    ]
    assert '商务文件 · 未能应用采购文件规定的格式' in export(bid, name)['blocked_by']
    assert bid['client'].get(bid['url'] + '/files/' + name).status_code == 200


def test_fixed_technical_declaration_conflict_blocks_formal_export_only(bid):
    conflict = '技术参数与技术偏差表固定声明“无偏差”冲突'
    bid['body']['technical_conflict'] = conflict
    name = generate(bid)
    assert review(bid).json()['blocked'] is False
    flow = state(bid)
    assert flow['can_review'] and not flow['can_export']
    assert {'code': 'technical_conflict', 'message': conflict} in flow['issues']
    assert conflict in export(bid, name)['blocked_by']
    assert bid['client'].get(bid['url'] + '/files/' + name).status_code == 200
    del bid['body']['technical_conflict']
    corrected = generate(bid)
    assert not review(bid).json()['blocked'] and export(bid, corrected)['ok']


def test_formal_copy_repeat_export_and_restored_review(bid, monkeypatch):
    name = generate(bid)
    path = bid["folder"] / "out" / name
    before = path.read_bytes()
    rep = review(bid).json()
    assert state(bid)["review"]["findings"] == rep["findings"]
    assert state(bid)["generation"]["files"][0] == name

    def pdf(path, out_dir=None):
        target = Path(path).with_suffix(".pdf")
        target.write_bytes(b"%PDF-1.4\n%%EOF")
        return str(target), "test converter"

    monkeypatch.setattr("jb_docgen.export.to_pdf", pdf)
    result = export(bid, name, pdf=True)
    assert result["ok"] and result["pdf"]
    assert path.read_bytes() == before
    formal = bid["folder"] / "out" / result["docx"]
    assert docx.Document(formal).core_properties.author == ""
    response = bid["client"].get(bid["url"] + "/files/" + result["pdf"])
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert export(bid, name)["ok"]
    assert len(state(bid)["exports"]) == 2


@pytest.mark.parametrize("change", ["trm", "profile", "attachment", "date"])
def test_changed_inputs_require_regeneration_and_revoke_download(bid, change):
    name = generate(bid)
    review(bid)
    formal = export(bid, name)["docx"]
    c, url = bid["client"], bid["url"]
    if change == "trm":
        bid["trm"]["key_terms"]["validity_days"] = 120
        c.put(url + "/trm", json=bid["trm"])
    elif change == "profile":
        c.put("/api/profiles/测试企业", json={"name": "测试企业", "credit_code": "changed"})
    elif change == "date":
        c.patch(url, json={"open_time": "2030-01-01 09:00"})
    else:
        from jb_store.models import KbAttachment
        with session() as s:
            s.add(KbAttachment(company="测试企业", filename="证明.pdf", content_type="application/pdf",
                               size=10, sha256="new", storage_path="synthetic"))
    assert export(bid, name)["ok"] is False
    assert review(bid).status_code == 409
    assert c.get(url + "/files/" + formal).status_code == 409
    assert state(bid)["exports"] == []
    if change in ('trm', 'profile'):
        with session() as s:
            appoint_people(s, s.get(Project, bid['id']), '测试企业')
    new_name = generate(bid)
    assert new_name != name
    assert export(bid, new_name)["ok"] is False
    assert review(bid).status_code == 200
    assert export(bid, new_name)["ok"] is True
    assert export(bid, name)["ok"] is False


def test_rule_change_requires_review_and_todos_cannot_be_disabled(bid):
    name = generate(bid)
    review(bid)
    c = bid["client"]
    assert c.put("/api/config/rules/DOC-01", json={"enabled": False}).status_code == 200
    assert "文件检查规则已修改，请重新检查标书" in export(bid, name)["blocked_by"]
    assert review(bid).status_code == 200
    assert export(bid, name)["ok"]
    bid["body"]["text"] = "【待补充：营业执照】"
    name = generate(bid)
    assert review(bid).json()["blocked"] is False
    assert export(bid, name)["ok"] is False


def test_veto_blocks_even_without_placeholders(bid):
    bid["body"]["text"] = "W-2025-OTHER-Z01"
    name = generate(bid)
    rep = review(bid).json()
    assert rep["blocked"] and any(f["rule_id"] == "DOC-04" for f in rep["findings"])
    assert export(bid, name)["ok"] is False
    assert export(bid, name, force=True)["ok"] is False


def test_identical_package_numbers_do_not_share_review(bid):
    first = generate(bid, 0)
    second = generate(bid, 1)
    assert first != second
    review(bid, 0)
    assert export(bid, first)["ok"] is True
    assert export(bid, second)["ok"] is False
    assert state(bid, 0)["generation_id"] != state(bid, 1)["generation_id"]
    assert state(bid, 1)["review"] is None
    matrix = bid["client"].get(bid["url"] + "/submission-matrix", params={"pkg_index": 1}).json()
    assert matrix["rows"][0]["generated_file"] == second
    r = bid["client"].post(bid["url"] + "/review", params={"profile": "另一企业"})
    assert r.status_code == 409


@pytest.mark.parametrize("damage", ["delete", "edit"])
def test_any_changed_document_blocks_entire_version(bid, damage):
    name = generate(bid)
    review(bid)
    other = bid["folder"] / "out" / state(bid)["generation"]["files"][1]
    if damage == "delete":
        other.unlink()
    else:
        other.write_bytes(b"broken docx")
    flow = state(bid)
    assert flow["stale"] and flow["review_stale"] and flow["next_action"] == "regenerate"
    assert not flow["can_review"] and not flow["can_export"]
    assert "file_changed" in {issue["code"] for issue in flow["issues"]}
    assert export(bid, name)["ok"] is False
    assert review(bid).status_code == 409


def test_legacy_draft_and_running_generation(bid):
    folder = bid["folder"] / "out"
    folder.mkdir()
    d = docx.Document()
    d.save(folder / "legacy.docx")
    assert bid["client"].get(bid["url"] + "/files/legacy.docx").status_code == 200
    assert export(bid, "legacy.docx")["ok"] is False
    name = generate(bid)
    review(bid)
    with session() as s:
        s.add(Task(project_id=bid["id"], kind="generate", status="queued"))
    assert export(bid, name)["ok"] is False
    assert review(bid).status_code == 409
    assert state(bid)["active_task_id"]
    assert bid["client"].post(bid["url"] + "/generate", params={"profile": "测试企业"}).status_code == 409


def test_open_date_used_by_review(bid):
    c = bid["client"]
    c.put("/api/profiles/测试企业", json={"name": "测试企业", "certificates": [
        {"name": "过期证书", "valid_until": "2025-01-01"}]})
    c.patch(bid["url"], json={"open_time": "2030-01-01 09:00"})
    with session() as s:
        appoint_people(s, s.get(Project, bid['id']), '测试企业')
    name = generate(bid)
    rep = review(bid).json()
    assert any(f["rule_id"] == "SG-13" for f in rep["findings"])
    assert export(bid, name)["ok"] is False


def test_change_during_conversion_prevents_publication(bid, monkeypatch):
    from jb_docgen import workflow
    from jb_store import Profile

    name = generate(bid)
    review(bid)
    original = workflow.export

    def convert(path, want_pdf=True):
        result = original(path, want_pdf=False)
        with session() as s:
            row = s.get(Profile, "测试企业")
            row.data = {**row.data, "credit_code": "updated-during-conversion"}
        return result

    monkeypatch.setattr(workflow, "export", convert)
    assert export(bid, name)["ok"] is False
    assert not list((bid["folder"] / "out").glob("正式_*"))


def test_duplicate_package_summaries_are_isolated(bid):
    generate(bid, 0)
    generate(bid, 1)
    review(bid, 0)
    review(bid, 1)
    c, url = bid['client'], bid['url']
    assert c.post(url + '/qualify', params={'profile': '测试企业'}).status_code == 200
    for index in (0, 1):
        assert c.post(url + '/score', params={'profile': '测试企业', 'pkg_index': index}).status_code == 200
    detail = c.get(url + '/detail').json()
    keys = {row['result_key'] for row in detail['package_list']}
    assert len(keys) == 2
    for kind in ('generate', 'review', 'score'):
        assert set(detail['results'][kind]) == keys
    assert set(detail['results']['qualify']['verdicts']) == keys


def test_score_rejects_wrong_package_project_and_stale_inputs(bid):
    generate(bid, 0)
    task = state(bid, 0)['generation_id']
    c, url = bid['client'], bid['url']
    params = {'profile': '测试企业', 'task_id': task}
    assert c.post(url + '/score', params=params).status_code == 200
    assert c.post(url + '/score', params={**params, 'pkg_index': 1}).status_code == 409
    assert c.post(url + '/score', params={**params, 'pkg_index': -1}).status_code == 400
    assert c.post(url + '/score', params={**params, 'pkg_index': 9}).status_code == 400
    with session() as s:
        original = s.get(Project, bid['id'])
        other = Project(filename='other.zip', zip_path='', trm=original.trm,
                        trm_confirmed=original.trm_confirmed)
        s.add(other)
        s.flush()
        other_id = other.id
    assert c.post(f'/api/projects/{other_id}/score', params=params).status_code == 409
    c.put('/api/profiles/测试企业', json={'name': '测试企业', 'credit_code': 'changed'})
    assert c.post(url + '/score', params=params).status_code == 409


def test_package_selection_is_scoped_and_revokes_previous_exports(bid):
    c, url = bid['client'], bid['url']
    a = c.post('/api/profiles/测试企业/personnel', json={'name': 'A'}).json()
    b = c.post('/api/profiles/测试企业/personnel', json={'name': 'B', 'status': 'draft'}).json()
    name = generate(bid)
    review(bid)
    formal = export(bid, name)['docx']
    params = {'profile': '测试企业', 'pkg_index': 0}
    other = c.get(url + '/materials', params={**params, 'pkg_index': 1}).json()['selection']['personnel']
    assert c.put(url + '/materials', params=params, json={'personnel': [b['id']]}).status_code == 400
    assert c.put(url + '/materials', params=params, json={'personnel': [a['id']]}).status_code == 200
    assert c.get(url + '/materials', params=params).json()['selection']['personnel'] == [a['id']]
    assert len(other) == 2 and a['id'] not in other
    assert c.get(url + '/materials', params={**params, 'pkg_index': 1}).json()['selection']['personnel'] == other
    assert c.get(url + '/files/' + formal).status_code == 409


def test_generation_defaults_to_ai_and_restores_confirmation_list(bid, monkeypatch):
    from jb_agents.writer import Draft, DraftSection

    calls = []

    def draft(trm, pkg, profile, **kwargs):
        calls.append(kwargs)
        kwargs['on_progress'](0, 1, '实施方案')
        return Draft(pkg_no=pkg.pkg_no, sections=[DraftSection(
            title='实施方案', text='拟开展需求调研并交付报告。', by_llm=True)])

    monkeypatch.setattr('jb_agents.writer.draft_package', draft)
    generate(bid)
    restored = state(bid)['generation']
    assert len(calls) == 1 and 'spec_paths' in calls[0]
    assert restored['draft_sections'][0]['by_llm']
    assert restored['confirmations'][0]['category'] == '拟实施方案待确认'
    result = bid['client'].post(bid['url'] + '/generate', params={
        'profile': '测试企业', 'pkg_index': 0, 'with_draft': False,
    })
    assert result.status_code == 202
    assert len(calls) == 1


def test_relationship_confirmation_revokes_export_and_reaches_generation(bid, monkeypatch):
    c, url = bid['client'], bid['url']
    name = generate(bid)
    review(bid)
    formal = export(bid, name)['docx']
    params = {'profile': '测试企业', 'pkg_index': 0}
    source = c.get(url + '/relationship', params=params).json()['source']
    assert c.put(url + '/relationship', params=params,
                 json={'source': source, 'status': 'none'}).status_code == 200
    assert c.get(url + '/files/' + formal).status_code == 409
    import jb_docgen
    original = jb_docgen.generate
    captured = []

    def capture(*args, **kwargs):
        captured.append(kwargs['relationship_confirmation'])
        return original(*args, **kwargs)

    monkeypatch.setattr(jb_docgen, 'generate', capture)
    generate(bid)
    assert captured[0]['status'] == 'none' and captured[0]['confirmed_by'] == 'admin'
    generate(bid, 1)
    assert captured[1] is None


def test_reparse_preserves_old_confirmation_in_history(client, tmp_path):
    import zipfile

    from jb_store import ProjectEvent
    from sqlalchemy import select

    document = docx.Document()
    document.add_paragraph('采购编号：TEST123')
    document.add_paragraph('测试公司公开谈判采购项目')
    main = tmp_path / '采购文件.docx'
    document.save(main)
    archive = tmp_path / '原包.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.write(main, '采购文件.docx')
    old = TRM(batch_name='旧确认版', packages=[PackageTRM(pkg_no='包1')]).model_dump()
    with session() as s:
        p = Project(filename='原包.zip', zip_path=str(archive), trm=old, trm_confirmed=old)
        s.add(p)
        s.flush()
        pid = p.id
    response = client.post(f'/api/projects/{pid}/reparse')
    assert response.status_code == 202
    assert client.get('/api/tasks/' + response.json()['task_id']).json()['status'] == 'done'
    with session() as s:
        p = s.get(Project, pid)
        assert p.trm_confirmed is None and p.trm['batch_no'] == 'TEST123'
        event = s.scalar(select(ProjectEvent).where(ProjectEvent.project_id == pid, ProjectEvent.kind == 'reparsed'))
        assert event.data['previous_confirmed'] == old


def test_preflight_blocks_missing_identity_even_for_incomplete_draft(bid):
    with session() as s:
        p = s.get(Project, bid['id'])
        p.trm = p.trm_confirmed = TRM(packages=[PackageTRM()]).model_dump()
    c, url = bid['client'], bid['url']
    assert c.post(url + '/generate', params={'profile': '测试企业'}).status_code == 409
    assert c.post(url + '/generate', params={'profile': '测试企业', 'with_draft': False, 'allow_incomplete': True}).status_code == 409


def test_generation_waits_for_running_reparse(bid):
    with session() as s:
        s.add(Task(project_id=bid['id'], kind='parse', status='running'))
    response = bid['client'].post(bid['url'] + '/generate', params={'profile': '测试企业'})
    assert response.status_code == 409
    assert '解析' in response.json()['detail']


def test_concurrent_generation_submits_only_one_task_per_project(bid, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    monkeypatch.setattr("jb_api.tasks.submit_generate", lambda *args: "inprocess")
    start = Barrier(2)

    def submit(index):
        start.wait(timeout=5)
        return bid["client"].post(bid["url"] + "/generate", params={
            "profile": "测试企业", "pkg_index": index, "allow_incomplete": True,
        }).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, [0, 1])) == [202, 409]
    assert len(bid["client"].get("/api/tasks").json()["tasks"]) == 1


def test_generation_tasks_remember_selected_package_while_queued(bid, monkeypatch):
    client = bid["client"]
    monkeypatch.setattr("jb_api.tasks.submit_generate", lambda *args: "celery")
    params = {"profile": "测试企业", "pkg_index": 1, "allow_incomplete": True}
    result = client.post(bid["url"] + "/generate", params=params)
    assert result.status_code == 202, result.text
    task_id = result.json()["task_id"]
    assert client.post(bid["url"] + "/generate", params=params).status_code == 409
    response = client.get("/api/tasks")
    assert response.status_code == 200, response.text
    task, = response.json()["tasks"]
    assert task["id"] == task_id and task["status"] == "queued" and task["mine"]
    assert task["project_id"] == bid["id"] and task["project_name"] == "合成.zip"
    assert task["profile"] == "测试企业" and task["pkg_index"] == 1 and task["package_label"] == "B 包1"
    assert task["generation_mode"] == "incomplete_draft" and task["version"] == 1
    assert task["created_at"].endswith("+00:00") and task["updated_at"].endswith("+00:00")
    assert "result" not in task and "preparation_snapshot" not in response.text
    with session() as s:
        t = s.get(Task, task_id)
        t.status, t.progress, t.message = "running", 0.65, "正在生成技术文件"
    pending, = client.get("/api/tasks").json()["tasks"]
    assert pending["progress"] == 0.65 and pending["message"] == "正在生成技术文件"
    with session() as s:
        t = s.get(Task, task_id)
        t.status, t.message = "failed", "生成失败: connection to https://internal.example.com refused"
    failed, = client.get("/api/tasks").json()["tasks"]
    assert failed["status"] == "failed" and failed["pkg_index"] == 1
    assert "连接失败" in failed["message"] and "internal" not in failed["message"]


def test_generation_tasks_latest_for_each_package_and_legacy_artifacts(bid):
    client = bid["client"]
    generate(bid, 1)
    generate(bid, 0)
    with session() as s:
        p = s.get(Project, bid["id"])
        for tid in p.results["artifacts"]:
            s.get(Task, tid).result = {"draft_markdown": "不展示正文和文件名"}
    response = client.get("/api/tasks")
    assert "不展示正文" not in response.text and ".docx" not in response.text
    assert {t["pkg_index"] for t in response.json()["tasks"] if t["is_latest"]} == {0, 1}
    client.put("/api/profiles/另一企业", json={"name": "另一企业"})
    with session() as s:
        appoint_people(s, s.get(Project, bid['id']), '另一企业', 1)
    params = {"profile": "另一企业", "pkg_index": 1}
    result = client.post(bid["url"] + "/generate", params=params)
    assert result.status_code == 202
    tid = result.json()["task_id"]
    with session() as s:
        s.get(Task, tid).actor = "other"
    tasks = client.get("/api/tasks").json()["tasks"]
    assert len(tasks) == 2 and all(t["profile"] == "测试企业" for t in tasks)
    assert {t["pkg_index"]: t["is_latest"] for t in tasks} == {0: True, 1: False}


def test_generation_dispatch_failure_releases_lock_and_ignores_late_delivery(bid, monkeypatch):
    from types import SimpleNamespace

    from jb_api import tasks

    def failed_to_dispatch(*args):
        raise ConnectionError("broker unavailable")

    client = bid["client"]
    with monkeypatch.context() as patch:
        patch.setattr(tasks, "celery_app", object())
        patch.setattr(tasks, "run_generate_celery", SimpleNamespace(delay=failed_to_dispatch), raising=False)
        result = client.post(bid["url"] + "/generate", params={"profile": "测试企业"})
    tid = result.json()["task_id"]
    failed, = client.get("/api/tasks").json()["tasks"]
    assert failed["id"] == tid and failed["status"] == "failed" and "重试" in failed["message"]
    assert state(bid)["active_task_id"] is None
    tasks.run_generate(tid, bid["id"], "测试企业", 0, False)
    assert client.get(f"/api/tasks/{tid}").json()["status"] == "failed"
    assert "_V002_" in generate(bid)


def test_generation_task_visibility_and_history_limit(bid):
    client = bid["client"]
    assert client.get("/api/tasks").json() == {"tasks": []}
    with session() as s:
        s.add(Task(project_id=bid["id"], kind="parse", status="running", actor="admin"))
        s.add(Task(project_id=bid["id"], kind="generate", status="running", actor="other"))
        for i in range(23):
            s.add(Task(project_id=bid["id"], kind="generate", status="failed", actor="admin",
                       result={"version": i + 1}, message="生成前检查未通过"))
            s.flush()
    active, *history = client.get("/api/tasks").json()["tasks"]
    assert active["kind"] == "generate" and not active["mine"]
    assert active["profile"] is None and active["pkg_index"] is None
    assert [t["version"] for t in history] == list(range(23, 3, -1))
    client.headers.pop("Authorization")
    assert client.get("/api/tasks").status_code == 401


@pytest.mark.parametrize('failures', [1, 3])
def test_generation_claim_recovers_or_releases_project(bid, monkeypatch, failures):
    from jb_api import tasks
    from sqlalchemy.exc import OperationalError

    client, url = bid['client'], bid['url']
    monkeypatch.setattr(tasks, 'submit_generate', lambda *args: 'inprocess')
    params = {'profile': '测试企业', 'with_draft': False}
    tid = client.post(url + '/generate', params=params).json()['task_id']
    attempts = 0

    def flaky_session():
        nonlocal attempts
        attempts += 1
        if attempts <= failures:
            raise OperationalError('claim', None, RuntimeError('temporarily offline'))
        return session()

    monkeypatch.setattr(tasks, 'session', flaky_session)
    args = (tid, bid['id'], params['profile'], 0, False)
    tasks.run_generate(*args)
    assert client.get('/api/tasks/' + tid).json()['status'] == ('done' if failures == 1 else 'failed')
    assert state(bid)['active_task_id'] is None
    monkeypatch.setattr(tasks, '_run_generate', lambda *a: pytest.fail('已完结任务不能再次执行'))
    tasks.run_generate(*args)
    assert client.post(url + '/generate', params=params).status_code == 202


def test_abandoned_queue_expires_without_reclaiming_running_jobs(bid, monkeypatch):
    from datetime import datetime, timedelta

    from jb_api import tasks

    with session() as s:
        old = datetime.utcnow() - timedelta(days=1)
        stale = Task(project_id=bid['id'], kind='generate', actor='admin', created_at=old)
        running = Task(project_id=bid['id'], kind='generate', status='running', created_at=old)
        s.add_all([stale, running])
        s.flush()
    statuses = {t['id']: t['status'] for t in bid['client'].get('/api/tasks').json()['tasks']}
    assert statuses == {stale.id: 'failed', running.id: 'running'}
    monkeypatch.setattr(tasks, '_run_generate', lambda *a: pytest.fail('重复或迟到的消息不得生成'))
    for tid in statuses:
        tasks.run_generate(tid, bid['id'], '测试企业', 0, False)
    assert state(bid)['active_task_id'] == running.id


def test_claim_error_must_not_fail_another_workers_task(bid, monkeypatch):
    from jb_api import tasks

    with session() as s:
        task = Task(project_id=bid['id'], kind='generate', actor='admin')
        s.add(task)
        s.flush()

    def competing_claim():
        monkeypatch.setattr(tasks, 'session', session)
        with session() as s:
            s.get(Task, task.id).status = 'running'
        raise RuntimeError('初始化失败')

    monkeypatch.setattr(tasks, 'session', competing_claim)
    monkeypatch.setattr(tasks, '_run_generate', lambda *a: pytest.fail('重复执行'))
    tasks.run_generate(task.id, bid['id'], '测试企业', 0, False)
    assert bid['client'].get('/api/tasks/' + task.id).json()['status'] == 'running'


@pytest.mark.parametrize('change', ['package', 'draft'])
def test_worker_checks_selection_before_starting_generation(bid, monkeypatch, change):
    from jb_api import tasks

    monkeypatch.setattr(tasks, 'submit_generate', lambda *args: 'inprocess')
    monkeypatch.setattr('jb_agents.preparation.collect_evidence', lambda *a: pytest.fail('不得执行 AI 检索'))
    params = {'profile': '测试企业', 'with_draft': False}
    tid = bid['client'].post(bid['url'] + '/generate', params=params).json()['task_id']
    if change == 'package':
        with session() as s:
            p = s.get(Project, bid['id'])
            p.trm_confirmed = {**p.trm, 'packages': p.trm['packages'][::-1]}
    tasks.run_generate(tid, bid['id'], params['profile'], 0, change == 'draft')
    task = bid['client'].get('/api/tasks/' + tid).json()
    assert task['status'] == 'failed' and '采购包或起草设置' in task['message']
    assert state(bid)['active_task_id'] is None


def test_retry_is_bound_to_original_package_and_draft_settings(bid, monkeypatch):
    from jb_api import tasks

    client, url = bid['client'], bid['url']
    dispatched = []
    monkeypatch.setattr(tasks, 'submit_generate', lambda bg, *args: dispatched.append(args) or 'inprocess')
    params = {'profile': '测试企业', 'pkg_index': 0}
    first = client.post(url + '/generate', params={**params, 'with_draft': False, 'product_model': 'X-1'})
    tid = first.json()['task_id']
    with session() as s:
        s.get(Task, tid).status = 'failed'
    failed, = client.get('/api/tasks').json()['tasks']
    assert failed['with_draft'] is False
    assert failed['package_identity'] == state(bid)['package_identity']
    retry = {**params, 'retry_of': tid}
    for change in [{'pkg_index': 1}, {'with_draft': True}, {'retry_of': 'missing'}]:
        assert client.post(url + '/generate', params={**retry, **change}).status_code == 409
    with session() as s:
        original = s.get(Task, tid).result
    for missing in ['package_identity', 'with_draft']:
        with session() as s:
            s.get(Task, tid).result = {k: v for k, v in original.items() if k != missing}
        assert client.post(url + '/generate', params=retry).status_code == 409
    with session() as s:
        s.get(Task, tid).result = original
    # 重新解析并核对后，原下标 0 上的 A 包1 已变为 B 包1。
    with session() as s:
        p = s.get(Project, bid['id'])
        p.trm_confirmed = {**p.trm, 'packages': p.trm['packages'][::-1]}
    assert failed['package_identity'] != state(bid)['package_identity']
    assert client.post(url + '/generate', params=retry).status_code == 409
    assert len(dispatched) == 1
    with session() as s:
        p = s.get(Project, bid['id'])
        p.trm_confirmed = p.trm
    result = client.post(url + '/generate', params=retry)
    assert result.status_code == 202 and dispatched[-1][1:] == (bid['id'], '测试企业', 0, False, 'X-1')
    assert client.get('/api/tasks').json()['tasks'][0]['version'] == 2
    with session() as s:
        s.get(Task, result.json()['task_id']).status = 'failed'
    assert client.post(url + '/generate', params=retry).status_code == 409


def test_preparation_gate_and_explicit_draft_do_not_bypass_export(bid):
    from jb_parser.trm import FormatBlock
    with session() as s:
        p = s.get(Project, bid['id'])
        trm = TRM.model_validate(p.trm_confirmed)
        trm.format_blocks = [FormatBlock(title='授权委托书', paragraphs=['本次委托代理人签署文件']),
                             FormatBlock(title='商务偏差表')]
        p.trm_confirmed = trm.model_dump()
    c, url = bid['client'], bid['url']
    state = c.get(url + '/preparation', params={'profile': '测试企业'}).json()
    assert not state['readiness']['ready']
    assert state['readiness']['confirmations'][0]['task'] == 'authorization'
    blocked = c.post(url + '/generate', params={'profile': '测试企业'})
    assert blocked.status_code == 409 and '投标准备' in blocked.json()['detail']
    # 更换采购要求后，旧任命不能用于草稿。恢复任命后才可预览声明尚未完成的草稿。
    preview = c.post(url + '/generate', params={'profile': '测试企业', 'allow_incomplete': True})
    assert preview.status_code == 409 and '被授权人' in preview.json()['detail']
    with session() as s:
        appoint_people(s, s.get(Project, bid['id']), '测试企业')
    allowed = c.post(url + '/generate', params={'profile': '测试企业', 'allow_incomplete': True})
    assert allowed.status_code == 202
    result = c.get('/api/tasks/' + allowed.json()['task_id']).json()['result']
    assert result['generation_mode'] == 'incomplete_draft'
    assert result['preparation_snapshot']['confirmations'][0]['task'] == 'commercial'
    flow = c.get(url + '/workflow', params={'profile': '测试企业'}).json()
    assert any('商务偏差' in value for value in flow['blockers'])
    exported = export(bid, result['files'][0])
    assert exported['ok'] is False
    assert any('商务偏差' in value for value in exported['blocked_by'])


def test_readable_generation_versions_and_formal_provenance(bid):
    import re

    first = generate(bid)
    flow = state(bid)
    generation = flow['generation']
    assert generation['version'] == 1
    assert generation['generated_at'].endswith('+08:00')
    assert re.search(r'_A_包1_V001_\d{8}-\d{6}_商务文件\.docx$', first)
    business, technical = generation['files']
    assert business.replace('_商务文件.docx', '') == technical.replace('_技术文件.docx', '')
    assert set(generation['todos']) == set(generation['files'])
    original = (bid['folder'] / 'out' / first).read_bytes()
    assert review(bid).status_code == 200
    formal = export(bid, first)['docx']
    assert '_V001_' in formal and first.removesuffix('.docx') in formal
    assert state(bid)['generation']['version'] == 1
    assert bid['client'].get(bid['url'] + '/files/' + first).status_code == 200
    second = generate(bid, index=1)
    assert '_V002_' in second and second != first
    assert (bid['folder'] / 'out' / first).read_bytes() == original
    assert state(bid, 0)['generation']['version'] == 1
    assert state(bid, 1)['generation']['version'] == 2


def test_failed_generation_does_not_reuse_version(bid, monkeypatch):
    import jb_docgen
    normal = jb_docgen.generate
    generate(bid)

    def fail(*args, **kwargs):
        raise ValueError('synthetic failure')

    monkeypatch.setattr(jb_docgen, 'generate', fail)
    response = bid['client'].post(bid['url'] + '/generate', params={'profile': '测试企业'})
    task = bid['client'].get('/api/tasks/' + response.json()['task_id']).json()
    assert task['status'] == 'failed' and task['result']['version'] == 2
    monkeypatch.setattr(jb_docgen, 'generate', normal)
    assert '_V003_' in generate(bid)


def test_active_generation_rejection_does_not_allocate_version(bid):
    with session() as s:
        s.add(Task(project_id=bid['id'], kind='generate', status='queued'))
    response = bid['client'].post(bid['url'] + '/generate', params={'profile': '测试企业'})
    assert response.status_code == 409
    with session() as s:
        assert not (s.get(Project, bid['id']).results or {}).get('generation_counter')


def test_filename_sanitization_and_explicit_china_time(bid):
    from datetime import datetime, timezone

    from jb_docgen.versions import document_name, reserve
    with session() as s:
        p = s.get(Project, bid['id'])
        trm = dict(p.trm_confirmed)
        trm['packages'][0]['project_name'] = '../服务/项目:*?' + '长' * 80
        p.trm_confirmed = trm
        metadata = reserve(s, p, 0, now=datetime(2026, 11, 8, 10, 30, tzinfo=timezone.utc))
        name = document_name(metadata, '技术文件')
        assert '20261108-183000' in name
        assert all(c not in name for c in '/\\:*?')
        assert len(name.encode('utf-8')) < 255


def test_workflow_transitions_and_export_agree(bid):
    def check(action, can_review, can_export, code=None):
        flow = state(bid)
        assert flow["next_action"] == action
        assert flow["can_review"] is can_review
        assert flow["can_export"] is can_export
        assert flow["blockers"] == [issue["message"] for issue in flow["issues"]]
        if code:
            assert code in {issue["code"] for issue in flow["issues"]}
        if flow["generation"]:
            result = export(bid, flow["generation"]["files"][0])
            assert result["ok"] is can_export
            assert result["blocked_by"] == flow["blockers"]
        return flow

    check("prepare", False, False, "not_generated")
    generate(bid)
    first = check("review", True, False, "review_required")
    assert review(bid).status_code == 200
    check("export", True, True)
    c = bid["client"]
    assert c.put("/api/config/rules/DOC-01", json={"enabled": False}).status_code == 200
    changed = check("review", True, False, "rules_changed")
    assert changed["review_stale"] and not changed["stale"] and not changed["exports"]
    assert review(bid).status_code == 200
    check("export", True, True)
    c.patch(bid["url"], json={"deadline": "2030-01-02 09:00"})
    stale = check("prepare", False, False, "inputs_changed")
    assert stale["stale"] and stale["review_stale"]
    with session() as s:
        appoint_people(s, s.get(Project, bid['id']), '测试企业')
    check("regenerate", False, False, "inputs_changed")
    bid["body"]["text"] = "【待补充：营业执照】"
    generate(bid)
    new = check("review", True, False, "placeholders")
    assert new["generation_id"] != first["generation_id"] and new["review"] is None
    assert review(bid).json()["blocked"] is False
    check("resolve", True, False, "placeholders")


def test_workflow_waits_for_document_tasks_only_and_preserves_confirmation_step(bid):
    with session() as s:
        s.get(Project, bid["id"]).trm_confirmed = None
        s.add(Task(project_id=bid["id"], kind="suggest", status="running"))
    assert state(bid)["next_action"] == "confirm_trm"
    generate(bid)
    with session() as s:
        s.add(Task(project_id=bid["id"], kind="parse", status="queued"))
    waiting = state(bid)
    assert waiting["next_action"] == "wait" and waiting["active_task_id"]
    assert not waiting["can_review"] and not waiting["can_export"] and not waiting["stale"]
    assert state(bid, 1)["next_action"] == "wait"
    with session() as s:
        s.get(Task, waiting["active_task_id"]).status = "failed"
    assert state(bid)["next_action"] == "confirm_trm"


def test_workflow_never_uses_another_package_or_company_to_allow_export(bid):
    generate(bid)
    assert review(bid).status_code == 200
    assert state(bid)["can_export"]
    assert state(bid, 1)["next_action"] == "prepare"
    assert state(bid, 1)["result_key"] != state(bid)["result_key"]
    url = bid["url"] + "/workflow"
    other = bid["client"].get(url, params={"profile": "另一家企业"}).json()
    assert other["pkg_index"] == 0
    assert other["requested_profile"] == "另一家企业" and other["profile"] == "测试企业"
    assert other["next_action"] == "prepare"
    assert other["stale"] and not other["can_review"] and not other["can_export"]
    assert "profile_mismatch" in {item["code"] for item in other["issues"]}
    matrix = bid["url"] + "/submission-matrix"
    own = bid["client"].get(matrix, params={"profile": "测试企业"}).json()
    different = bid["client"].get(matrix, params={"profile": "另一家企业"}).json()
    assert own["rows"][0]["generated_file"]
    assert different["rows"][0]["generated_file"] is None
    for invalid in (-1, 2):
        response = bid["client"].get(url, params={"pkg_index": invalid})
        assert response.status_code == 409 and "采购包" in response.json()["detail"]


def test_workflow_decision_ignores_chinese_message_text(bid):
    from jb_docgen.workflow_status import WorkflowState

    bid["body"]["layout_issue"] = "排版已变化，表格宽度不一致"
    generate(bid)
    assert review(bid).status_code == 200
    flow = state(bid)
    assert flow["next_action"] == "resolve" and not flow["stale"]
    assert flow["can_review"] and not flow["can_export"]
    flow["issues"] = [{"code": "inputs_changed", "message": "new translation"}]
    flow["can_review"] = False
    assert WorkflowState.model_validate(flow).next_action == "regenerate"


PLAN = "拟实施响应（供投标负责人确认）：我方拟在启动阶段组建方案编制小组。"


def test_ai_plans_block_until_confirmed_then_stripped_from_formal_copy(bid):
    bid["body"]["text"] = PLAN
    name = generate(bid)
    path = bid["folder"] / "out" / name
    before = path.read_bytes()
    assert review(bid).json()["blocked"] is False
    flow = state(bid)
    assert flow["plans"] == {"count": 2, "confirmed": None}
    assert flow["next_action"] == "confirm_plans"
    assert flow["can_review"] and not flow["can_export"] and not flow["stale"]
    assert [issue["code"] for issue in flow["issues"]] == ["plans_unconfirmed"]
    blocked = export(bid, name)
    assert blocked["blocked_by"] == flow["blockers"]
    assert not blocked["ok"] and any("AI 拟实施响应" in x for x in blocked["blocked_by"])

    c, url = bid["client"], bid["url"]
    stale = c.post(url + "/plans/confirm", params={"profile": "测试企业", "generation_id": "old"})
    assert stale.status_code == 409
    r = c.post(url + "/plans/confirm",
               params={"profile": "测试企业", "generation_id": flow["generation_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 2 and r.json()["confirmed"]["actor"] == "admin"
    confirmed = state(bid)
    assert confirmed["plans"] == r.json()
    assert confirmed["next_action"] == "export" and confirmed["can_export"]
    assert not any("AI 拟实施响应" in x for x in state(bid)["blockers"])

    result = export(bid, name)
    assert result["ok"], result
    assert any("已去除 1 处" in note for note in result["notes"])
    formal = "\n".join(p.text for p in docx.Document(bid["folder"] / "out" / result["docx"]).paragraphs)
    assert "我方拟在启动阶段组建方案编制小组" in formal and "供投标负责人确认" not in formal
    assert path.read_bytes() == before  # 草稿原件不变
    events = c.get(url + "/detail").json()["events"]
    assert any(e["kind"] == "plans_confirmed" for e in events)

    generate(bid)  # 新版本：确认随版本失效
    assert state(bid)["plans"]["confirmed"] is None
    assert not state(bid)["can_export"] and state(bid)["next_action"] == "review"


def test_plan_confirmation_rejects_wrong_scope_and_changed_inputs(bid):
    bid["body"]["text"] = PLAN
    generate(bid)
    c, url = bid["client"], bid["url"]
    target = url + "/plans/confirm"
    params = {"profile": "测试企业", "generation_id": state(bid)["generation_id"]}
    for other in ({"profile": ""}, {"profile": "另一企业"}, {"pkg_index": 1}):
        assert c.post(target, params={**params, **other}).status_code == 409
    assert c.patch(url, json={"deadline": "2030-03-01 09:00"}).status_code == 200
    assert c.post(target, params=params).status_code == 409
    flow = state(bid)
    assert flow["plans"]["confirmed"] is None
    assert flow["next_action"] == "prepare" and not flow["can_export"]
    assert 'confirmation_stale' in {i['code'] for i in flow['issues']}


def test_strip_plans_handles_split_runs_tables_and_keeps_todos(tmp_path):
    from jb_docgen.placeholders import count_plans, scan_markers, strip_plans

    d = docx.Document()
    p = d.add_paragraph()
    for part in ("拟实施", "响应（供投标负责人", "确认）：", "按周巡检。"):
        p.add_run(part)
    d.add_table(rows=1, cols=1).cell(0, 0).text = PLAN + "【待补充：李四 资格证书编号】"
    d.add_paragraph("正文提到拟实施响应一词，不是前缀。")
    path = tmp_path / "plans.docx"
    d.save(path)
    assert scan_markers(str(path)) == (["李四 资格证书编号"], 2)
    assert strip_plans(str(path)) == 2 and count_plans(str(path)) == 0
    out = docx.Document(path)
    assert out.paragraphs[0].text == "按周巡检。" and len(out.paragraphs[0].runs) == 4
    assert out.tables[0].cell(0, 0).text == "我方拟在启动阶段组建方案编制小组。【待补充：李四 资格证书编号】"
    assert out.paragraphs[1].text == "正文提到拟实施响应一词，不是前缀。"
    assert strip_plans(str(path)) == 0
