"""投标项目管理：阶段推进、事件时间线、截止日计算。只做落盘与派生，不含业务判断。"""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .auth import current_actor
from .models import Project, ProjectEvent, Task

# 到达的最远阶段。重新解析会清除确认版，历史阶段仍保留。
STAGES = ["parsed", "confirmed", "qualified", "generated", "reviewed", "submitted"]
STAGE_CN = {"": "待解析", "parsed": "已解析", "confirmed": "已确认", "qualified": "已自检",
            "generated": "已生成", "reviewed": "已审查", "submitted": "已递交"}
OUTCOMES = ("", "submitted", "won", "lost", "abandoned")
OUTCOME_CN = {"": "在投", "submitted": "已递交", "won": "中标", "lost": "未中标", "abandoned": "放弃"}
ACTIVE_TASK_STATUSES = ("queued", "running")
DOCUMENT_TASKS = ("parse", "generate")
GENERATION_QUEUE_TIMEOUT = dt.timedelta(hours=1)


def expire_queued_generations(s: Session, project_id: Optional[str] = None) -> None:
    """投递丢失或认领期间数据库持续不可用时兜底。绝不按耗时取消正在生成的任务。"""
    filters = [Task.kind == 'generate', Task.status == 'queued',
               Task.created_at < dt.datetime.utcnow() - GENERATION_QUEUE_TIMEOUT]
    if project_id is not None:
        filters.append(Task.project_id == project_id)
    # 正常轮询不取得写锁；和 worker 竞争时在 UPDATE 内再次检查状态。
    if s.scalar(select(Task.id).where(*filters).limit(1)):
        s.execute(update(Task).where(*filters).values(
            status='failed', message='生成任务排队超时，未开始执行，请重新生成'))


def lock_for_document_task(s: Session, project_id: str) -> Optional[Project]:
    """创建生成或重解析任务的第一步，检查活动任务和预留版本在同一个写事务中完成。"""
    if s.get_bind().dialect.name == "sqlite":
        # SQLite 忽略 FOR UPDATE。先取得写锁，避免两个页面同时通过活动任务检查。
        connection = s.connection()
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
    project = s.scalar(select(Project).where(Project.id == project_id).with_for_update())
    expire_queued_generations(s, project_id)
    return project


def active_task_id(s: Session, project_id: str, kinds: tuple[str, ...] = ()) -> Optional[str]:
    """项目内互斥任务。未限定类型时包括资料建议（重新解析需要等待全部任务）。"""
    query = select(Task.id).where(Task.project_id == project_id, Task.status.in_(ACTIVE_TASK_STATUSES))
    if kinds:
        query = query.where(Task.kind.in_(kinds))
    return s.scalar(query.limit(1))


def advance(p: Project, stage: str) -> bool:
    """把项目推进到 stage（仅当比当前更远）。返回是否发生推进。"""
    cur = STAGES.index(p.stage) if p.stage in STAGES else -1
    new = STAGES.index(stage)
    if new > cur:
        p.stage = stage
        return True
    return False


def log_event(s: Session, project_id: str, kind: str, message: str = "",
              data: Optional[dict[str, Any]] = None, actor: str = "") -> ProjectEvent:
    """actor 不传时取当前操作人上下文（请求中间件 / worker 任务设置），都没有记 system。"""
    ev = ProjectEvent(project_id=project_id, kind=kind, message=message, data=data,
                      actor=actor or current_actor() or "system")
    s.add(ev)
    return ev


def events(s: Session, project_id: str) -> list[ProjectEvent]:
    return list(s.execute(select(ProjectEvent).where(ProjectEvent.project_id == project_id)
                          .order_by(ProjectEvent.created_at.desc(), ProjectEvent.id.desc())).scalars())


def set_result(p: Project, key: str, value: Any, pkg_no: str = "") -> None:
    """results[key] 或 results[key][pkg_no] = value（按包的结果以包号分桶）。"""
    res = dict(p.results or {})
    if pkg_no:
        bucket = dict(res.get(key) or {})
        bucket[pkg_no] = value
        res[key] = bucket
    else:
        res[key] = value
    p.results = res


def parse_deadline(text: str) -> Optional[dt.datetime]:
    text = (text or "").strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _bid_time(text: str) -> Optional[dt.datetime]:
    # 只有日期的公告未明确截止时刻，不能自行认定为当天零点。
    return parse_deadline(text) if len((text or "").strip()) > 10 else None


def _now_beijing() -> dt.datetime:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).replace(tzinfo=None)


def days_left(deadline: str, now: Optional[dt.datetime] = None) -> Optional[float]:
    """距截止的天数（可为负=已过）；未录入返回 None。"""
    d = _bid_time(deadline)
    if d is None:
        return None
    delta = d - (now or _now_beijing())
    return delta.total_seconds() / 86400


def is_active(p: Project) -> bool:
    return p.outcome in ("", "submitted")


def sort_key(p: Project, now: Optional[dt.datetime] = None):
    """列表排序：在投未过期按截止日升序 → 在投已过期（近的在前）→ 在投无截止日 → 已结束（更新时间倒序）。"""
    now = now or _now_beijing()
    active = is_active(p)
    d = _bid_time(p.deadline) if active else None
    if not active:
        group, key = 3, 0.0
    elif d is None:
        group, key = 2, 0.0
    elif d > now:
        group, key = 0, d.timestamp()
    else:
        group, key = 1, -d.timestamp()
    return (group, key, -(p.updated_at.timestamp() if p.updated_at else 0))
