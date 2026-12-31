"""内部经办人由时间线中的最后一次分工决定，不改变标书人员任命与项目阶段。"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import accounts, projects
from .models import Project, ProjectEvent, User

KIND = "assignment"
UserId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,12}$")]


class AssignmentChange(BaseModel):
    # 两项都必须显式提交。null 表示取消指派，或预期当前无人负责。
    model_config = ConfigDict(extra="forbid", strict=True)
    user_id: Optional[UserId]
    expected_id: Optional[UserId]


class AssignmentError(ValueError):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def by_project(s: Session, project_ids: Iterable[str]) -> dict[str, dict[str, str]]:
    """批量读取内部经办人。先取最后一条事件再关联用户，避免取消后回退到上个经办人。"""
    ids = set(project_ids)
    if not ids:
        return {}
    ranked = select(
        ProjectEvent.project_id,
        ProjectEvent.data["user_id"].as_string().label("user_id"),
        func.row_number().over(
            partition_by=ProjectEvent.project_id,
            order_by=(ProjectEvent.created_at.desc(), ProjectEvent.id.desc()),
        ).label("position"),
    ).where(ProjectEvent.kind == KIND, ProjectEvent.project_id.in_(ids)).subquery()
    # 停用不会无声释放已分配项目，仍可由管理员改派。改名则实时反映。
    query = (
        select(ranked.c.project_id, User.id, User.display_name, User.username)
        .join(User, User.id == ranked.c.user_id)
        .where(ranked.c.position == 1)
    )
    return {
        pid: {"id": uid, "name": display.strip() or username}
        for pid, uid, display, username in s.execute(query)
    }


def change(
    s: Session, project_id: str, info: dict, body: AssignmentChange
) -> Optional[dict[str, str]]:
    # 与停用、改权共用账号写锁。SQLite 不支持 FOR UPDATE，也能串行比较、写入。
    actor = accounts.actor_for_write(s, info, admin=False)
    if actor.must_change_password:
        raise AssignmentError("请先修改初始密码", 403)
    if not s.scalar(select(Project.id).where(Project.id == project_id).with_for_update()):
        raise AssignmentError("项目不存在", 404)
    previous = by_project(s, [project_id]).get(project_id)
    current_id = previous["id"] if previous else None
    if current_id != body.expected_id:
        raise AssignmentError("内部经办人已变化，请刷新后重新操作", 409)
    if actor.role != "admin":
        claiming = not previous and body.user_id == actor.id
        releasing = current_id == actor.id and body.user_id is None
        if not (claiming or releasing):
            raise AssignmentError("只能认领无人负责的项目或取消自己的认领", 403)

    assignee = None
    if body.user_id is not None:
        target = s.get(User, body.user_id)
        if target is None or not target.active:
            raise AssignmentError("内部经办人账号不存在或已停用", 400)
        assignee = {"id": target.id, "name": target.display_name.strip() or target.username}
    if current_id == body.user_id:
        return previous
    if not assignee:
        message = f"取消内部经办人「{previous['name']}」"
    elif previous:
        message = f"内部经办人由「{previous['name']}」改为「{assignee['name']}」"
    else:
        message = f"内部经办人设为「{assignee['name']}」"
    projects.log_event(
        s, project_id, KIND, message,
        data={"previous_id": current_id, "user_id": body.user_id},
        actor=actor.username,
    )
    return assignee
