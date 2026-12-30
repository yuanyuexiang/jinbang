"""跨页面读取生成任务摘要。进度查询只取定位字段，不载入任务中的标书正文。"""

from datetime import timezone
from typing import Literal, Optional

from jb_store import Project, Task
from jb_store.projects import ACTIVE_TASK_STATUSES
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .workflow import latest_artifact


class DocumentTask(BaseModel):
    id: str
    project_id: str
    project_name: str
    profile: Optional[str]
    pkg_index: Optional[int]
    package_label: Optional[str]
    kind: Literal["generate"] = "generate"
    generation_mode: Optional[str]
    version: Optional[int]
    status: Literal["queued", "running", "done", "failed"]
    progress: float
    message: str
    created_at: str
    updated_at: str
    mine: bool
    is_latest: bool


def _message(status: str, message: str) -> str:
    # worker 异常原文可能带文件路径、服务端点等，不能直接展示在全局通知中。
    if status == "failed" and message.startswith("生成失败:"):
        detail = message.lower()
        if any(s in detail for s in ("timeout", "timed out", "超时")):
            return "生成超时，请稍后重试"
        if any(s in detail for s in ("connection", "连接")):
            return "服务连接失败，请检查连接后重试"
        if "no such file" in detail:
            return "生成所需文件不存在，请核对采购文件和企业资料"
        return "生成文件时出现错误，请重试。若仍失败，请联系管理员"
    return message[:200]


def list_tasks(s: Session, actor: str) -> list[DocumentTask]:
    """项目共享，活动任务会锁住整个项目。完成和失败只展示本人最近 20 条。"""
    recent = (
        select(Task.id)
        .where(Task.kind == "generate", Task.actor == actor, Task.status.in_(("done", "failed")))
        .order_by(Task.updated_at.desc(), Task.id.desc())
        .limit(20)
    )
    active = Task.status.in_(ACTIVE_TASK_STATUSES)
    query = (
        select(
            Task.id,
            Task.project_id,
            Project.batch_name,
            Project.filename,
            Task.actor,
            Task.status,
            Task.progress,
            Task.message,
            Task.created_at,
            Task.updated_at,
            Task.result["profile"].as_string().label("profile"),
            Task.result["pkg_index"].as_integer().label("pkg_index"),
            Task.result["package_label"].as_string().label("package_label"),
            Task.result["generation_mode"].as_string().label("generation_mode"),
            Task.result["version"].as_integer().label("version"),
        )
        .join(Project, Project.id == Task.project_id)
        .where(Task.kind == "generate", or_(active, Task.id.in_(recent)))
        .order_by(active.desc(), Task.updated_at.desc(), Task.id.desc())
    )
    rows = s.execute(query).all()
    # 同包的新版可能由其他人生成，不能仅按本人的历史任务确定可跳转的版本。
    completed = {row.project_id for row in rows if row.status == "done"}
    manifests = {}
    if completed:
        manifests = dict(
            s.execute(
                select(Project.id, Project.results["artifacts"]).where(Project.id.in_(completed))
            ).all()
        )

    tasks = []
    for row in rows:
        # 旧任务可能只在版本清单中记录了企业和包。缺失时保留空值，避免误跳第一包。
        versions = manifests.get(row.project_id) or {}
        artifact = versions.get(row.id) or {}
        profile = row.profile or artifact.get("profile")
        index = row.pkg_index if row.pkg_index is not None else artifact.get("pkg_index")
        current = None
        if row.status == "done" and index is not None and profile:
            try:
                current = latest_artifact(versions, index)
            except (KeyError, TypeError):
                # 历史清单不完整时，仍保留任务记录，禁用直达审阅的链接。
                pass
        tasks.append(
            DocumentTask(
                id=row.id,
                project_id=row.project_id,
                project_name=row.batch_name or row.filename,
                profile=profile,
                pkg_index=index,
                package_label=row.package_label or artifact.get("pkg_no"),
                generation_mode=row.generation_mode,
                version=row.version or artifact.get("version"),
                status=row.status,
                progress=row.progress,
                message=_message(row.status, row.message),
                created_at=row.created_at.replace(tzinfo=timezone.utc).isoformat(),
                updated_at=row.updated_at.replace(tzinfo=timezone.utc).isoformat(),
                mine=row.actor == actor,
                is_latest=bool(
                    current and current.get("id") == row.id and current.get("profile") == profile
                ),
            )
        )
    return tasks
