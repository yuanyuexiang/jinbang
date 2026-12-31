"""当前采购包的操作建议。由版本和门禁实时推导，不持久化，也不授权写操作。"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, computed_field


class WorkflowIssue(BaseModel):
    code: Literal[
        "not_generated", "trm_unconfirmed", "task_active", "superseded", "profile_mismatch",
        "inputs_changed", "inputs_missing", "confirmation_stale", "team_incomplete",
        "file_changed", "file_unreadable", "layout_issue", "technical_conflict", "preparation_incomplete",
        "review_required", "rules_changed", "review_blocked", "placeholders", "plans_unconfirmed",
    ]
    message: str


NextAction = Literal[
    "wait", "confirm_trm", "prepare", "regenerate", "review", "confirm_plans", "resolve", "export",
]


class PlanState(BaseModel):
    count: int
    confirmed: Optional[dict]


class WorkflowState(BaseModel):
    """同一次检查的快照。can_review 只看审查前提，can_export 还要通过全部导出检查。"""

    pkg_index: int
    result_key: str
    package_identity: str
    requested_profile: Optional[str]
    profile: Optional[str]  # 生成版本所属企业，兼容未提供 profile 的旧查询
    active_task_id: Optional[str]
    generation_id: Optional[str]
    generation: Optional[dict]
    review: Optional[dict]
    plans: Optional[PlanState] = None
    exports: list[dict]
    preflight: list[dict]
    issues: list[WorkflowIssue]
    can_review: bool

    @computed_field
    @property
    def blockers(self) -> list[str]:
        """保留原客户端使用的中文原因及顺序。"""
        return [issue.message for issue in self.issues]

    @computed_field
    @property
    def can_export(self) -> bool:
        return self.can_review and self.review is not None and not self.issues

    @computed_field
    @property
    def stale(self) -> bool:
        return any(issue.code in {
            "superseded", "profile_mismatch", "inputs_changed", "inputs_missing",
            "confirmation_stale", "file_changed", "file_unreadable",
        } for issue in self.issues)

    @computed_field
    @property
    def review_stale(self) -> bool:
        return self.review is not None and (
            self.stale or any(issue.code == "rules_changed" for issue in self.issues)
        )

    @computed_field
    @property
    def next_action(self) -> NextAction:
        codes = {issue.code for issue in self.issues}
        if self.active_task_id:
            return "wait"
        if "trm_unconfirmed" in codes or (
            not self.generation_id and any(item["blocking"] for item in self.preflight)
        ):
            return "confirm_trm"
        if not self.generation_id or codes & {
            "profile_mismatch", "inputs_missing", "confirmation_stale", "team_incomplete",
        }:
            return "prepare"
        if self.stale:
            return "regenerate"
        if self.can_export:
            return "export"
        if self.can_review and codes & {"review_required", "rules_changed"}:
            return "review"
        if codes == {"plans_unconfirmed"}:
            return "confirm_plans"
        return "resolve"
