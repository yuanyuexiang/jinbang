"""生成版本、审查证据与正式导出门禁。HTTP 层只负责调用和错误映射。

版本清单存于 Project.results.artifacts；旧产出没有清单时仅可作为草稿下载。
内容指纹包含完整 TRM / 聚合档案 / 附件元数据，避免跨包或沿用旧资料。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Optional

import docx
from jb_kb import repo
from jb_kb.models import CompanyProfile, bid_profile_data, bid_record_data
from jb_kb.selection import MaterialSelection, select_profile
from jb_parser.trm import TRM
from jb_rules import Context, RuleSetting, review
from jb_store import Project, Task
from jb_store import config as cfg
from jb_store import projects as pm
from jb_store.models import KbAttachment
from sqlalchemy import select

from . import pick_product
from .export import export
from .placeholders import PLAN_PREFIX, count_plans, scan_docx, scan_markers, strip_plans
from .techparams import fill_spec, product_for_spec
from .workflow_status import WorkflowIssue, WorkflowState


class WorkflowError(ValueError):
    pass


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), default=str).encode()).hexdigest()


def package_identity(trm: TRM, index: int) -> str:
    """重试绑定原批次与包内容（含分标、包号及原件来源），不用可能重号的展示名或下标。"""
    return fingerprint([trm.batch_no, trm.batch_name, trm.packages[index].model_dump()])


def file_hash(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inputs(s, p: Project, profile: str, pkg_index: Optional[int] = None):
    cp = repo.load_profile(s, profile)
    if cp is None or not (p.trm_confirmed or p.trm):
        raise WorkflowError("企业档案或采购文件解析结果不存在，请补齐资料后重新生成")
    trm = TRM.model_validate(p.trm_confirmed or p.trm)
    attachments = [{"id": a.id, "sha256": a.sha256} for a in s.scalars(
        select(KbAttachment).where(KbAttachment.company == profile).order_by(KbAttachment.id))]
    return trm, cp, input_digest(p, trm, cp, attachments, pkg_index)


def input_digest(p: Project, trm: TRM, cp: CompanyProfile, attachments: list[dict],
                 pkg_index: Optional[int] = None) -> str:
    # 整批资格检查仍取完整输入；任命另一包或另一企业的人员不会使本包成品失效。
    # 首次任命时三个资料集均为空，修订号仍须绑定项目和包，避免切包后的旧表单串写。
    scoped = {} if pkg_index is None else {'project_id': p.id, 'pkg_index': pkg_index}
    for kind in ('bid_facts', 'relationship_confirmations', 'material_selections'):
        values = (p.results or {}).get(kind, {})
        if pkg_index is not None:
            key = material_key(pkg_index, cp.name)
            values = {key: values[key]} if key in values else {}
        scoped[kind] = values
    return fingerprint({"generation_rules_version": 6, "trm": trm.model_dump(),
                        "profile": bid_profile_data(cp), "attachments": attachments,
                        "open_time": p.open_time, "deadline": p.deadline, **scoped})


def material_key(pkg_index: int, profile: str) -> str:
    return json.dumps([pkg_index, profile], ensure_ascii=False)


def material_selection(p: Project, pkg_index: int, profile: str) -> MaterialSelection:
    data = (p.results or {}).get("material_selections", {}).get(material_key(pkg_index, profile), {})
    return MaterialSelection.model_validate(data)


def selected_profile(p: Project, pkg_index: int, profile: CompanyProfile):
    from .preparation import apply_facts
    selection = material_selection(p, pkg_index, profile.name)
    years = (p.trm_confirmed or p.trm or {}).get("financial_years")
    if years and selection.financials is None:
        selection.financials = [f.id for f in profile.financials if f.status == "approved"
                                and f.report_kind == "independent" and f.year.rstrip("年") in set(map(str, years))]
    prepared = apply_facts(p, pkg_index, profile)
    team = prepared.bid_context.get('team')
    if team:
        selection.personnel = [m['person_id'] for m in team['members']]
    elif (p.results or {}).get('bid_facts', {}).get(material_key(pkg_index, profile.name), {}).get('team'):
        # 人员删除、转为待审核或确认过期：回到团队任务重选，不把过期 ID 交给通用选材页。
        selection.personnel = []
    return select_profile(prepared, selection)


def qualify_selected(p: Project, trm: TRM, profile: CompanyProfile, use_llm: bool):
    from jb_agents.qualify import FeasibilityReport, qualify_package
    return FeasibilityReport(batch_name=trm.batch_name, company=profile.name, packages=[
        qualify_package(pkg, selected_profile(p, i, profile), use_llm,
                        deadline=p.deadline or trm.key_terms.bid_deadline, trm=trm)
        for i, pkg in enumerate(trm.packages)])


def qualification_bases(s, p: Project, cp: CompanyProfile) -> dict:
    """逐包只追踪资格判断所用资料，联系方式不影响资格，另一个包的选材不串扰。"""
    trm = TRM.model_validate(p.trm_confirmed or p.trm)
    shared = trm.model_dump(exclude={'packages', 'scoring_templates', 'warnings', 'source_zip'})
    files = {a.id: a.sha256 for a in s.scalars(select(KbAttachment).where(KbAttachment.company == cp.name))}
    bases = {}
    for index, pkg in enumerate(trm.packages):
        selected = selected_profile(p, index, cp)
        records = {kind: [bid_record_data(x) for x in getattr(selected, kind)]
                   for kind in ('certificates', 'personnel', 'performances', 'test_reports')}
        ids = {aid for values in records.values() for item in values for aid in item.get('attachments', [])}
        bases[trm.package_key(index)] = fingerprint({'company': cp.name, 'shared': shared,
            'package': pkg.model_dump(exclude={'scoring_ref', 'spec_docs', 'materials',
                                               'quote_spec', 'use_quote_spec'}),
            'team': selected.bid_context.get('team'),
            'records': records, 'attachments': {aid: files.get(aid) for aid in ids}, 'deadline': p.deadline})
    return bases


def save_qualification_report(p: Project, profile: str, report: dict, input_hash: str,
                              confirmed: bool, package_bases: Optional[dict] = None) -> None:
    reports = dict((p.results or {}).get('qualification_reports', {}))
    reports[profile] = {'report': report, 'input_hash': input_hash,
                        'confirmed': confirmed, 'checked_on': date.today().isoformat(),
                        'package_bases': package_bases, 'package_keys': list(package_bases or {})}
    pm.set_result(p, 'qualification_reports', reports)


def qualification_state(s, p: Project, profile: str, pkg_index: Optional[int] = None) -> dict:
    """按企业恢复检查结果；采购信息、选材或本次安排变化后只作为历史依据展示。"""
    trm, cp, current_hash = inputs(s, p, profile)
    if pkg_index is not None and not 0 <= pkg_index < len(trm.packages):
        raise WorkflowError('采购包不存在')
    saved = (p.results or {}).get('qualification_reports', {}).get(profile)
    if not saved:
        previous = (p.results or {}).get('qualify', {})
        return {'report': None, 'stale': previous.get('profile') == profile}
    bases = qualification_bases(s, p, cp)
    keys = [trm.package_key(pkg_index)] if pkg_index is not None else list(bases)
    old = saved.get('package_bases')
    changed = any(old.get(key) != bases[key] for key in keys) if old else saved.get('input_hash') != current_hash
    result = {'report': saved['report'], 'stale': changed
              or saved.get('confirmed') != (p.trm_confirmed is not None)
              or saved.get('checked_on') != date.today().isoformat()}
    if pkg_index is not None:
        old_keys = saved.get('package_keys') or list(old or {})
        old_index = old_keys.index(keys[0]) if keys[0] in old_keys else None
        packages = saved['report'].get('packages', [])
        result['package_report'] = packages[old_index] if old_index is not None and old_index < len(packages) else None
        if not old_keys:
            pkg = trm.packages[pkg_index]
            matches = [item for item in packages if (item.get('sub_no'), item.get('pkg_no')) == (pkg.sub_no, pkg.pkg_no)]
            if len(matches) == 1:
                result['package_report'] = matches[0]
    return result


def save_selection(p: Project, pkg_index: int, profile: CompanyProfile, data: dict) -> None:
    selection = MaterialSelection.model_validate(data)
    select_profile(profile, selection)  # 校验所有引用属于本企业且已审核
    # 改变选材人员后，原来的项目岗位与到岗确认不能继续生效。
    if selection.personnel != material_selection(p, pkg_index, profile.name).personnel:
        facts = dict((p.results or {}).get('bid_facts', {}))
        key = material_key(pkg_index, profile.name)
        if facts.get(key, {}).get('team'):
            facts[key] = {k: v for k, v in facts[key].items() if k != 'team'}
            pm.set_result(p, 'bid_facts', facts)
    selections = dict((p.results or {}).get("material_selections", {}))
    selections[material_key(pkg_index, profile.name)] = selection.model_dump()
    pm.set_result(p, "material_selections", selections)


def artifacts(p: Project) -> dict:
    return (p.results or {}).get("artifacts", {})


def latest_artifact(versions: dict, pkg_index: int) -> Optional[dict]:
    matches = [a for a in versions.values() if a["pkg_index"] == pkg_index]
    return max(matches, key=lambda a: a["created_at"], default=None)


def latest(p: Project, pkg_index: int, profile: str = "") -> Optional[dict]:
    """先取本包最新版本，再核对企业。不能回退到该企业已被替代的旧版。"""
    current = latest_artifact(artifacts(p), pkg_index)
    if profile and current and current["profile"] != profile:
        return None
    return current


def save_artifact(p: Project, a: dict) -> None:
    pm.set_result(p, "artifacts", {**artifacts(p), a["id"]: a})


@lru_cache(maxsize=64)
def _markers(path: str, mtime_ns: int, size: int) -> tuple[int, int]:
    todos, plans = scan_markers(path)
    return len(todos), plans


def markers(path: Path) -> tuple[int, int]:
    """（待补充数, 拟实施响应前缀数）；生成件不可变，按 mtime/大小缓存，工作台轮询不重复解析。"""
    stat = path.stat()
    return _markers(str(path), stat.st_mtime_ns, stat.st_size)


def plan_state(a: dict, out_dir: str) -> dict:
    """本版本 AI 拟实施响应条数及确认记录；文件指纹或条数变化时确认失效。"""
    count = 0
    for name in a["files"]:
        path = Path(out_dir) / name
        if path.is_file():
            try:
                count += markers(path)[1]
            except Exception:
                pass  # 文件不可读由 blockers 单独报告
    confirmed = a.get("plan_confirmation")
    if not confirmed or confirmed.get("files") != a["files"] or confirmed.get("count") != count:
        confirmed = None
    return {"count": count, "confirmed": confirmed}


def settings(s) -> dict:
    return {k: RuleSetting(rule_id=k, enabled=v["enabled"], level_override=v["level_override"],
                           params=v["params"], note=v["note"])
            for k, v in cfg.rule_settings(s).items()}


def rules_hash(s) -> str:
    return fingerprint({k: v.model_dump() for k, v in settings(s).items()})


def _project_issues(p: Project, active: Optional[str]) -> list[WorkflowIssue]:
    issues = []
    if not p.trm_confirmed:
        issues.append(WorkflowIssue(code="trm_unconfirmed",
                                    message="采购信息尚未核对，请先核对并保存采购信息"))
    if active:
        issues.append(WorkflowIssue(code="task_active", message="正在解析或生成文件，请等待任务完成"))
    return issues


@dataclass(frozen=True)
class VersionInputs:
    """仅供批量只读查询预加载。写操作始终重新读取档案、规则及文件。"""
    profile: Optional[CompanyProfile]
    digest: str
    rules_hash: str
    file_hash: Callable[[Path], str]


def _current_inputs(s, p, a, loaded: Optional[VersionInputs]):
    if loaded is None:
        _, cp, digest = inputs(s, p, a["profile"], a["pkg_index"])
        return cp, digest
    if loaded.profile is None or loaded.profile.name != a["profile"]:
        raise WorkflowError("企业档案不可用")
    return loaded.profile, loaded.digest


def _source_issues(s, p: Project, a: dict, out_dir: str, profile: str,
                   active: Optional[str], loaded: Optional[VersionInputs] = None) -> list[WorkflowIssue]:
    issues = _project_issues(p, active)
    if latest(p, a["pkg_index"])["id"] != a["id"]:
        issues.append(WorkflowIssue(code="superseded", message="此文件已有更新版本，请使用最新生成结果"))
    if profile and profile != a["profile"]:
        issues.append(WorkflowIssue(code="profile_mismatch",
                                    message="当前企业与生成文件使用的企业不一致，请重新生成"))
    try:
        current_profile, digest = _current_inputs(s, p, a, loaded)
        if digest != a["input_hash"]:
            issues.append(WorkflowIssue(code="inputs_changed",
                                        message="采购要求、企业档案或附件已变化，请重新生成后复查"))
        from .preparation import TITLES, fact_state, team_blockers
        for kind, state in fact_state(p, a["pkg_index"], current_profile).items():
            if state["stale"]:
                title = TITLES[kind]
                issues.append(WorkflowIssue(code="confirmation_stale",
                                            message=title + "确认已失效，请重新核实"))
        for message in team_blockers(p, a["pkg_index"], current_profile):
            issues.append(WorkflowIssue(code="team_incomplete", message=message))
    except WorkflowError as exc:
        issues.append(WorkflowIssue(code="inputs_missing", message=str(exc)))
    hash_file = loaded.file_hash if loaded else file_hash
    for name, digest in a["files"].items():
        path = Path(out_dir) / name
        if not path.is_file() or hash_file(path) != digest:
            issues.append(WorkflowIssue(code="file_changed", message=f"文件缺失或已被修改，请重新生成：{name}"))
    return list({(item.code, item.message): item for item in issues}.values())


def source_blockers(s, p: Project, a: dict, out_dir: str, profile: str = "") -> list[str]:
    active = pm.active_task_id(s, p.id, pm.DOCUMENT_TASKS)
    return [item.message for item in _source_issues(s, p, a, out_dir, profile, active)]


def _export_issues(s, p: Project, a: dict, out_dir: str,
                   loaded: Optional[VersionInputs] = None) -> list[WorkflowIssue]:
    """仅正式导出需要的附加检查。审查、评分和确认响应位置只校验版本来源。"""
    issues = []
    if a.get("technical_conflict"):
        issues.append(WorkflowIssue(code="technical_conflict", message=a["technical_conflict"]))
    for filename, messages in a.get("layout_issues", {}).items():
        kind = "商务文件" if "商务文件" in filename else "技术文件"
        issues.extend(WorkflowIssue(code="layout_issue", message=f"{kind} · {msg}") for msg in messages)
    from .readiness import readiness
    try:
        current_profile, _ = _current_inputs(s, p, a, loaded)
        prepared = readiness(p, a["pkg_index"], current_profile)
        issues.extend(WorkflowIssue(code="preparation_incomplete", message=x["message"])
                      for x in prepared["confirmations"])
    except WorkflowError as exc:
        issues.append(WorkflowIssue(code="inputs_missing", message=str(exc)))
    rep = a.get("review")
    if not rep:
        issues.append(WorkflowIssue(code="review_required", message="当前标书尚未检查，请先检查投标文件"))
    else:
        if rep["rules_hash"] != (loaded.rules_hash if loaded else rules_hash(s)):
            issues.append(WorkflowIssue(code="rules_changed", message="文件检查规则已修改，请重新检查标书"))
        if rep["blocked"]:
            issues.append(WorkflowIssue(code="review_blocked",
                                        message="标书存在可能导致投标无效的问题，请修改后重新检查"))
    # 待补充门禁独立于可配置规则，不可通过停用 DOC-01 绕过。
    for name in a["files"]:
        path = Path(out_dir) / name
        if path.is_file():
            try:
                count = markers(path)[0]
                if count:
                    issues.append(WorkflowIssue(code="placeholders",
                        message=f"{name} 仍有 {count} 处【待补充】，请核对缺项或起草状态后重新生成"))
            except Exception:
                issues.append(WorkflowIssue(code="file_unreadable", message=f"文件无法读取，请重新生成：{name}"))
    return issues


def _check_version(s, p: Project, a: dict, out_dir: str, profile: str,
                   active: Optional[str], loaded: Optional[VersionInputs] = None) -> tuple[bool, list[WorkflowIssue], dict]:
    source = _source_issues(s, p, a, out_dir, profile, active, loaded)
    issues = source + _export_issues(s, p, a, out_dir, loaded)
    can_review = not source and not any(item.code == "file_unreadable" for item in issues)
    # 拟实施响应须经负责人确认。允许先检查文件，禁止在确认前正式导出。
    plans = plan_state(a, out_dir)
    if plans["count"] and not plans["confirmed"]:
        issues.append(WorkflowIssue(
            code="plans_unconfirmed",
            message=(f"文件含 {plans['count']} 条 AI 拟实施响应，需投标负责人逐条审阅后在“文件检查”中确认。"
                     f"确认后正式导出时去除“{PLAN_PREFIX}”前缀"),
        ))
    return can_review, issues, plans


def blockers(s, p: Project, a: dict, out_dir: str, profile: str = "") -> list[str]:
    active = pm.active_task_id(s, p.id, pm.DOCUMENT_TASKS)
    _, issues, _ = _check_version(s, p, a, out_dir, profile, active)
    return [item.message for item in issues]


def confirm_plans(s, p: Project, pkg_index: int, profile: str, generation_id: str,
                  out_dir: str) -> dict:
    """投标负责人确认本版本全部 AI 拟实施响应；绑定生成版本与文件指纹，重新生成后自动失效。"""
    from jb_store.auth import current_actor

    a = latest(p, pkg_index)
    if not a or a["id"] != generation_id:
        raise WorkflowError("只能确认本包最新生成版本，请刷新后重试")
    if not profile or profile != a["profile"]:
        raise WorkflowError("当前企业与生成文件使用的企业不一致，请重新生成")
    reasons = source_blockers(s, p, a, out_dir, profile)
    if reasons:
        raise WorkflowError("；".join(reasons))
    count = plan_state(a, out_dir)["count"]
    if not count:
        raise WorkflowError("本版本没有需要确认的 AI 拟实施响应")
    confirmation = {"actor": current_actor(), "at": datetime.utcnow().isoformat(timespec="seconds"),
                    "count": count, "files": dict(a["files"])}
    save_artifact(p, {**a, "plan_confirmation": confirmation})
    trm = TRM.model_validate(p.trm_confirmed or p.trm)
    pkg_no = trm.packages[pkg_index].pkg_no if pkg_index < len(trm.packages) else ""
    pm.log_event(s, p.id, "plans_confirmed",
                 f"{pkg_no} 确认 {count} 条 AI 拟实施响应" + (f"（第 {a['version']} 版）" if a.get("version") else ""),
                 {"pkg_no": pkg_no, "generation_id": a["id"], "count": count})
    return {"count": count, "confirmed": confirmation}


def review_generation(s, p: Project, pkg_index: int, profile: str, out_dir: str) -> dict:
    a = latest(p, pkg_index)
    if not a:
        raise WorkflowError("本包没有可追溯的生成版本，请先生成文件")
    reasons = source_blockers(s, p, a, out_dir, profile)
    if reasons:
        raise WorkflowError("；".join(reasons))
    trm, cp, _ = inputs(s, p, a["profile"])
    pkg = trm.packages[pkg_index]
    cp = selected_profile(p, pkg_index, cp)
    from .master import blank_form_tables

    texts, todos, blank = {}, {}, {}
    for name in a["files"]:
        path = str(Path(out_dir) / name)
        todos[name] = scan_docx(path)
        d = docx.Document(path)
        texts[name] = "\n".join([x.text for x in d.paragraphs] +
                                [c.text for t in d.tables for r in t.rows for c in r.cells])
        blank[name] = blank_form_tables(d)
    product = pick_product(cp, pkg, a.get("product_model") or None)
    rule_settings = settings(s)
    rep = review(Context(trm=trm, pkg=pkg, profile=cp,
                         tech_params=[fill_spec(sd, product_for_spec(pkg, sd, product))
                                      for sd in pkg.spec_docs if not sd.reference_only],
                         docx_todos=todos, doc_texts=texts, blank_tables=blank,
                         open_date=(p.open_time or trm.key_terms.bid_open_time
                                    or p.deadline or trm.key_terms.bid_deadline or "")[:10] or None),
                 settings=rule_settings)
    result = {"generation_id": a["id"], "blocked": rep.blocked, "counts": rep.counts(),
              "findings": [f.model_dump() for f in rep.findings], "markdown": rep.markdown(),
              "rules_hash": fingerprint({k: v.model_dump() for k, v in rule_settings.items()})}
    save_artifact(p, {**a, "review": result})
    pm.set_result(p, "review", {**result, "profile": profile}, trm.package_key(pkg_index))
    pm.advance(p, "reviewed")
    pm.log_event(s, p.id, "reviewed", f"{pkg.pkg_no} 合规审查：{'存在否决项' if rep.blocked else '无否决项'}",
                 {"pkg_no": pkg.pkg_no, "generation_id": a["id"], "blocked": rep.blocked})
    return result


def scoring_draft(s, p: Project, pkg_index: int, profile: str, task_id: str, out_dir: str) -> str:
    """评分材料必须来自本包、当前企业的最新完成版本，且输入仍然有效。"""
    task = s.get(Task, task_id)
    artifact = latest(p, pkg_index)
    if (not task or task.project_id != p.id or task.kind != "generate"
            or task.status != "done" or not artifact or artifact["id"] != task_id
            or artifact["profile"] != profile):
        raise WorkflowError("评分任务必须属于当前项目、标包、企业的最新完成版本")
    reasons = source_blockers(s, p, artifact, out_dir, profile)
    if reasons:
        raise WorkflowError("；".join(reasons))
    return (task.result or {}).get("draft_markdown", "")


def workflow_state(s, p: Project, pkg_index: int, profile: str, out_dir: str) -> dict:
    trm = TRM.model_validate(p.trm_confirmed or p.trm or {})
    if not 0 <= pkg_index < len(trm.packages):
        raise WorkflowError("所选采购包不存在，请核对采购信息并重新选择")
    active = pm.active_task_id(s, p.id, pm.DOCUMENT_TASKS)
    a = latest(p, pkg_index)
    task = s.get(Task, a["id"]) if a else None
    return package_state(s, p, pkg_index, profile, out_dir, trm, active, a,
                         generation=task.result if task else None).model_dump()


def package_state(s, p: Project, pkg_index: int, profile: str, out_dir: str, trm: TRM,
                  active: Optional[str], a: Optional[dict], *, generation: Optional[dict] = None,
                  loaded: Optional[VersionInputs] = None) -> WorkflowState:
    """详情与工作台共用操作推导；批量查询不加载生成任务的正文。"""
    from jb_agents.preflight import generation_issues

    preflight = generation_issues(trm, trm.packages[pkg_index])
    if a:
        can_review, issues, plans = _check_version(s, p, a, out_dir, profile, active, loaded)
    else:
        can_review, plans = False, None
        issues = _project_issues(p, active)
        issues.append(WorkflowIssue(code="not_generated", message="请先生成文件，再审查和正式导出"))
    return WorkflowState(
        pkg_index=pkg_index, result_key=trm.package_key(pkg_index), requested_profile=profile or None,
        package_identity=package_identity(trm, pkg_index),
        preflight=preflight, active_task_id=active, profile=a["profile"] if a else None,
        generation_id=a["id"] if a else None, generation=generation,
        review=a.get("review") if a else None, issues=issues, can_review=can_review, plans=plans,
        exports=a.get("exports", []) if a and not issues else [],
    )


def formal_export(s, p: Project, filename: str, out_dir: str, want_pdf: bool, force: bool) -> dict:
    a = next((a for a in artifacts(p).values() if filename in a["files"]), None)
    reasons = blockers(s, p, a, out_dir) if a else ["旧文件无生成版本记录，请重新生成并审查"]
    if force:
        reasons.insert(0, "正式导出不允许强制绕过检查")
    result = {"ok": False, "blocked_by": reasons, "blocked_count": len(reasons),
              "docx": None, "pdf": None, "notes": []}
    if not reasons:
        # 在副本上清理元数据，不改变已审查草稿的指纹；正式文件采用独立名称。
        with tempfile.TemporaryDirectory(dir=Path(out_dir).parent) as tmp:
            name = (f"正式_{Path(filename).stem}_导出{uuid.uuid4().hex[:8]}.docx"
                    if a.get("version") else f"正式_{uuid.uuid4().hex[:12]}_{filename}")
            copy = Path(tmp) / name
            shutil.copyfile(Path(out_dir) / filename, copy)
            # 门禁已要求确认；此处只在副本上去前缀，并复核没有残留。
            stripped = strip_plans(str(copy))
            if count_plans(str(copy)):
                result.update(blocked_by=["AI 拟实施响应前缀未能全部去除，请重新生成后再导出"], blocked_count=1)
                pm.log_event(s, p.id, "exported", f"正式导出 {filename}：未能完成",
                             {"filename": filename, "generation_id": a["id"], "ok": False,
                              "blocked_by": result["blocked_by"]})
                return result
            res = export(str(copy), want_pdf=want_pdf)
            if stripped:
                res.notes.insert(0, f"已去除 {stripped} 处“{PLAN_PREFIX}”前缀")
            # PDF 转换可能耗时数分钟，发布前再次读取资料与规则，防止期间变更。
            s.expire_all()
            s.refresh(p)
            current = artifacts(p).get(a["id"])
            changed = blockers(s, p, current, out_dir) if current else ["生成版本记录已变化"]
            if changed:
                result.update(blocked_by=changed, blocked_count=len(changed))
                pm.log_event(s, p.id, "exported", "未能导出正式文件：转换期间资料或检查结果已变化",
                             {"generation_id": a["id"], "ok": False, "blocked_by": changed})
                return result
            a = current
            if res.ok:
                exported = {"docx": name, "pdf": None, "hashes": {name: file_hash(copy)}}
                os.replace(copy, Path(out_dir) / name)
                if res.pdf_path:
                    pdf_name = Path(res.pdf_path).name
                    exported["pdf"] = pdf_name
                    exported["hashes"][pdf_name] = file_hash(res.pdf_path)
                    os.replace(res.pdf_path, Path(out_dir) / pdf_name)
                save_artifact(p, {**a, "exports": [*a.get("exports", []), exported]})
                result.update(ok=True, docx=name, pdf=exported["pdf"], notes=res.notes)
            else:
                result.update(blocked_by=res.blocked_by, blocked_count=len(res.blocked_by), notes=res.notes)
    pm.log_event(s, p.id, "exported", f"正式导出 {filename}：{'成功' if result['ok'] else '未能完成'}",
                 {"filename": filename, "generation_id": a["id"] if a else None,
                  "ok": result["ok"], "blocked_by": result["blocked_by"]})
    return result


def validate_download(s, p: Project, filename: str, out_dir: str) -> None:
    """草稿允许下载以人工核对；正式件下载必须仍满足当前门禁。"""
    for a in artifacts(p).values():
        for exported in a.get("exports", []):
            if filename in exported["hashes"]:
                reasons = blockers(s, p, a, out_dir)
                if file_hash(Path(out_dir) / filename) != exported["hashes"][filename]:
                    reasons.append("正式文件已被修改，请重新导出")
                if reasons:
                    raise WorkflowError("；".join(reasons))
                return
    if filename.startswith("正式_"):
        raise WorkflowError("正式文件缺少有效导出记录，请重新导出")


def relationship_source(p: Project, pkg_index: int, profile: str) -> str:
    return fingerprint({"trm": p.trm_confirmed or p.trm, "package": pkg_index,
                        "profile": profile, "deadline": p.deadline, "zip_path": p.zip_path})


@lru_cache(maxsize=16)
def _relationship_original(zip_path: str, mtime_ns: int, size: int, pkg_json: str) -> tuple[str, ...]:
    from jb_parser import package_files
    from jb_parser.trm import PackageTRM

    from .master import carve
    from .relationships import OPTION
    with tempfile.TemporaryDirectory(prefix="jb-relationship-") as folder:
        files = package_files(zip_path, PackageTRM.model_validate_json(pkg_json), workdir=folder)
        if not files.main_doc:
            return ()
        document = carve(files.main_doc, "commercial")
        if document is None:
            return ()
        return tuple(dict.fromkeys(p.text for p in document.paragraphs if OPTION.search(p.text)))


def relationship_state(p: Project, pkg_index: int, profile: str, preview: bool = False) -> dict:
    from .relationships import LABELS, source_options
    saved = (p.results or {}).get("relationship_confirmations", {}).get(
        material_key(pkg_index, profile))
    source = relationship_source(p, pkg_index, profile)
    stale = bool(saved and saved.get("source") != source)
    trm = TRM.model_validate(p.trm_confirmed or p.trm)
    options = source_options(trm)
    if preview and p.zip_path and Path(p.zip_path).is_file():
        try:
            stat = Path(p.zip_path).stat()
            options = list(_relationship_original(p.zip_path, stat.st_mtime_ns, stat.st_size,
                                                 trm.packages[pkg_index].model_dump_json()))
        except Exception:
            # 老项目不要求重新解析；原件无法读取时仅展示已有提取结果，生成仍有门禁。
            pass
    return {"confirmation": saved, "stale": stale, "source": source, "labels": LABELS,
            "options": options}


def relationship_snapshot(p: Project, pkg_index: int, profile: str):
    state = relationship_state(p, pkg_index, profile)
    return None if state["stale"] else state["confirmation"]


def save_relationship(p: Project, pkg_index: int, profile: str, data: dict, actor: str):
    from datetime import datetime, timezone

    from .relationships import RelationshipConfirmation
    data = dict(data)
    if data.pop("source", None) != relationship_source(p, pkg_index, profile):
        raise WorkflowError("招标要求已变化，请刷新后重新确认")
    confirmation = RelationshipConfirmation.model_validate(data).model_dump()
    if confirmation["status"] == "none":
        confirmation["people"] = []
    confirmation.update(source=relationship_source(p, pkg_index, profile),
                        confirmed_by=actor, confirmed_at=datetime.now(timezone.utc).isoformat())
    saved = dict((p.results or {}).get("relationship_confirmations", {}))
    saved[material_key(pkg_index, profile)] = confirmation
    pm.set_result(p, "relationship_confirmations", saved)
    return confirmation
