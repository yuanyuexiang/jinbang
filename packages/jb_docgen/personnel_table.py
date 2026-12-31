"""技术册项目团队汇总表。只读原表头和本包已选人员，不按固定列号或候选顺序填表。"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from itertools import groupby
from typing import Optional

from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from jb_kb.models import Person

from . import master as M
from .placeholders import todo
from .team import roster

SUMMARY_TITLE = '表1 拟委任的主要人员汇总表'
DEFAULT_HEADERS = ['序号', '层级', '拟任岗位', '姓名', '职称', '专业', '学历', '资格证书名称', '证书编号']
_CAPTION = re.compile(r'人员(?:情况)?(?:汇总|一览|配置|配备|组成|安排)表|项目管理机构组成表|主要技术人员|项目团队情况')

# 精确匹配，避免把“身份证号”归为“资格证号”、把“专业年限”归为“专业”。
_ALIASES = {
    'seq': '序号 序',
    'tier': '层级 人员层级 人员类别 人员分类 人员类型 角色 项目角色 本项目角色',
    'role': ('职务 岗位 工种 专业岗位 岗位名称 职责岗位 项目岗位 项目职务 工作岗位 拟任岗位 拟任职务 拟任职 具体岗位 '
             '任职 任职岗位 担任职务 担任岗位 担任的职务 担任的岗位 拟担任职务 拟担任岗位 拟派岗位 拟派职务 '
             '拟委任职务 拟委任岗位 所任职务 拟任职务或岗位 职务/岗位 岗位/职务 拟任本项目职务 拟任本项目岗位'),
    'duties': '职责 岗位职责 职责分工 分工 项目分工 工作分工 主要职责 负责内容 工作内容 负责工作 主要工作 承担工作 承担的工作 承担的主要工作 拟承担的工作 拟承担工作 拟承担的主要工作',
    'period': '投入时间 投入期限 拟投入时间 到岗时间 驻场时间 服务时间 服务期限 在岗时间',
    'name': '姓名 人员姓名 姓名全称 成员姓名', 'gender': '性别', 'age': '年龄 周岁',
    'birth_date': '出生年月 出生日期 出生年月日', 'id_no': '身份证号 身份证号码 身份证件号 身份证件号码 公民身份号码 居民身份证号码 身份证编号',
    'employer': '工作单位 所在单位 任职单位 单位 单位名称 现工作单位',
    'department': '部门 所在部门 所属部门 任职部门',
    'position': '现任职务 现职务 现担任职务 单位职务 行政职务 现任岗位 在本单位职务 在本单位担任职务',
    'title': '职称 技术职称 专业职称 专业技术职称 专业技术职务 技术职务 现有职称',
    'position_title': '职务/职称 职称/职务 职务及职称 职称及职务 职称或职务 职务或职称 职务职称',
    'position_major': '现担任职务/专业 现任职务/专业 现任职务及专业 现担任职务及专业',
    'major_title': '专业及职称 专业/职称 专业和职称', 'title_and_major': '职称及专业 职称/专业 职称和专业',
    'title_level': '职称级别 职称等级 职称层次 技术职称等级',
    'title_major': '职称专业 职称证专业 技术职称专业',
    'title_number': '职称证书编号 职称证号 职称证书号 职称证编号',
    'title_issuer': '职称发证单位 职称评审机构', 'title_date': '职称取得时间 取得职称时间',
    'major': '专业 从事专业 现从事专业 技术专业 专业方向 专业名称 所从事专业 所属专业',
    'education': '学历 文化程度 最高学历 最后学历', 'degree': '学位 最高学位',
    'education_degree': '学历/学位 学历及学位 学历学位',
    'school': '毕业院校 毕业学校 毕业院校名称 毕业学校名称',
    'graduation_date': '毕业时间 毕业日期 毕业年月 毕业年份',
    'graduation_major': '毕业专业 所学专业 学历专业 毕业所学专业',
    'school_major': '毕业院校及专业 毕业学校及专业 毕业学校和专业 毕业院校及所学专业',
    'first_employment': '参加工作时间 参加工作年月 参加工作日期 首次参加工作时间',
    'working_years': '工作年限 总工作年限 工作年数 工作年限合计 工龄 工作年资',
    'relevant_experience_years': '相关工作年限 相关专业工作年限 专业工作年限 从事本专业年限 从事本专业工作年限 从业年限 从业时间 专业年限 相关经验年限 从事相关工作年限',
    'work_experience': '工作经历 主要工作经历 工作简历 主要经历 工作经验 主要资历 简历',
    'achievements': '业绩 主要业绩 个人业绩 类似项目业绩 主要项目业绩 项目经历 类似项目经历 主要工作业绩',
    'qualification_name': '证书名称 证件名称 资格名称 资格证书名称 资格证书 执业资格 职业资格 执业资格证书 职业资格证书 执业或职业资格证明 执业或职业资格证书 注册执业资格 资质名称',
    'qualification_level': '级别 等级 资格等级 资格级别 证书级别 证书等级 资质等级',
    'qualification_type': '资格证书类别 证书类别 证书类型 证书种类 资格类型 资格类别',
    'qualification_number': '证号 证书号 证书编号 证书号码 资格证号 资格证书号 资格证书编号 执业资格证号 执业资格证书编号 职业资格证书编号',
    'qualification_major': '资格专业 证书专业 执业专业 资格证书专业',
    'qualification_issuer': '颁发部门 发证单位 发证机构 发证机关 颁发机构 颁发单位',
    'qualification_issue_date': '发证日期 发证时间 颁发日期 取得时间 取证日期',
    'qualification_valid_until': '有效期至 有效期 证书有效期 有效期限 到期日期',
    'registration_number': '注册号 注册编号 注册证号 注册证书号 注册证书编号 注册执业证号',
    'registration_unit': '注册单位 注册执业单位 注册公司', 'registration_major': '注册专业 注册执业专业',
    'safety_certificate_number': '安全生产考核合格证书编号 安全生产考核合格证号 安全证号 安考证号',
    'credentials': '证件材料 证明材料 相关证件 证件 证书 持有证书',
    'social_insurance_unit': '社保缴纳单位 社保缴费单位 社保缴纳主体 养老保险缴纳单位',
    'pension_insurance': '养老保险 养老保险缴纳情况 养老保险缴纳证明 养老保险情况',
    'social_insurance_months': '社保缴纳月份 社保月份 缴费月份 社保缴费月份',
    'phone': '电话 联系电话 联系方式 手机 手机号 手机号码 移动电话 通讯电话',
    'address': '地址 通讯地址 通信地址 联系地址', 'email': '邮箱 电子邮箱 电子邮件 E-mail Email',
    'phone_address': '通讯电话和地址 联系电话及地址 通讯地址及电话 联系电话和地址 电话及地址',
    'remark': '备注 说明 其他说明', 'signature': '签字 签名 本人签字 本人签名 签章 个人签名 本人签章 盖章 签字盖章',
}
_FIELDS = {alias: key for key, aliases in _ALIASES.items() for alias in aliases.split()}


def _norm(text: str) -> str:
    return M.norm(unicodedata.normalize('NFKC', text)).strip(':')


def _field(path: list[str]) -> str:
    leaf = re.sub(r'\((?:年|岁|周岁|年限|如有|选填)\)$', '', path[-1])
    parent = ''.join(path[:-1])
    key = _FIELDS.get(leaf, '')
    if key == 'major' and re.search('毕业|学历|教育', parent):
        return 'graduation_major'
    if leaf == '单位' and '注册' in parent:
        return 'registration_unit'
    # 仅将通用证书子列交给父表头消歧。“姓名”始终指人员，不能按“名称”填成证书名。
    part = {'名称': 'name', '编号': 'number', '号码': 'number', '专业': 'major',
            '类别': 'type', '颁发时间': 'issue_date'}.get(leaf)
    if key.startswith('qualification_'):
        part = key.removeprefix('qualification_')
    if part and re.search('职称|资格|证书|注册|安考|安全生产考核|特种作业|作业证|上岗证', parent):
        if '特种作业' in parent or '作业证' in parent or '上岗证' in parent:
            return ''  # 专项证书按完整表头补录，不能借用其他证书的编号
        if '安考' in parent or '安全生产考核' in parent:
            return 'safety_certificate_number' if part == 'number' else ''
        if '职称' in parent:
            return {'name': 'title', 'issue_date': 'title_date', 'level': 'title_level',
                    'number': 'title_number', 'major': 'title_major', 'issuer': 'title_issuer'}.get(part, '')
        if '注册' in parent and '资格' not in parent:
            return 'registration_' + part if part in ('major', 'number') else ''
        if '资格' in parent or path[-2] in ('证书', '证书信息', '证书情况', '资质证书'):
            return 'qualification_' + part
        return ''
    short = re.sub(r'^(?:拟)?(?:在)?(?:本项目|本工程|本合同段|本标段|本包|本次项目)(?:中|的)?', '', leaf)
    return key or _FIELDS.get(short, '')


@dataclass(frozen=True)
class Column:
    label: str
    key: str


def _headers(table: Table, data_start: int) -> dict[int, Column]:
    paths: dict[int, list[str]] = {i: [] for i in M.cells_by_grid(table.rows[data_start])}
    for row in table.rows[:data_start]:
        cells = M.cells_by_grid(row, inherited=True)
        if len(cells) == 1 and next(iter(cells.values()))._tc.grid_span == len(table.columns):
            continue  # 整行表题不是父列
        for start, cell in cells.items():
            label = _norm(cell.text)
            for i in range(start, start + cell._tc.grid_span):
                if i in paths and label and label not in paths[i]:
                    paths[i].append(label)
    return {i: Column('/'.join(path) or f'第{i+1}列', _field(path) if path else '')
            for i, path in paths.items()}


def _data_rows(table: Table) -> list[int]:
    """只扩展连续空行/预设岗位行，不覆盖示例、注解、简历和受保护的原文。"""
    indices = []
    columns = {}
    for i, row in enumerate(table.rows):
        if not indices and i > 6:
            break
        if not i:
            continue
        if not indices:
            columns = _headers(table, i)
        cells = M.cells_by_grid(row, inherited=True)
        safe = (cells and set(cells) == set(columns) and not row._tr.xpath(
            './/w:tbl | .//w:bookmarkStart | .//w:commentRangeStart | ' + M._CELL_PROTECTED))
        if safe and row._tr.xpath('.//w:vMerge'):
            # 唯一允许跨人员合并的是层级列；证号、姓名等一人一格，不能继承上一人的值。
            safe = all(not cell._tc.vMerge or columns[i].key == 'tier' for i, cell in cells.items())
        if safe and all(not (text := _norm(cell.text)) or re.fullmatch(r'[_.…]+|\{\{[^{}]+\}\}', text)
                        or (columns[col].key == 'seq' and text.isdigit())
                        or (columns[col].key in ('role', 'tier') and len(text) <= 40
                            and not re.match(r'(?:注[:、.\d]|说明|填表说明|填写说明|合计|总计|示例|举例)', text))
                        for col, cell in cells.items()):
            indices.append(i)
        elif indices:
            break
    return indices


@dataclass
class Summary:
    table: Table
    indices: list[int]
    columns: dict[int, Column]


def _is_resume(table: Table) -> bool:
    # 简历是多行“标签 | 待填值”表。跨行表头也可能将姓名、参加工作时间分列在两行。
    names, details = set(), set()
    for i, row in enumerate(table.rows[:6]):
        cells = list(M.cells_by_grid(row, inherited=True).values())
        for label, value in zip(cells, cells[1:]):
            if not M.cell_has_slot(value) or label._tc.vMerge or value._tc.vMerge:
                continue
            key = _FIELDS.get(_norm(label.text))
            if key == 'name':
                names.add(i)
            if key in ('first_employment', 'education', 'working_years', 'school', 'graduation_date'):
                details.add(i)
    return any(i != j for i in names for j in details)


def find_resume(doc) -> Optional[Table]:
    return next((t for t in doc.tables if _is_resume(t)), None)


def find_summary(doc) -> Optional[Summary]:
    best, score = None, 0
    for table in doc.tables:
        head = M.norm(''.join(c.text for r in table.rows[:3] for c in M.cells_by_grid(r).values()))
        if not re.search('姓名|岗位|拟任|层级|现担任职务', head) or _is_resume(table):
            continue
        indices = _data_rows(table)
        if not indices:
            continue
        columns = _headers(table, indices[0])
        keys = {c.key for c in columns.values()}
        previous = table._tbl.getprevious()
        while previous is not None and previous.tag == qn('w:p'):
            caption = M.norm(Paragraph(previous, doc._body).text)
            if caption:
                break
            previous = previous.getprevious()
        else:
            caption = ''
        named = bool(_CAPTION.search(caption) or _CAPTION.search(head))
        if 'name' not in keys and not ('role' in keys and 'position_major' in keys):
            continue
        if not named and not keys.intersection({'tier', 'role', 'duties'}):
            continue
        rank = 1 + 4 * named + 2 * ('tier' in keys) + ('role' in keys)
        if rank > score:
            best, score = Summary(table, indices, columns), rank
    return best


def _day(value: str) -> Optional[date]:
    match = re.search(r'(\d{4})[-年/.](\d{1,2})[-月/.](\d{1,2})', value or '')
    try:
        return date(*map(int, match.groups())) if match else None
    except ValueError:
        return None


def deadline(ctx) -> Optional[date]:
    terms = ctx.trm.key_terms
    return _day(ctx.profile.bid_context.get('deadline') or terms.bid_deadline or terms.bid_deadline_text)


def dated_values(person: Person, target: Optional[date]) -> tuple[str, str]:
    age = years = ''
    if target:
        birthday = _day(person.birth_date)
        if person.age is not None and _day(person.age_as_of) == target:
            age = str(person.age)
        elif birthday and birthday <= target:
            age = str(target.year - birthday.year - ((target.month, target.day) < (birthday.month, birthday.day)))
        if person.working_years is not None and _day(person.working_years_as_of) == target:
            years = f'{person.working_years:g}年'
    return age, years


def _join(*parts: str) -> str:
    return ' / '.join(dict.fromkeys(v.strip() for v in parts if v.strip()))


_COMBINED = {
    'education_degree': ('education', 'degree'), 'school_major': ('school', 'graduation_major'),
    'position_title': ('position', 'title'), 'position_major': ('position', 'major'),
    'major_title': ('major', 'title'), 'title_and_major': ('title', 'major'),
    'phone_address': ('phone', 'address'),
}


def summary_row(columns: list[Column], person: Person, member: dict, number: int,
                target: Optional[date], missing: Optional[list[str]] = None) -> list[str]:
    age, years = dated_values(person, target)
    experiences = [_join(x.period, x.project, x.role) for x in person.project_experiences if x.project]
    values = {
        'seq': str(number), 'role': member.get('role', ''), 'tier': member.get('tier', ''),
        'duties': member.get('duties', ''), 'period': member.get('period', ''),
        'age': age, 'working_years': years,
        'relevant_experience_years': (f'{person.relevant_experience_years:g}年'
                                      if person.relevant_experience_years is not None else ''),
        'credentials': '、'.join(person.credentials),
        'social_insurance_months': '、'.join(person.social_insurance_months),
        'achievements': person.achievements or '；'.join(experiences),
    }
    extra = {_norm(k): v for k, v in person.summary_fields.items()}
    has_name = any(c.key == 'name' for c in columns)
    row = []
    for col in columns:
        key = col.key
        if key == 'signature':
            row.append('')
            continue
        if key in _COMBINED:
            parts = [getattr(person, field).strip() for field in _COMBINED[key]]
        else:
            value = values.get(key, getattr(person, key, '')) if key else extra.get(col.label, '')
            parts = [str(value).strip() if value is not None else '']
        optional = key == 'remark' or re.search(r'\((?:如有|选填)\)$', col.label)
        partial = key == 'position_title' and '或' in col.label and any(parts)
        if not all(parts) and not optional and not partial:
            if missing is not None:
                missing.append(col.label)
            gap = todo(f'{person.name} 本项目岗位' if key == 'role' else
                       f'人员汇总表 {person.name} · {col.label}')
            parts = [v or gap for v in parts]
        text = _join(*parts)
        if key == 'position_major' and not has_name:
            text = f'{person.name}（{text}）'
        row.append(text)
    return row


def summary_columns(master_path: Optional[str]) -> list[Column]:
    """准备页缓存轻量表头，不缓存客户原件或任何人员数据。"""
    if not master_path:
        return []
    doc = M.carve(master_path, 'technical')
    summary = find_summary(doc) if doc is not None else None
    return list(summary.columns.values()) if summary else []


def summary_preview(columns: list[Column], people: list[Person], cutoff: str) -> dict:
    """只提示缺少的原表列，不把本包才确定的分工、岗位当作人员库缺项。"""
    original = bool(columns)
    columns = columns or _default_columns()
    personal = [c for c in columns if c.key not in ('tier', 'role', 'duties', 'period')]
    assignments = {c.key: c.label for c in columns if c.key in ('duties', 'period')
                   and not re.search(r'\((?:如有|选填)\)$', c.label)}
    target = _day(cutoff)
    missing = {}
    for person in people if personal else []:
        labels: list[str] = []
        summary_row(personal, person, {}, 1, target, labels)
        if labels:
            missing[person.id] = labels
    return {'original': original, 'headers': [c.label for c in columns],
            'custom': [c.label for c in columns if not c.key],
            'assignments': assignments, 'missing': missing}


def _default_columns() -> list[Column]:
    return [Column(h, _field([h])) for h in DEFAULT_HEADERS]


def default_rows(ctx) -> list[list[str]]:
    columns = _default_columns()
    return [summary_row(columns, person, m, n, deadline(ctx))
            for n, (person, m) in enumerate(roster(ctx.profile), 1)]


def fill_summary(summary: Summary, ctx) -> tuple[list, list[str]]:
    people = roster(ctx.profile)
    table, indices, columns = summary.table, summary.indices, summary.columns
    prescribed = []
    for i in indices:
        cells = M.cells_by_grid(table.rows[i])
        for col, column in columns.items():
            if column.key == 'role':
                value = _norm(cells[col].text)
                if value and not re.fullmatch(r'[_.…]+|\{\{[^{}]+\}\}', value):
                    prescribed.append(value)
    uncovered = []
    if prescribed:
        # 采购文件预设的具体岗位优先；同岗多人按本包所选顺序，不能借用上一行的岗位。
        ordered = []
        for post in prescribed:
            match = next((i for i, (_, m) in enumerate(people) if _norm(m.get('role', '')) == post), None)
            if match is not None:
                ordered.append(people.pop(match))
            else:
                uncovered.append(post)
        people = ordered + people
    rows = [summary_row(list(columns.values()), person, member, i, deadline(ctx))
            for i, (person, member) in enumerate(people, 1)]
    if not people:
        return people, uncovered
    # 数据行的原始层级可能纵向合并。先还原网格，否则继续格会导致后续所有列左移。
    merged_tiers = set()
    for i in indices:
        for col, cell in M.cells_by_grid(table.rows[i], inherited=True).items():
            if cell._tc.vMerge and columns[col].key == 'tier':
                merged_tiers.add(col)
    for col in merged_tiers:
        for i in indices:
            row = table.rows[i]
            tc = row._tr.tc_at_grid_offset(col)
            tc.vMerge = None
    M.fill_rows(table, rows, indices=indices)
    for col in merged_tiers:
        for tier, members in groupby(enumerate(people, indices[0]), key=lambda item: item[1][1].get('tier')):
            positions = [i for i, _ in members]
            if tier and len(positions) > 1:
                for i in positions:
                    cell = M.cells_by_grid(table.rows[i])[col]
                    if i != positions[0]:
                        M.set_cell_text(cell, '')
                    cell._tc.vMerge = 'restart' if i == positions[0] else 'continue'
    return people, uncovered
