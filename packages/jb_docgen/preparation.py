"""缺项处理闭环：企业长期事实、标包确认与旧产出提示分离。"""
from __future__ import annotations

import json
import re
import tempfile
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile

from docx import Document
from docx.exceptions import InvalidXmlError
from docx.opc.exceptions import PackageNotFoundError
from jb_kb import attachments, repo
from jb_kb.models import CompanyProfile, bid_profile_data
from jb_kb.selection import approved_profile
from jb_parser.trm import TRM, PackageTRM
from jb_store import Task
from jb_store import projects as pm
from lxml.etree import XMLSyntaxError
from pydantic import BaseModel, ConfigDict, Field

from .commercial import Commercial, pending, score_items, validate_evidence
from .personnel_table import summary_columns, summary_preview
from .quote_response import quote_items
from .team import LEAD, Team, assignment_issues, tier_of

STATS = ('staff_total', 'staff_technical', 'senior_engineers', 'engineers',
         'assistant_engineers', 'technicians', 'staff_as_of', 'staff_source')
REGISTRATION = ('主管部门', '批准部门', '批准文号')
TITLES = {'commercial': '本包声明与证明', 'authorization': '本次授权', 'relationship': '国网人员关系确认',
          'team': '本次项目团队', 'statistics': '企业人员统计',
          'registration': '企业基本情况核对', 'performance': '历史业绩合同日期',
          'system': '系统引用与生成修复',
          'other': '其他原文或生成问题'}


