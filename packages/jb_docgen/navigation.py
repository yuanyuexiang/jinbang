"""投标文件导航：真实标题、书签、可点击目录与页码域。"""
from __future__ import annotations

import re

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from lxml import etree

_TOC = etree.XPath(
    './/w:instrText[contains(., "TOC ")] | .//w:fldSimple[contains(@w:instr, "TOC ")]',
    namespaces={'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'},
)


def _field(paragraph, instruction: str) -> None:
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), instruction)
    field.set(qn("w:dirty"), "true")
    paragraph._p.append(field)


def _toc_field(entries, scoped=False) -> None:
    """用原生 TOC 复杂域包裹缓存目录，WPS 可执行“更新整个目录”。"""
    run = OxmlElement('w:r')
    begin = OxmlElement('w:fldChar')
    begin.set(qn('w:fldCharType'), 'begin')
    begin.set(qn('w:dirty'), 'true')
    run.append(begin)
    instruction = OxmlElement('w:instrText')
    instruction.set(qn('xml:space'), 'preserve')
    instruction.text = (' TOC \\t "JBHeading1,1,JBHeading2,2,JBHeading3,3,JBHeading4,4" \\h \\z '
                        if scoped else ' TOC \\o "1-4" \\h \\z \\u ')
    code = OxmlElement('w:r')
    code.append(instruction)
    separator = OxmlElement('w:r')
    separate = OxmlElement('w:fldChar')
    separate.set(qn('w:fldCharType'), 'separate')
    separator.append(separate)
    first = entries[0]._p
    index = 1 if first.pPr is not None else 0
    for node in (run, code, separator):
        first.insert(index, node)
        index += 1
    end_run = OxmlElement('w:r')
    end = OxmlElement('w:fldChar')
    end.set(qn('w:fldCharType'), 'end')
    end_run.append(end)
    entries[-1]._p.append(end_run)


def _update_fields(doc) -> None:
    settings = doc.settings.element
    update = settings.find(qn('w:updateFields'))
    if update is None:
        update = OxmlElement('w:updateFields')
        settings.append(update)
    update.set(qn('w:val'), 'true')


def _font(target):
    target.font.name = '宋体'
    target.font.size = Pt(14)
    target.font.bold = True
    target.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'), '宋体')


def _styles(doc, scoped):
    for level in range(1, 5):
        for title in (f'TOC {level}', f'JBHeading{level}' if scoped else f'Heading {level}'):
            if title not in doc.styles:
                style = doc.styles.add_style(title, WD_STYLE_TYPE.PARAGRAPH)
                style.base_style = doc.styles['Normal']
            style = doc.styles[title]
            _font(style)
            style.paragraph_format.line_spacing = 1.5
            if title.startswith('TOC'):
                style.paragraph_format.left_indent = Pt((level - 1) * 14)
                style.paragraph_format.first_line_indent = 0
                ind = style.element.get_or_add_pPr().get_or_add_ind()
                ind.set(qn('w:leftChars'), str(100 * (level - 1)))


def _headings(doc, boundary):
    from .master import mark_heading, norm
    started = False
    attachment = None
    previous = ''
    for para in doc.paragraphs:
        if para._p is boundary._p:
            started = True
            continue
        if not started:
            continue
        start = para._p.xpath('./w:bookmarkStart[starts-with(@w:name,"jb_spec_")]/@w:id')
        if start:
            attachment = start[0]
        if attachment is not None:
            if attachment in para._p.xpath('./w:bookmarkEnd/@w:id'):
                attachment = None
            continue
        outline = para._p.xpath('./w:pPr/w:outlineLvl/@w:val')
        match = re.fullmatch(r'Heading ([1-4])', para.style.name)
        level = int(outline[0])+1 if outline else int(match[1]) if match else 0
        title = norm(para.text)
        if not title or level not in range(1, 5):
            continue
        if (title.startswith(('注：', '注:', '编制说明：', '填写说明：'))
                or re.fullmatch(r'(?:[二三]、)?(?:商务文件|技术文件)', title)):
            mark_heading(para, 10)
            continue
        core = re.sub(r'^(?:（[一二三四五六七八九十]+）|\d+(?:\.\d+)*[.．、]?)', '', title)
        core = re.split(r'（(?:如|若|响应文件中|扫描件|或事业单位|招标服务费)', core)[0]
        if core and core == previous and (level != 1 or not title.startswith('（')):
            mark_heading(para, 10)
            if para.style.name.startswith('Heading '):
                para.style = doc.styles['Normal']
            continue
        previous = core
        yield para, level


