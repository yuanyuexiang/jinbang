"""采购核对工作副本与已确认的生成依据分开保存。"""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from jb_agents.preflight import generation_issues
from jb_parser import parse
from jb_parser.classify import GOODS_LIST_XLSX, SPEC_DOC
from jb_parser.trm import TRM, PackageTRM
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


def _quote_scope(trm, pkg):
    return (trm.batch_name, trm.batch_no, pkg.sub_no, pkg.sub_name, pkg.pkg_no, pkg.pkg_name,
            pkg.project_name, pkg.sources, pkg.quote_rows, pkg.materials)


@lru_cache(maxsize=3)
def _read_archive(path: str, stamp: tuple) -> TRM:
    # 同一原包的核对、原文预览及暂存共享解析结果，调用方只复制需要的字段。
    with tempfile.TemporaryDirectory() as dest:
        return parse(path, dest)


def _fresh_trm(path: str) -> TRM:
    stat = Path(path).stat()
    return _read_archive(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))


def _restore_quote_sources(p, trm):
    """只对旧版转引包回读原件。保留用户核对内容，不写回数据库。"""
    legacy = [
        (i, pkg) for i, pkg in enumerate(trm.packages)
        if "quote_spec" not in pkg.model_fields_set and pkg.quote_rows and pkg.spec_docs
        and all(sd.reference_only for sd in pkg.spec_docs)
    ]
    if not legacy or not p.zip_path or not Path(p.zip_path).is_file():
        return
    try:
        fresh = _fresh_trm(p.zip_path)
    except Exception:
        trm.warnings.append("未能回读原包核对报价明细，请检查原件后重新解析")
        return
    for i, pkg in legacy:
        if i >= len(fresh.packages):
            continue
        raw = fresh.packages[i]
        if _quote_scope(trm, pkg) == _quote_scope(fresh, raw) and pkg.spec_docs == raw.spec_docs:
            pkg.quote_spec = deepcopy(raw.quote_spec)


def _goods_key(pkg: PackageTRM) -> tuple:
    return pkg.pkg_no, tuple(pkg.sources.get(GOODS_LIST_XLSX, []))


def _matches_goods(old: PackageTRM, new: PackageTRM) -> bool:
    if (_goods_key(old) != _goods_key(new) or not new.sub_name or new.quote_spec
            or (old.sub_no and old.sub_no != new.sub_no)
            or (old.sub_name and old.sub_name != new.sub_name)):
        return False
    # 旧版保存整个分标的行。只允许收窄到本包，逐行一致，兼容旧表头漏读规范书编号。
    rows = [row for row in old.materials if row.pkg == old.pkg_no]
    if not rows or len(rows) != len(new.materials):
        return False
    for before, after in zip(rows, new.materials):
        if not before.desc or not before.qty:
            return False
        if before.spec_id and before.spec_id != after.spec_id:
            return False
        if before.model_copy(update={"spec_id": after.spec_id}) != after:
            return False

    # 同号包不能只凭下标回填。除规范附件外，主文件、清单和其他原件路径须完全一致。
    def paths(pkg):
        return {k: v for k, v in pkg.sources.items() if k != SPEC_DOC}

    previous = set(old.sources.get(SPEC_DOC, []))
    return (paths(old) == paths(new) and previous <= set(new.sources.get(SPEC_DOC, []))
            and all(sd.source in previous for sd in old.spec_docs))


def _missing_body(pkg: PackageTRM) -> bool:
    return not any(not sd.reference_only and (sd.param_rows or sd.n_paragraphs > 10)
                   for sd in pkg.spec_docs)


def _verified_specs(old: PackageTRM, new: PackageTRM) -> bool:
    if not _missing_body(old) or _missing_body(new):
        return False
    # 同一规范编号可由多个分册组成。正文仍须来自该包，且与旧封面编号一致。
    ids = {doc.spec_id for doc in old.spec_docs if doc.spec_id}
    if ids and ids != {doc.spec_id for doc in new.spec_docs}:
        return False
    paths = set(new.sources.get(SPEC_DOC, []))
    return all(doc.source in paths for doc in new.spec_docs)


