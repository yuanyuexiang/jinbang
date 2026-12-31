"""投标项目列表的只读摘要。按包索引选最新版本，沿用工作台的检查与下一步。"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Optional
from zipfile import BadZipFile

from jb_kb import repo
from jb_kb.models import CompanyProfile
from jb_parser.trm import TRM
from jb_store import KbAttachment, Profile, Project, Task
from jb_store import projects as pm
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import workflow
from .workflow_status import NextAction, WorkflowState


class Issue(BaseModel):
    code: str
    message: str


class PackageSummary(BaseModel):
    pkg_index: int
    result_key: str
    label: str
    profile: Optional[str]
    next_action: NextAction
    issues: list[Issue]
    can_export: bool
    generation_id: Optional[str]


class ProjectSummary(BaseModel):
    project_id: str
    packages: list[PackageSummary]
    error: Optional[str]


# 详情中的原文、文件名、条款及业务数据不进入摘要。
_MESSAGES = {
    "source_conflict": "采购原件存在冲突，请核对来源",
    "inputs_missing": "企业档案或采购文件不可用，请核对生成依据",
    "team_incomplete": "请核对团队配置和到岗承诺",
    "file_changed": "文件缺失或已变更，请重新生成",
    "file_unreadable": "文件无法读取，请重新生成",
    "layout_issue": "文件排版需核对",
    "preparation_incomplete": "投标资料或声明尚未核对完成",
    "placeholders": "文件中仍有待补充内容",
    "plans_unconfirmed": "拟实施响应待负责人确认",
}


def _summary(state: WorkflowState, label: str) -> PackageSummary:
    blocking = [item for item in state.preflight if item["blocking"]]
    reasons = [(i["code"], i["message"]) for i in blocking]
    reasons.extend((i.code, i.message) for i in state.issues)
    issues = [
        Issue(code=code, message=message)
        for code, message in dict.fromkeys(
            (code, _MESSAGES.get(code, msg)) for code, msg in reasons
        )
    ]
    # 采购信息有硬性阻断时不能引导用户直接导出旧稿。
    action = state.next_action
    if blocking and not state.active_task_id:
        action = "confirm_trm"
    return PackageSummary(
        pkg_index=state.pkg_index,
        result_key=state.result_key,
        label=label,
        profile=state.profile,
        next_action=action,
        issues=issues,
        can_export=state.can_export and not blocking,
        generation_id=state.generation_id,
    )


@lru_cache(maxsize=512)
def _cached_hash(path: Path, identity: tuple[int, ...]) -> str:
    return workflow.file_hash(path)


def _file_hash(path: Path) -> str:
    # 只缓存列表查询的只读校验；替换、写入和恢复相同 mtime 的改动都会使缓存失效。
    st = path.stat()
    return _cached_hash(path, (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))


def _profiles(s: Session, names: set[str]) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """按资料类型批量读取，不调用会迁移旧数据的 repo.load_profile。"""
    if not names:
        return {}, {}
    data = {}
    for name, main in s.execute(select(Profile.name, Profile.data).where(Profile.name.in_(names))):
        # 旧版聚合档案中的列表仍可读取，避免改动 ORM 的 JSON 对象。
        if isinstance(main, dict) and all(isinstance(main.get(k, []), list) for k in repo.KINDS):
            data[name] = {**main, **{k: list(main.get(k, [])) for k in repo.KINDS}}
    for key, kind in repo.KINDS.items():
        table = kind.orm
        query = select(table).where(table.company.in_(names)).order_by(table.created_at, table.id)
        for row in s.scalars(query):
            if row.company not in data:
                continue
            if not isinstance(row.data, dict):
                del data[row.company]
                continue
            data[row.company][key].append({**row.data, "id": row.id, "status": row.status})
    attachments = defaultdict(list)
    query = (
        select(KbAttachment.company, KbAttachment.id, KbAttachment.sha256)
        .where(KbAttachment.company.in_(names))
        .order_by(KbAttachment.id)
    )
    for name, key, digest in s.execute(query):
        attachments[name].append({"id": key, "sha256": digest})
    return data, attachments


def _verify_artifact(a: dict, out: Path, generated: set[str]) -> None:
    if a["id"] not in generated or not isinstance(a["profile"], str) or not a["profile"].strip():
        raise ValueError("生成版本不可用")
    if not isinstance(a["files"], dict) or not a["files"]:
        raise ValueError("生成文件清单不可用")
    if a.get("review") and a["review"].get("generation_id") != a["id"]:
        raise ValueError("检查结果与生成版本不一致")
    for name in a["files"]:
        if not name or Path(name).name != name or name == ".." or (out / name).is_symlink():
            raise ValueError("无效的生成文件路径")


def summarize(s: Session, project_ids: list[str], upload_dir: str) -> list[ProjectSummary]:
    """每批一次读取项目和任务元数据。生成件同企业共用项目内的资料指纹。"""
    ids = list(dict.fromkeys(project_ids))
    if not ids:
        return []
    projects = {p.id: p for p in s.scalars(select(Project).where(Project.id.in_(ids)))}
    active = {}
    generated = defaultdict(set)
    tasks = select(Task.project_id, Task.id, Task.kind, Task.status).where(
        Task.project_id.in_(ids), Task.kind.in_(pm.DOCUMENT_TASKS)
    )
    for pid, task_id, kind, status in s.execute(tasks):
        if status in pm.ACTIVE_TASK_STATUSES:
            active[pid] = task_id
        if kind == "generate" and (status == "done" or status in pm.ACTIVE_TASK_STATUSES):
            generated[pid].add(task_id)

    results = {}
    pending = {}
    names = set()
    root = Path(upload_dir).resolve()
    for pid in ids:
        p = projects.get(pid)
        row = ProjectSummary(project_id=pid, packages=[], error=None)
        results[pid] = row
        if not p:
            row.error = "项目不存在"
            continue
        if p.status == "failed" or not (p.trm_confirmed or p.trm):
            row.error = "正在读取采购文件" if pid in active else "采购文件解析结果不可用"
            continue
        try:
            trm = TRM.model_validate(p.trm_confirmed or p.trm)
            if not trm.packages:
                row.error = "未识别到采购包"
                continue
            out = root / pid / "out"
            if out.resolve() != out:
                raise ValueError("无效的项目目录")
            artifacts = [workflow.latest(p, i) for i in range(len(trm.packages))]
            for artifact in artifacts:
                if artifact is not None:
                    _verify_artifact(artifact, out, generated[pid])
                    names.add(artifact["profile"])
            pending[pid] = (trm, out, artifacts)
        except (TypeError, ValueError, KeyError, OSError, AttributeError, RuntimeError):
            row.error = "采购包或生成版本不可用，请进入项目核对"

    data, attachments = _profiles(s, names)
    rules = workflow.rules_hash(s) if names else ""
    for pid, (trm, out, artifacts) in pending.items():
        p, row = projects[pid], results[pid]
        profiles = {}
        try:
            for i, a in enumerate(artifacts):
                pkg = trm.packages[i]
                name = a["profile"] if a else ""
                loaded = None
                if a:
                    if name not in profiles:
                        profiles[name] = CompanyProfile.model_validate(data[name]) if name in data else None
                    cp = profiles[name]
                    digest = workflow.input_digest(p, trm, cp, attachments[name], i) if cp else ""
                    loaded = workflow.VersionInputs(cp, digest, rules, _file_hash)
                state = workflow.package_state(
                    s,
                    p,
                    i,
                    name,
                    str(out),
                    trm,
                    active.get(pid),
                    a,
                    loaded=loaded,
                )
                label = " ".join(filter(None, (pkg.sub_no, pkg.pkg_no))) or f"第 {i + 1} 包"
                row.packages.append(_summary(state, label))
        except (
            TypeError,
            ValueError,
            LookupError,
            OSError,
            AttributeError,
            RuntimeError,
            BadZipFile,
        ):
            row.packages = []
            row.error = "无法核实最新文件，请进入项目检查"
    return list(results.values())
