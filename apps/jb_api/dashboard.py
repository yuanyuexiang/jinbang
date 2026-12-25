"""项目列表的只读批量查询。"""

from typing import Annotated

from fastapi import APIRouter
from jb_docgen.dashboard import ProjectSummary, summarize
from jb_store import session
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


class WorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_ids: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]] = Field(
        max_length=20
    )


@router.post("/workflows", response_model=list[ProjectSummary])
def workflows(body: WorkflowRequest):
    """按项目首次出现的顺序返回摘要。实际操作仍按当前版本重新校验。"""
    from .main import UPLOAD_DIR

    with session() as s:
        return summarize(s, body.project_ids, UPLOAD_DIR)
