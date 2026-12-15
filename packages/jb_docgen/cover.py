"""仅在本包明确同意共用版式且原件结构可验证时套用开标封面。"""

from __future__ import annotations

from copy import deepcopy

from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from . import master as M


def shared(doc, master_path, ctx, kind):
    k, t, pkg = ctx.profile, ctx.trm, ctx.pkg
    if not k.bid_context.get("commercial", {}).get("reuse_cover"):
        return False
    source = Document(master_path)
    body = list(source.element.body)
    texts = [
        M.norm(Paragraph(n, source._body).text or "") if n.tag == qn("w:p") else "" for n in body
    ]
    candidates = [
        i
        for i, title in enumerate(texts)
        if title == "开标文件" and any(s.startswith("分标编号-包号：") for s in texts[i : i + 12])
    ]
    if len(candidates) != 1:
        return False
    i = candidates[0]
    first = next((n for n in range(i - 1, max(-1, i - 8), -1) if texts[n]), None)
    end = next(
        (n for n in range(i + 1, min(i + 24, len(body))) if texts[n].startswith("联系方式：")), None
    )
    if first is None or end is None or not t.batch_name or texts[first] != M.norm(t.batch_name):
        return False
    section = body[first : end + 1]
    if any(
        n.tag != qn("w:p")
        or n.xpath(
            ".//w:drawing | .//w:pict | .//w:sectPr | .//w:fldChar | .//w:hyperlink | .//w:object"
        )
        for n in section
    ):
        return False
    details = {
        "项目单位": pkg.project_unit,
        "采购编号": t.batch_no,
        "分标编号-包号": f"{pkg.sub_no}-{pkg.pkg_no}" if pkg.sub_no and pkg.pkg_no else "",
        "分标名称-包号": f"{pkg.sub_name}-{pkg.pkg_no}" if pkg.sub_name and pkg.pkg_no else "",
        "项目名称": pkg.project_name,
        "响应供应商": k.name,
        "联系人": k.contact,
        "联系方式": k.phone,
    }
    if not all(
        any(s.startswith(label + "：") for s in texts[first : end + 1]) for label in details
    ):
        return False
    start = doc.element.body[0]
    for n in section:
        node = deepcopy(n)
        for highlight in node.xpath(".//w:highlight"):
            highlight.getparent().remove(highlight)
        for mark in node.xpath(".//w:bookmarkStart|.//w:bookmarkEnd|.//w:commentReference"):
            mark.getparent().remove(mark)
        p = Paragraph(node, doc._body)
        M.mark_heading(p, 10)
        label = M.norm(p.text).split("：", 1)[0]
        if label in details or label == "开标文件":
            value = kind if label == "开标文件" else label + "：" + ctx.need(details[label], label)
            if label == "响应供应商":
                value += "（盖单位公章）"
            if p.runs:
                p.runs[0].text = value
                for run in p.runs[1:]:
                    run.clear()
            else:
                p.add_run(value)
        start.addprevious(node)
    p.add_run().add_break(WD_BREAK.PAGE)
    return True