def _restore_goods_sources(p, current: TRM, original: TRM) -> None:
    """旧货物包仅补工作副本，原件校验同步采用相同的规范证据，均不写库。"""
    legacy = [
        i for i, pkg in enumerate(original.packages)
        if pkg.pkg_no and pkg.materials and pkg.sources.get(GOODS_LIST_XLSX)
        and not pkg.conflicts and not pkg.quote_spec
        and (not pkg.sub_name or not pkg.sub_no or _missing_body(pkg)
             or any(row.pkg != pkg.pkg_no for row in pkg.materials))
    ]
    if not legacy or not p.trm or not original.batch_no or not p.zip_path:
        return
    try:
        fresh = _fresh_trm(p.zip_path)
    except Exception:
        warning = "未能回读原包核对货物清单和技术规范，请检查原件"
        if warning not in current.warnings:
            current.warnings.append(warning)
        return
    if (fresh.batch_no != original.batch_no
            or (original.batch_name and fresh.batch_name != original.batch_name)
            or len(fresh.packages) != len(original.packages)
            or len(current.packages) != len(original.packages)):
        return
    old_keys = Counter(map(_goods_key, original.packages))
    new_keys = Counter(map(_goods_key, fresh.packages))
    confirmed = (p.trm_confirmed or {}).get("packages", [])
    for i in legacy:
        old, new, pkg = original.packages[i], fresh.packages[i], current.packages[i]
        key = _goods_key(old)
        if (old_keys[key] != 1 or new_keys[key] != 1 or _goods_key(pkg) != key
                or not _matches_goods(old, new)):
            continue
        if new.conflicts:
            # 例如同一编号只读到一个分册。保留旧原件并阻止按不完整规范生成。
            old.conflicts = list(new.conflicts)
            pkg.conflicts = list(new.conflicts)
            continue
        if pkg.materials == old.materials:
            pkg.materials = deepcopy(new.materials)
        # 曾经有值的字段即使现已为空也属人工核对结果。回填依据随首次暂存一同留存。
        prior = confirmed[i] if i < len(confirmed) else {}
        if not pkg.identity_source and (not pkg.sub_no or pkg.sub_no == new.sub_no):
            for field in ("sub_no", "sub_name"):
                if (getattr(new, field) and not getattr(old, field)
                        and not getattr(pkg, field) and not prior.get(field)):
                    setattr(pkg, field, getattr(new, field))
                    pkg.identity_source = new.identity_source
        # 只锁定确由原件补出的编号。旧记录中独立核实过的人工编号仍可沿用。
        if pkg.sub_no == new.sub_no:
            old.sub_no = new.sub_no
        if _verified_specs(old, new):
            if pkg.spec_docs == old.spec_docs and pkg.sources == old.sources:
                pkg.spec_docs = deepcopy(new.spec_docs)
                pkg.sources[SPEC_DOC] = list(new.sources[SPEC_DOC])
            if not _missing_body(pkg):
                old.spec_docs = deepcopy(new.spec_docs)
                old.sources[SPEC_DOC] = list(new.sources[SPEC_DOC])


def review_models(p, *, include_draft: bool = True) -> tuple[TRM, TRM]:
    """工作副本和校验用原件共用一次回读，原件预览不采用草稿标识。"""
    draft = (p.results or {}).get("purchase_draft") if include_draft else None
    current = TRM.model_validate(draft or p.trm_confirmed or p.trm or {})
    original = TRM.model_validate(p.trm or p.trm_confirmed or {})
    _restore_goods_sources(p, current, original)
    return current, original


def editor(p):
    saved = (p.results or {}).get("purchase_draft")
    trm, _ = review_models(p)
    _restore_quote_sources(p, trm)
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
            ("quote_spec", "技术响应可用的报价明细"),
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
    _, original = review_models(p)
    _restore_quote_sources(p, original)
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
        if pkg.quote_spec != source.quote_spec or (
            pkg.quote_spec and _quote_scope(trm, pkg) != _quote_scope(original, source)
        ):
            raise ValueError("报价明细或对应的批次、标包与原件不一致，请重新核对")
        if pkg.use_quote_spec and not pkg.uses_quote_spec:
            raise ValueError("未能核实本包报价明细，不能用作技术响应依据")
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
