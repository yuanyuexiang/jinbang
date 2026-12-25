"""项目分工的权限、并发、持久化及审计。只使用测试库和合成项目。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from conftest import ADMIN_PASSWORD
from jb_store import Project, User, assignments, auth, projects, session


@pytest.fixture()
def team(client):
    with session() as s:
        first = Project(filename="a.zip", zip_path="", stage="parsed", results={"keep": True})
        second = Project(filename="b.zip", zip_path="")
        s.add_all([first, second])
        a = auth.create_user(s, "alice", "member-a", "小林", must_change_password=False)
        b = auth.create_user(s, "bob", "member-b", must_change_password=False)
        b.display_name = ""
        return first.id, second.id, a.id, b.id


def login(client, username, password):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["token"]}


def put(client, project, target, expected, headers=None):
    return client.put(
        f"/api/projects/{project}/assignee",
        json={"user_id": target, "expected_id": expected},
        headers=headers,
    )


def test_admin_changes_and_audit_do_not_modify_generation_inputs(client, team):
    first, second, a, b = team
    assert put(client, first, a, None).json() == {"assignee": {"id": a, "name": "小林"}}
    assert put(client, first, b, None).status_code == 409
    assert put(client, first, b, a).json() == {"assignee": {"id": b, "name": "bob"}}
    assert put(client, first, b, b).status_code == 200
    assert put(client, second, a, None).status_code == 200
    with session() as s:
        projects.log_event(s, first, "review", "正常事件", {"user_id": a})
        assert assignments.by_project(s, iter([first, second])) == {
            first: {"id": b, "name": "bob"}, second: {"id": a, "name": "小林"},
        }
        assert assignments.by_project(s, []) == {}
        p = s.get(Project, first)
        assert p.stage == "parsed" and p.results == {"keep": True} and p.trm_confirmed is None
        s.get(User, a).display_name = "林工"
    assert put(client, first, None, b).json() == {"assignee": None}
    with session() as s:
        assert assignments.by_project(s, [first, second]) == {second: {"id": a, "name": "林工"}}
        events = projects.events(s, first)
        assert [ev.kind for ev in events] == ["assignment", "review", "assignment", "assignment"]
        assert events[1].data == {"user_id": a}
        changes = [ev for ev in reversed(events) if ev.kind == "assignment"]
        assert all(ev.actor == "admin" for ev in changes)
        assert [ev.data for ev in changes] == [
            {"previous_id": None, "user_id": a},
            {"previous_id": a, "user_id": b},
            {"previous_id": b, "user_id": None},
        ]


def test_owner_visible_in_lists_and_details(client, team):
    pid, second, a, _ = team
    url = f"/api/projects/{pid}"
    owner = put(client, pid, a, None).json()["assignee"]
    assert client.patch(url, json={"notes": "项目备注"}).json()["assignee"] == owner
    for suffix in ("", "/detail"):
        result = client.get(url + suffix).json()
        assert result["assignee"] == owner and result["notes"] == "项目备注"
    for compact in (False, True):
        data = client.get("/api/projects", params={"compact": compact}).json()
        rows = {row["id"]: row for row in data}
        assert rows[pid]["assignee"] == owner and rows[second]["assignee"] is None
        assert rows[pid]["notes"] == ("" if compact else "项目备注")
        assert rows[pid]["results"] == ({} if compact else {"keep": True})
    assert put(client, pid, None, a).status_code == 200
    assert client.get(url + "/detail").json()["assignee"] is None


def test_member_may_only_take_or_release_own_project(client, team):
    pid, _, a, b = team
    alice = login(client, "alice", "member-a")
    bob = login(client, "bob", "member-b")
    assert put(client, pid, a, None, {"Authorization": ""}).status_code == 401
    assert put(client, pid, b, None, alice).status_code == 403
    assert put(client, pid, a, None, alice).status_code == 200
    assert put(client, pid, b, a, bob).status_code == 403
    assert put(client, pid, None, a, bob).status_code == 403
    assert put(client, pid, b, a, alice).status_code == 403
    assert put(client, pid, None, a, alice).json() == {"assignee": None}
    assert put(client, pid, b, None, bob).status_code == 200
    with session() as s:
        assert [ev.actor for ev in projects.events(s, pid)] == ["bob", "alice", "alice"]


def test_validation_and_disabled_account(client, team):
    pid, _, a, b = team
    url = f"/api/projects/{pid}/assignee"
    for data in (
        {}, {"user_id": a}, {"expected_id": None},
        {"user_id": "", "expected_id": None}, {"user_id": a, "expected_id": False},
        {"user_id": b, "expected_id": None, "role": "admin"},
    ):
        assert client.put(url, json=data).status_code == 422
    assert put(client, "missing", a, None).status_code == 404
    assert put(client, pid, "missing", None).status_code == 400
    alice = login(client, "alice", "member-a")
    assert put(client, pid, a, None, alice).status_code == 200
    result = client.put(f"/api/users/{a}", json={
        "active": False, "confirmation_password": ADMIN_PASSWORD,
    })
    assert result.status_code == 200
    assert put(client, pid, None, a, alice).status_code == 401
    assert put(client, pid, a, a).status_code == 400
    assert put(client, pid, b, a).status_code == 200
    with session() as s:
        assert len(projects.events(s, pid)) == 2


def test_simultaneous_claims_have_one_winner(client, team):
    pid, _, a, b = team
    claimants = {a: login(client, "alice", "member-a"), b: login(client, "bob", "member-b")}
    start = Barrier(2)

    def claim(uid):
        start.wait(timeout=5)
        return put(client, pid, uid, None, claimants[uid])

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(claim, claimants))
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(r.json()["assignee"] for r in responses if r.status_code == 200)
    with session() as s:
        assert assignments.by_project(s, [pid]) == {pid: winner}
        assert len(projects.events(s, pid)) == 1
