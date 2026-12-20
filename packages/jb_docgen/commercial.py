"""本包声明、适用性及证明选择。不从企业档案推断本次承诺。"""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from jb_kb.expiry import _parse
from jb_kb.selection import select_profile
from pydantic import BaseModel, ConfigDict, Field

from .quote_response import quote_gaps, quote_items
from .techparams import FORBIDDEN

TAX = {"general": "一般纳税人证明", "small": "小规模纳税人证明", "preference": "税率优惠证明"}
PROOFS = {
    "registry_proof": "股权公示截图",
    "other_proof": "股权第三方截图",
    "change_proof": "更名证明",
}
EQUITY_PROOFS = {PROOFS["registry_proof"], PROOFS["other_proof"]}
SPECIAL = {*TAX.values(), *PROOFS.values(), "身份证明", "商务评分证明"}


class Commercial(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: str = Field(min_length=1, max_length=1000)
    business_deviation: str = ""
    technical_deviation: str = ""
    quote_basis_confirmed: bool = Field(default=False, strict=True)
    quote_responses: dict[str, str] = Field(default_factory=dict)
    same_bid: str = ""
    name_change: str = ""
    tax: Literal["", "general", "small", "preference"] = ""
    tripartite: Optional[bool] = None
    signed_on: str = ""
    omit_relation_table: bool = False
    reuse_cover: bool = False
    registry_proof: str = ""
    other_proof: str = ""
    tax_proof: str = ""
    change_proof: str = ""
    support: dict[str, list[str]] = Field(default_factory=dict)
    checked: list[str] = Field(default_factory=list)


def submission_status(item, generated):
    scope = " ".join([item.item, item.port, *item.channels])
    if "邮件" in scope:
        return "邮件提交，核对回执"
    if any(s in scope for s in ("网盘", "光盘", "线下")):
        return "核对补充递交方式"
    if "封面" in item.item:
        return "单独上传封面"
    if "在线填写" in scope or "工具内" in scope:
        return "工具内填报"
    if "价格" in item.section:
        return "核对工具填报与报价附件"
    return "系统已生成，待签章上传" if generated else "待准备上传文件"


def score_items(trm, pkg):
    name = pkg.scoring_ref.biz_template
    templates = [
        t
        for t in trm.scoring_templates
        if t.kind == "biz" and (t.name == name or (not name and not pkg.scoring_ref.indexed))
    ]
    if len(templates) != 1:
        return []
    template = templates[0]
    return [
        dict(item.model_dump(), key=f"item_{i}", source=template.source)
        for i, item in enumerate(template.items, 1)
    ]


def validity_issue(cert, deadline):
    if not deadline:
        return "缺响应截止日期"
    for key, label in [("valid_from", "生效或查询日期"), ("valid_until", "截止有效期")]:
        raw = getattr(cert, key)
        if not raw and (
            (
                key == "valid_from"
                and cert.cert_type not in EQUITY_PROOFS
                and cert.validity_kind != "point_in_time"
            )
            or (key == "valid_until" and cert.validity_kind != "dated")
        ):
            continue
        value = _parse(raw)
        if value is None:
            return f"请核实{label}"
        if key == "valid_from" and value > deadline:
            return f"{label}晚于响应截止日"
        if key == "valid_until" and value < deadline:
            return "响应截止日已过期"
    return ""


def validate_evidence(data, profile, selection, owned, trm, pkg):
    keys = {item["key"] for item in quote_items(pkg)}
    if set(data.get("quote_responses", {})) - keys or (data.get("quote_basis_confirmed") and not keys):
        raise ValueError("技术响应与当前物资清单不符，请刷新后重新核对")
    for item in quote_items(pkg):
        value = data.get("quote_responses", {}).get(item["key"], "").strip().rstrip("。.")
        if value in FORBIDDEN:
            raise ValueError(f"物资清单第{item['seq']}项请填写具体型号或技术参数")
    if data["signed_on"]:
        date.fromisoformat(data["signed_on"])
    selected = {c.id: c for c in select_profile(profile, selection).certificates if c.id}
    if any(key in data["checked"] and ids for key, ids in data["support"].items()):
        raise ValueError("已选择证明的评分项不能同时设为无需另附证明")
    if data["name_change"] == "无" and data["change_proof"]:
        raise ValueError("无更名与所选更名证明冲突，请核对证明抬头")
    choices = [(data[key], kind) for key, kind in PROOFS.items()]
    choices.append((data["tax_proof"], TAX.get(data["tax"])))
    valid_keys = {i["key"] for i in score_items(trm, pkg)}
    if (set(data["support"]) | set(data["checked"])) - valid_keys:
        raise ValueError("商务评分标准已改变，请重新匹配证明")
    for ids in data["support"].values():
        if any(not key for key in ids) or len(set(ids)) != len(ids):
            raise ValueError("评分证明不能为空或重复")
        choices.extend((i, "商务评分证明") for i in ids)
    for key, kind in choices:
        if not key:
            continue
        cert = selected.get(key)
        if (
            not cert
            or cert.cert_type != kind
            or not cert.attachments
            or set(cert.attachments) - owned
        ):
            raise ValueError(f"请选用本企业已审核、已选材且有附件的{kind or '对应身份纳税证明'}")
        problem = validity_issue(cert, _parse((trm.key_terms.bid_deadline or "")[:10]))
        if problem:
            raise ValueError(f"{cert.name}：{problem}")


def pending(formats, data, items, pkg=None):
    gaps = quote_gaps(pkg, data) if pkg else []
    for token, key, label in [
        ("商务偏差", "business_deviation", "商务偏差"),
        ("技术偏差", "technical_deviation", "技术偏差"),
        ("股权关系", "same_bid", "股东及自然人控股企业同标同包参投情况"),
        ("股权关系查询截图", "registry_proof", "股权公示截图及查询日期"),
        ("股权关系查询截图", "other_proof", "第三方股权截图及查询日期"),
        ("三方约定", "tripartite", "三方约定适用性"),
        ("企业名称变更", "name_change", "历史名称及证明抬头一致性"),
        ("小规模纳税人", "tax", "本包税务身份"),
    ]:
        if token in formats and data.get(key) in ("", None):
            gaps.append(label)
    if data.get("name_change") not in ("", None, "无") and not data.get("change_proof"):
        gaps.append("更名证明")
    if data.get("tax") in ("small", "preference") and not data.get("tax_proof"):
        gaps.append(TAX[data["tax"]])
    if "商务评分标准" in formats:
        if not items:
            gaps.append("适用的商务评分细则")
        for item in items:
            key = item["key"]
            if not data.get("support", {}).get(key) and key not in data.get("checked", []):
                gaps.append("商务评分核对：" + item["element"])
    return gaps


def deviation(ctx, kind):
    value = ctx.profile.bid_context.get("commercial", {}).get(kind + "_deviation")
    return ctx.need(value, ("商务" if kind == "business" else "技术") + "偏差核对")
