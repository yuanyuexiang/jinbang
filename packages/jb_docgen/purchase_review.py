"""采购核对工作副本与已确认的生成依据分开保存。"""

from __future__ import annotations

import re
import tempfile

from jb_agents.preflight import generation_issues
from jb_parser import parse
from jb_parser.trm import TRM
from jb_store import projects as pm

from .workflow import fingerprint

PACKAGE_FIELDS = {
    "sub_no": "分标编号",
    "sub_name": "分标名称",
    "pkg_no": "包号",
    "pkg_name": "包名称",
    "project_name": "项目名称",
    "project_unit": "项目单位",
    "budget_yuan": "预算",
    "max_price": "最高限价",
    "duration_days": "工期",
    "price_mode": "报价方式",
    "allow_consortium": "联合体",
    "quote_rows": "报价行数",
    "scoring_ref": "评审办法",
}
IDENTITY = ("sub_no", "pkg_no")


def revision(p):
    return fingerprint([p.trm, p.trm_confirmed, (p.results or {}).get("purchase_draft")])


def editor(p):
    saved = (p.results or {}).get("purchase_draft")
    trm = TRM.model_validate(saved or p.trm_confirmed or p.trm)
    return {
        "value": trm,
        "draft": bool(saved),
        "revision": revision(p),
        "issues": [generation_issues(trm, pkg) for pkg in trm.packages],
    }


def preview(p):
    with tempfile.TemporaryDirectory() as dest:
        fresh = parse(p.zip_path, dest)
    old = TRM.model_validate((p.results or {}).get("purchase_draft") or p.trm_confirmed or p.trm)
    changes = []

    def compare(label, a, b):
        if a != b:
            changes.append(
                {
                    "label": label,
                    "before": str(a if a is not None else "未识别")[:180],
                    "after": str(b if b is not None else "未识别")[:180],
                }
            )

    for key, label in [
        ("batch_name", "批次名称"),
        ("batch_no", "采购编号"),
        ("purchaser", "采购人"),
    ]:
        compare(label, getattr(old, key), getattr(fresh, key))
    compare("财务年度", old.financial_years, fresh.financial_years)
    compare("成立次年起算", old.since_founded, fresh.since_founded)
    compare("采购包数量", len(old.packages), len(fresh.packages))
    for k, v in fresh.key_terms.model_dump().items():
        compare("采购要求 · " + k, getattr(old.key_terms, k), v)
    for i, (before, after) in enumerate(zip(old.packages, fresh.packages)):
        for key, label in PACKAGE_FIELDS.items():
            compare(f"第 {i + 1} 包 · {label}", getattr(before, key), getattr(after, key))
        for key, label in [
            ("spec_docs", "规范及参数"),
            ("qualification", "资格要求"),
            ("materials", "货物清单"),
            ("conflicts", "原件冲突"),
        ]:
            if getattr(before, key) != getattr(after, key):
                changes.append(
                    {
                        "label": f"第 {i + 1} 包 · {label}",
                        "before": "原记录",
                        "after": "有变动，需重核",
                    }
                )
    return {"revision": revision(p), "changes": changes}


def _identities(trm):
    return [(k.sub_no, k.pkg_no, k.sub_name) for k in trm.packages]


def clear_package_context(s, p, trm):
    if not (p.trm_confirmed or p.trm):
        return
    old = TRM.model_validate(p.trm_confirmed or p.trm)
    if _identities(old) == _identities(trm) and old.batch_no == trm.batch_no:
        return
    # 历史产物仍可追溯，按下标保存的选择不能关联到另一个包。
    results = dict(p.results or {})
    saved = {
        k: results.pop(k)
        for k in (
            "material_selections",
            "bid_facts",
            "relationship_confirmations",
            "requirement_links",
        )
        if k in results
    }
    if saved:
        pm.log_event(s, p.id, "scope_change", "采购包发生变化，原选材与确认已归档", saved)
    p.results = results


def save(s, p, trm: TRM, token: str, draft: bool):
    if pm.active_task_id(s, p.id, pm.DOCUMENT_TASKS):
        raise ValueError("解析或生成期间不能修改采购信息")
    if token and token != revision(p):
        raise ValueError("采购信息已有新版本，请刷新后核对，当前编辑未覆盖新版本")
    original = TRM.model_validate(p.trm or p.trm_confirmed)
    if len(trm.packages) != len(original.packages):
        raise ValueError("采购包数量与原件不一致，请重新解析")
    for i, pkg in enumerate(trm.packages):
        source = original.packages[i]
        if any(getattr(source, k) and getattr(source, k) != getattr(pkg, k) for k in IDENTITY):
            raise ValueError("分标编号或包号与已识别原件冲突，请核对原包或上传正确版本")
        for key in IDENTITY:
            if re.search(r"[/\\:\x00]|\.\.", getattr(pkg, key)):
                raise ValueError("分标编号和包号不能包含路径符号")
        if pkg.conflicts != source.conflicts or pkg.sources != source.sources:
            raise ValueError("原件来源或冲突记录已变化，请重新核对")

        def spec_identity(item):
            return (
                item.source,
                item.spec_id,
                item.reference_only,
                item.n_paragraphs,
                [(r.row, r.name, r.required, r.unit) for r in item.param_rows],
            )

        if list(map(spec_identity, pkg.spec_docs)) != list(map(spec_identity, source.spec_docs)):
            raise ValueError("规范书须来自原采购包，请补齐后重新上传")
    if draft:
        pm.set_result(p, "purchase_draft", trm.model_dump())
        return
    clear_package_context(s, p, trm)
    if p.trm_confirmed and TRM.model_validate(p.trm_confirmed) != trm:
        pm.log_event(
            s,
            p.id,
            "purchase_revision",
            "已归档上次核对结果",
            {"previous_confirmed": p.trm_confirmed},
        )
    p.results = {k: v for k, v in (p.results or {}).items() if k != "purchase_draft"}
    p.trm_confirmed = trm.model_dump()
    p.batch_name, p.batch_no, p.status = trm.batch_name, trm.batch_no, "confirmed"
    pm.advance(p, "confirmed")
    pm.log_event(s, p.id, "confirmed", "采购信息已核对并保存", {"basis": trm.review_basis})