def add_navigation(path: str) -> bool:
    """封面分页后插入目录；保留已有目录，页码由 Word/转换器计算，绝不猜页码。"""
    doc = Document(path)
    boundary = next((p for p in doc.paragraphs
                     if p._p.xpath('.//w:br[@w:type="page"]')), None)
    if boundary is None:
        return False
    first_body = boundary._p.getnext()
    while first_body is not None and first_body.tag == qn('w:p') and not (
        _TOC(first_body) or ''.join(t.text or '' for t in first_body.iter(qn('w:t'))).strip()
    ):
        first_body = first_body.getnext()
    if first_body is None or _TOC(first_body):
        return False
    title = next((p for p in doc.paragraphs
                  if p._p is first_body and re.sub(r'\s+', '', p.text) == '目录'), None)
    if title is not None:
        # 仅升级系统旧目录；采购原件中的其他目录不擅自重建。
        entries = []
        following = title._p.getnext()
        while following is not None:
            if _TOC(following):
                return False
            if following.tag != qn('w:p') or not following.xpath(
                './/w:hyperlink[starts-with(@w:anchor,"jb_section_")]'
            ):
                break
            from docx.text.paragraph import Paragraph
            entries.append(Paragraph(following, doc._body))
            following = following.getnext()
        if entries:
            _toc_field(entries)
            _update_fields(doc)
            doc.save(path)
            return True
        return False
    body_start = next((p for p in doc.paragraphs if p._p is first_body), None)
    if body_start is None:
        return False
    headings = list(_headings(doc, boundary))
    # 原表中的普通数据格也可能继承大纲级别，WPS 更新 \u 时会将其收进目录。
    scoped = bool(doc.tables or doc.element.xpath('.//w:bookmarkStart[starts-with(@w:name,"jb_spec_")]'))
    if not headings:
        return False
    ids = [int(x) for x in doc.element.xpath('.//w:bookmarkStart/@w:id') if x.isdigit()]
    next_id = max(ids, default=0) + 1
    existing = set(doc.element.xpath('.//w:bookmarkStart/@w:name'))
    anchor = boundary._p

    def insert(text=""):
        nonlocal anchor
        from .master import insert_paragraph_after
        paragraph = insert_paragraph_after(doc, anchor, text)
        anchor = paragraph._p
        return paragraph

    title = insert("目录")
    title.runs[0].bold = True
    title.runs[0].font.size = Pt(16)
    entries = []
    _styles(doc, scoped)
    for paragraph, level in headings:
        if scoped:
            from .master import mark_heading
            paragraph.style = doc.styles[f'JBHeading{level}']
            mark_heading(paragraph, level)
        paragraph.paragraph_format.line_spacing = 1.5
        for heading_run in paragraph.runs:
            _font(heading_run)
        while f"jb_section_{next_id}" in existing:
            next_id += 1
        name = f"jb_section_{next_id}"
        start = OxmlElement("w:bookmarkStart")
        start.set(qn("w:id"), str(next_id))
        start.set(qn("w:name"), name)
        end = OxmlElement("w:bookmarkEnd")
        end.set(qn("w:id"), str(next_id))
        paragraph._p.insert(1 if paragraph._p.pPr is not None else 0, start)
        paragraph._p.append(end)
        next_id += 1
        entry = insert()
        entries.append(entry)
        entry.style = doc.styles[f'TOC {level}']
        entry.paragraph_format.left_indent = Pt((level - 1) * 14)
        entry.paragraph_format.first_line_indent = 0
        entry.paragraph_format.space_after = Pt(3)
        entry.paragraph_format.space_before = Pt(0)
        entry.paragraph_format.line_spacing = 1.5
        entry.paragraph_format.keep_with_next = False
        section = doc.sections[0]
        entry.paragraph_format.tab_stops.add_tab_stop(
            section.page_width - section.left_margin - section.right_margin,
            WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        link = OxmlElement("w:hyperlink")
        link.set(qn("w:anchor"), name)
        run = OxmlElement("w:r")
        text = OxmlElement("w:t")
        text.text = paragraph.text
        run.append(text)
        link.append(run)
        entry._p.append(link)
        entry.add_run("\t")
        _field(entry, f" PAGEREF {name} \\h ")
    # 将分页放在正文首段，避免分页专用空段落溢出后制造整张空白页。
    body_start.paragraph_format.page_break_before = True
    _toc_field(entries, scoped)
    _update_fields(doc)
    for level in range(1, 5):
        try:
            style = doc.styles[f"Heading {level}"]
        except KeyError:
            continue
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.keep_with_next = True
    # 沿用已有页脚；空页脚才补充页码。
    for section in doc.sections:
        footer = section.footer
        if not any(p.text.strip() or p._p.xpath('.//w:fldSimple | .//w:instrText | .//w:drawing')
                   for p in footer.paragraphs):
            _field(footer.paragraphs[0], " PAGE ")
    doc.save(path)
    return True