class Authorization(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['legal', 'agent'] = 'agent'
    legal_attachments: list[str] = Field(default_factory=list)
    person_id: str = ''
    title: str = Field(default='', max_length=200)
    identity_attachments: list[str] = Field(default_factory=list)


def _key(index, company):
    return json.dumps([index, company], ensure_ascii=False)


def group_for(message: str) -> str:
    from .gaps import is_team_gap
    if any(w in message for w in ('数值需核实来源', '引用来源需核实', 'AI角色', 'AI 起草失败', '模型未配置')):
        return 'system'
    if any(w in message for w in ('人员关系', '关系说明')):
        return 'relationship'
    if any(w in message for w in ('偏差核对', '同标同包', '三方约定', '更名', '纳税人', '商务评分', '股权截图', '物资清单')):
        return 'commercial'
    if '被授权人' in message or '法定代表人' in message:
        return 'authorization'
    if any(w in message for w in ('员工总数', '技术人员数', '工程师人数', '统计日期')):
        return 'statistics'
    if any(w in message for w in ('股东', '出资', '主管部门', '批准部门', '批准文号', '基本情况表')):
        return 'registration'
    if any(w in message for w in ('签约日期', '历史业绩', '合同签订日期补充')):
        return 'performance'
    if is_team_gap(message):
        return 'team'
    return 'other'


def _basis(p, index, cp, kind, data):
    from .workflow import fingerprint, material_selection
    if kind == 'commercial':
        return fingerprint({'trm': p.trm_confirmed or p.trm, 'index': index,
                            'deadline': p.deadline, 'company': bid_profile_data(cp),
                            'selection': material_selection(p, index, cp.name).model_dump()})
    ids = ([data.get('person_id')] if kind == 'authorization'
           else [x['person_id'] for x in data.get('members', [])])
    records = {x.id: x.model_dump() for x in cp.personnel if x.id in ids}
    if kind == 'authorization':
        records['legal_files'] = [x.model_dump() for x in cp.personnel if x.name == cp.legal_person]
        records['legal'] = [cp.legal_person, cp.legal_person_title, cp.legal_person_id_no,
                            cp.legal_person_age, cp.legal_person_gender, cp.address,
                            [c.model_dump() for c in cp.certificates if c.cert_type == '身份证明']]
    return fingerprint({'trm': p.trm_confirmed or p.trm, 'index': index, 'company': cp.name,
                        'deadline': p.deadline, 'people': records, 'ids': ids})


def fact_state(p, index, cp):
    saved = (p.results or {}).get('bid_facts', {}).get(_key(index, cp.name), {})
    return {kind: {'confirmation': saved.get(kind),
                   'stale': bool(saved.get(kind) and (
                       (kind == 'team' and not saved[kind]['data'].get('members')) or
                       saved[kind]['basis'] != _basis(p, index, cp, kind, saved[kind]['data'])))}
            for kind in ('authorization', 'team', 'commercial')}


def apply_facts(p, index, cp):
    """只覆盖生成用副本，绝不将项目岗位和承诺写回企业人员主档。"""
    full = cp
    states = fact_state(p, index, full)
    result = cp.model_copy(deep=True)
    people = {x.id: x for x in full.personnel if x.status == 'approved'}
    context = {'deadline': p.deadline, 'commercial': {},
               'personnel_candidates': [x.drafting_data() for x in people.values()]}
    for kind, state in states.items():
        saved = state['confirmation']
        if not saved or state['stale']:
            if kind == 'authorization':
                result.authorized_rep = result.authorized_rep_title = ''
            continue
        data = saved['data']
        if kind == 'commercial':
            context[kind] = data
        elif kind == 'authorization' and data.get('mode') == 'legal':
            result.authorized_rep = result.authorized_rep_title = ''
            context[kind] = {'mode': 'legal', 'name': cp.legal_person,
                             'legal_attachments': data['legal_attachments'], 'attachments': []}
        elif kind == 'authorization':
            person = people.get(data['person_id'])
            if person:
                result.authorized_rep, result.authorized_rep_title = person.name, data['title']
                context[kind] = {'mode': 'agent', 'person_id': person.id,
                                 'legal_attachments': data.get('legal_attachments', []),
                                 'name': person.name, 'title': data['title'],
                                 'attachments': data.get('identity_attachments', [])}
        else:
            members = []
            for member in data['members']:
                person = people.get(member['person_id'])
                if person:
                    members.append({**member, 'tier': tier_of(member), 'name': person.name})
                    next(x for x in result.personnel if x.id == person.id).available = member['available']
            context[kind] = {**data, 'members': members}
            context['personnel_candidates'] = []  # 起草只使用本包已选团队，不混入其余候选
    result.bid_context = context
    return result


def ensure_idle(s, p):
    if pm.active_task_id(s, p.id, pm.DOCUMENT_TASKS):
        raise ValueError('解析或生成正在进行，请任务完成后再保存')


def save_facts(s, p, index, cp, kind, data, actor):
    if kind not in ('authorization', 'team', 'commercial'):
        raise ValueError('不支持的本次投标任务')
    ensure_idle(s, p)
    schema = {'authorization': Authorization, 'team': Team, 'commercial': Commercial}[kind]
    validated = schema.model_validate(data).model_dump()
    if kind == 'commercial':
        from .workflow import material_selection
        trm = TRM.model_validate(p.trm_confirmed or p.trm)
        if p.deadline:
            trm.key_terms.bid_deadline = p.deadline
        validate_evidence(validated, cp, material_selection(p, index, cp.name),
                          {a.id for a in attachments.list_attachments(s, cp.name)},
                          trm, trm.packages[index])
    if kind == 'authorization' and validated['mode'] == 'legal':
        if not cp.legal_person:
            raise ValueError('请先填写企业法定代表人')
        if validated['person_id'] or validated['title'] or validated['identity_attachments']:
            raise ValueError('本人响应不能同时指定代理人')
    elif kind == 'authorization' and not validated['title'].strip():
        raise ValueError('请填写被授权人职务')
    if kind == 'team':
        if sum(m['tier'] == LEAD for m in validated['members']) > 1:
            raise ValueError('本包只能选择一名项目负责人')
        validated['members'].sort(key=lambda m: m['tier'] != LEAD)
    people = {x.id: x for x in cp.personnel if x.status == 'approved' and x.id and x.name.strip()}
    ids = ([validated['person_id']] if validated.get('mode') == 'agent'
           else [x['person_id'] for x in validated.get('members', [])])
    if any(x not in people for x in ids):
        raise ValueError('请从当前企业人员库选择已审核且有姓名的人员')
    if kind == 'team' and len(ids) != len(set(ids)):
        raise ValueError('授权委托人可以兼任团队岗位，但同一人在项目团队中只能选择一次')
    if kind == 'authorization':
        person = people.get(validated['person_id'])
        legal = {a for c in cp.certificates if c.status == 'approved' and c.cert_type == '身份证明'
                 and c.name == cp.legal_person for a in c.attachments}
        legal.update(a for x in people.values() if x.name == cp.legal_person for a in x.attachments)
        owned = {a.id for a in attachments.list_attachments(s, cp.name)}
        if set(validated['legal_attachments']) - (legal & owned):
            raise ValueError('法人身份证明须属于本企业已审核的同名人员或同名身份证明')
        if any(key not in person.attachments or key not in owned for key in validated['identity_attachments']):
            raise ValueError('身份证明附件必须属于所选人员及本企业')
    if kind == 'team':
        if not validated['members']:
            raise ValueError('请先选择团队成员；空名单不能保存为已确认团队，也不能确认到岗承诺')
        if validated['arrival_commitment'] and any(not x['available'] for x in validated['members']):
            raise ValueError('仍有不可投入人员，不能确认全体到岗承诺')
        from .workflow import material_selection, save_selection
        selection = material_selection(p, index, cp.name).model_dump()
        selection['personnel'] = ids
        save_selection(p, index, cp, selection)
    all_facts = dict((p.results or {}).get('bid_facts', {}))
    key = _key(index, cp.name)
    all_facts[key] = {**all_facts.get(key, {}), kind: {
        'data': validated, 'basis': _basis(p, index, cp, kind, validated),
        'confirmed_by': actor, 'confirmed_at': datetime.now(timezone.utc).isoformat()}}
    pm.set_result(p, 'bid_facts', all_facts)


def validate_statistics(data):
    for key in STATS[:6]:
        value = data.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise ValueError('人数必须为非负整数，未知请留空')
    if any(data.get(key) is not None for key in STATS[:6]):
        try:
            date.fromisoformat(data.get('staff_as_of', ''))
        except ValueError:
            raise ValueError('填写人数时必须提供有效统计日期 YYYY-MM-DD') from None
        if not data.get('staff_source', '').strip():
            raise ValueError('请说明统计依据或口径')
    if (data.get('staff_total') is not None and data.get('staff_technical') is not None
            and data['staff_technical'] > data['staff_total']):
        raise ValueError('技术人员数不能大于员工总数')


def save_company_task(s, cp, kind, data):
    if kind == 'statistics':
        if set(data) - set(STATS):
            raise ValueError('包含非人员统计字段')
        combined = {k: data.get(k, getattr(cp, k)) for k in STATS}
        validate_statistics(combined)
        return repo.save_main(s, cp.name, combined)
    if kind == 'registration':
        if set(data) - {'registration', 'shareholders'}:
            raise ValueError('包含非登记股权字段')
        merged = CompanyProfile.model_validate({**cp.model_dump(), **data})
        if set(merged.registration) - set(REGISTRATION):
            raise ValueError('不支持的登记字段')
        for value in merged.registration.values():
            if value.not_applicable and (not value.reason.strip() or value.value.strip()):
                raise ValueError('不适用须填写理由，且不能同时填写适用值')
            if value.value.strip() and not value.source.strip():
                raise ValueError('登记信息须注明资料出处')
        if sum(x.ratio or 0 for x in merged.shareholders) > 100.001:
            raise ValueError('出资比例合计不能超过100%')
        for owner in merged.shareholders:
            if not owner.name.strip() or not owner.source.strip():
                raise ValueError('股东须填写名称与资料出处')
        return repo.save_main(s, cp.name, data)
    if kind == 'performance':
        item = next((x for x in cp.performances if x.id == data.get('id')), None)
        if item is None:
            raise ValueError('历史业绩不存在或不属于本企业')
        value = data.get('signed_date', '')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('请填写合同签署页证明的日期 YYYY-MM-DD；约略日期不能冒充准确签署日')
        date.fromisoformat(value)
        if not data.get('source', '').strip():
            raise ValueError('请注明合同名称、页码或其他日期证明依据')
        return repo.upsert_item(s, cp.name, 'performances', {
            **item.model_dump(), 'signed_date': value,
            'source': item.source + '\n签约日期核对：' + data['source']})
    raise ValueError('不支持的企业资料任务')


@lru_cache(maxsize=16)
def _requirements(path, mtime, size, package_json):
    from jb_agents.draft_context import requirement_sources
    from jb_parser import package_files
    package = PackageTRM.model_validate_json(package_json)
    with tempfile.TemporaryDirectory(prefix='jb-preparation-') as folder:
        files = package_files(path, package, workdir=folder)
        sources, _ = requirement_sources(TRM(), package, files.spec_docs)
        try:
            columns = summary_columns(files.main_doc)
        except (BadZipFile, PackageNotFoundError, InvalidXmlError, XMLSyntaxError,
                OSError, ValueError, KeyError, IndexError):
            columns = []  # 表头无法预览时仍须保留规范书中的岗位人数要求
        if package.uses_quote_spec:
            return sources, [], columns
        roles = []
        for spec_path in dict.fromkeys(files.spec_docs.values()):
            for table in Document(spec_path).tables:
                if not table.rows:
                    continue
                heads = [c.text.strip() for c in table.rows[0].cells]
                if '岗位名称' not in heads or '数量' not in heads:
                    continue
                for row in table.rows[1:]:
                    values = [c.text.strip() for c in row.cells]
                    role, number = values[heads.index('岗位名称')], values[heads.index('数量')]
                    if number.isdigit() and role:
                        roles.append({'role': role, 'count': int(number),
                                      'requirement': '；'.join(dict.fromkeys(values)),
                                      'source': Path(spec_path).name})
        return sources, roles, columns


def _package_requirements(p, index):
    trm = TRM.model_validate(p.trm_confirmed or p.trm)
    try:
        st = Path(p.zip_path).stat()
        return _requirements(p.zip_path, st.st_mtime_ns, st.st_size,
                             trm.packages[index].model_dump_json())
    except (OSError, ValueError, KeyError, BadZipFile):
        return {}, [], []


def requirements(p, index):
    return _package_requirements(p, index)[:2]


def state(s, p, index, cp):
    from .workflow import inputs, latest, material_selection, relationship_state
    trm, _, revision = inputs(s, p, cp.name, index)
    artifact = latest(p, index)
    task = s.get(Task, artifact['id']) if artifact and artifact['profile'] == cp.name else None
    result = task.result or {} if task else {}
    groups = {key: {'id': key, 'title': title, 'items': [], 'occurrences': 0}
              for key, title in TITLES.items()}
    for filename, messages in result.get('todos', {}).items():
        for message in messages:
            group = groups[group_for(message)]
            group['occurrences'] += 1
            if not any(x['message'] == message and x['file'] == filename for x in group['items']):
                group['items'].append({'message': message, 'file': filename})
            if group['id'] == 'registration' and any(w in message for w in ('助理工程师', '技术员')):
                groups['statistics']['items'].append({'message': '企业助理工程师和技术员人数', 'file': filename})
    sources, roles, columns = _package_requirements(p, index)
    for detail in result.get('gap_details', {}).get('team', []):
        groups['team']['items'].append({'message': detail['message'],
            'file': f"{result.get('summary', {}).get('technical', '技术文件')} · 原段落{detail['paragraph']}"})
    facts = fact_state(p, index, cp)
    approved = approved_profile(cp)
    selection = material_selection(p, index, cp.name)
    perfs = [x for x in approved.performances if not x.signed_date
             and (selection.performances is None or x.id in selection.performances)]
    relationship = relationship_state(p, index, cp.name)
    for key in ('authorization', 'team', 'commercial'):
        current = facts[key]
        valid = current['confirmation'] and not current['stale']
        groups[key]['complete'] = bool(valid)
        groups[key]['status'] = '已确认' if valid else '确认已失效' if current['stale'] else '待确认本包安排'
        groups[key]['current_notes'] = []
    team = facts['team']
    if team['confirmation'] and not team['confirmation']['data'].get('members'):
        groups['team']['current_notes'].append('原记录为空团队，已停止作为有效确认；请从已有人员中选择或让AI推荐')
    preview = summary_preview(columns, approved.personnel, p.deadline or
                              trm.key_terms.bid_deadline or trm.key_terms.bid_deadline_text)
    team_issues = assignment_issues(team) + team_blockers(p, index, cp)
    groups['team']['current_notes'] += team_issues
    if team_issues:
        groups['team']['complete'] = False
        groups['team']['status'] = '待完善团队安排'
    elif team['confirmation']:
        # 选人已完成，但原表仍有空值：准备清单留待核对，不将资料缺项作为未任命处理。
        names = {x.id: x.name for x in approved.personnel}
        for member in team['confirmation']['data']['members']:
            person_id = member['person_id']
            missing = [*preview['missing'].get(person_id, []),
                       *(label for key, label in preview['assignments'].items() if not member.get(key))]
            if missing:
                groups['team']['complete'] = False
                groups['team']['status'] = '已选人，汇总表待补充'
                groups['team']['current_notes'].append(
                    f"{names[person_id]}（{member['role']}）缺少：{'、'.join(missing)}")
    groups['team']['current_notes'].append(f'知识库有{len(approved.personnel)}名已审核候选；不代表已确认本包投入')
    groups['relationship']['status'] = ('已确认' if relationship['confirmation'] and not relationship['stale'] else '待本次确认')
    groups['relationship']['complete'] = bool(relationship['confirmation'] and not relationship['stale'])
    missing_stats = [key for key in STATS if getattr(cp, key) in (None, '')]
    groups['statistics']['status'] = '已录入，待核对口径' if not missing_stats else '统计字段待核对'
    missing_registration = [label for label in REGISTRATION if not cp.registration.get(label) or not (
        cp.registration[label].value or cp.registration[label].not_applicable and cp.registration[label].reason)]
    formats = '\n'.join(block.title + '\n' + '\n'.join(block.paragraphs) for block in trm.format_blocks)
    if '是否控股' in formats or '股权关系' in formats:
        missing_registration.extend(x.name + '的控股情况' for x in cp.shareholders if x.controlling is None)
    groups['registration']['status'] = '登记与股权待核对' if missing_registration or not cp.shareholders else '已录入，待原件核对'
    groups['registration']['current_notes'] = missing_registration + ([] if cp.shareholders else ['股东出资明细尚未录入'])
    groups['performance']['status'] = f'{len(perfs)}项历史合同日期待核对' if perfs else '所选业绩日期已录入'
    groups['performance']['current_notes'] = [x.project for x in perfs]
    groups['statistics']['complete'] = not missing_stats
    groups['registration']['complete'] = not missing_registration and bool(cp.shareholders)
    groups['performance']['complete'] = not perfs
    for key in ('statistics', 'registration', 'performance'):
        if groups[key]['complete']:
            groups[key]['status'] = '资料已齐备，可复用'
    groups['other']['status'] = '系统生成核查，不等同于缺少企业资料'
    groups['system']['status'] = '系统需重试或核查，不要求补交企业资料'
    from .readiness import readiness
    business_items = score_items(trm, trm.packages[index])
    registration_requirements = [
        {'title': block.title, 'text': '\n'.join(block.paragraphs)}
        for block in trm.format_blocks
        if any(word in block.title + '\n'.join(block.paragraphs)
               for word in (*REGISTRATION, '股东', '出资比例'))]
    active_suggestion = pm.active_task_id(s, p.id, ("suggest",))
    ready = readiness(p, index, cp)
    required = {item['task'] for item in ready['confirmations']}
    commercial = groups['commercial']
    commercial['current_notes'] = pending(formats, facts['commercial']['confirmation']['data']
        if commercial['complete'] else {}, business_items, trm.packages[index])
    if commercial['current_notes']:
        commercial['complete'] = False
        commercial['status'] = '待核对本包声明或证明' if not facts['commercial']['stale'] else '资料有变化，需重新确认'
    required.update(('authorization', 'team'))
    if relationship['options'] or '与国家电网公司系统人员关系说明' in formats:
        required.add('relationship')
    if re.search('员工总|技术人员数|人员统计|高级工程师|助理工程师', formats):
        required.add('statistics')
    if registration_requirements:
        required.add('registration')
    if any(q.performance_req for q in trm.packages[index].qualification):
        required.add('performance')
    for kind, group in groups.items():
        group['required'] = kind in required or bool(group['items'])
    return {'business_items': business_items, 'financial_years': trm.financial_years,
            'quote_items': quote_items(trm.packages[index]),
            'selected_certificates': selection.certificates, 'active_suggestion': active_suggestion,
            'registration_requirements': registration_requirements,
            'readiness': ready, 'revision': revision, 'profile': cp.model_dump(), 'facts': facts,
            'tasks': [v for k, v in groups.items() if k not in ('other', 'system') or v['items']],
            'generation_stale': bool(artifact and artifact['input_hash'] != revision),
            'generation_id': artifact['id'] if task else None,
            'attachments': [a.model_dump() for a in attachments.list_attachments(s, cp.name)],
            'missing_dates': [x.model_dump() for x in perfs],
            'roles': roles,
            'team_summary': preview,
            'team_requirements': [{'id': k, 'text': v} for k, v in sources.items()
                                  if k.startswith('req-spec') and any(w in v for w in
                                      ('人员', '岗位', '学历', '社保', '工作经验'))],
            'relationship': relationship}


def save(s, p, index, cp, kind, payload, actor):
    from .workflow import inputs
    ensure_idle(s, p)
    if payload.get('revision') != inputs(s, p, cp.name, index)[2]:
        raise ValueError('资料已被更新，请刷新任务后重新核对，避免覆盖他人的修改')
    data = payload.get('data', {})
    if kind in ('authorization', 'team', 'commercial'):
        save_facts(s, p, index, cp, kind, data, actor)
    else:
        save_company_task(s, cp, kind, data)
    pm.log_event(s, p.id, 'preparation', f'更新{TITLES.get(kind, kind)}，需重新生成并复查',
                 {'company': cp.name, 'pkg_index': index, 'kind': kind, 'actor': actor})


def team_blockers(p, index, cp):
    saved = fact_state(p, index, cp)['team']
    data = (saved['confirmation']['data'] if saved['confirmation'] and not saved['stale']
            else {'members': [], 'arrival_commitment': False})
    _, roles = requirements(p, index)
    issues = []
    for role in roles:
        count = sum(x['role'] == role['role'] and x['available'] for x in data['members'])
        if count < role['count']:
            issues.append(f"本包{role['role']}要求{role['count']}人，已确认可投入{count}人")
    if any(not x['available'] for x in data['members']):
        issues.append('项目团队中仍有暂不可投入人员，请调整本次名单')
    if (roles or data['members']) and not data['arrival_commitment']:
        issues.append('本包到岗承诺尚未确认')
    return issues



# 保留原导入路径，文档装配本身不依赖数据库。
from .preparation_document import (  # noqa: E402, F401
    append_authorization_document,
    append_team_document,
)
