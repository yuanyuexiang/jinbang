"""生成前准备门禁；草稿可以缺少部分业务确认，但不能错包或跳过人员任命。"""
from __future__ import annotations

import re

from jb_agents.preflight import generation_issues
from jb_parser.trm import TRM

from .team import assignment_issues


def readiness(p, index, profile):
    from .preparation import fact_state, team_blockers
    from .workflow import relationship_state, selected_profile

    trm = TRM.model_validate(p.trm_confirmed or p.trm or {})
    if not 0 <= index < len(trm.packages):
        return {'blockers': ['请先选择本次投标的采购包'], 'confirmations': [], 'warnings': [], 'ready': False}
    pkg = trm.packages[index]
    issues = generation_issues(trm, pkg)
    blockers = [x['message'] for x in issues if x['blocking']]
    warnings = [x['message'] for x in issues if not x['blocking']]
    confirmations = []
    try:
        chosen = selected_profile(p, index, profile)
        for item in chosen.performances:
            if not item.signed_date:
                warnings.append(f'所选历史业绩《{item.project}》签约日期尚未录入，请核对本包是否要求')
    except ValueError as exc:
        blockers.append(str(exc))
    facts = fact_state(p, index, profile)
    formats = '\n'.join(x.title + '\n' + '\n'.join(x.paragraphs) for x in trm.format_blocks)
    authority = facts['authorization']
    if not authority['confirmation'] or authority['stale']:
        confirmations.append({'task': 'authorization', 'title': '本次授权',
                              'message': '请选择授权委托人（被授权人）并核对职务，或确认法定代表人本人响应'})
    elif re.search('授权委托书|授权书|委托代理人', formats):
        data = authority['confirmation']['data']
        if not data.get('legal_attachments') or (data.get('mode') != 'legal' and
                                               not data.get('identity_attachments')):
            warnings.append('本次授权尚未关联身份证明，生成稿中将保留缺项提示')
    assignments = assignment_issues(facts['team'])
    staffing_required = bool(assignments or not authority['confirmation'] or authority['stale'])
    team = assignments + team_blockers(p, index, profile)
    if team:
        confirmations.append({'task': 'team', 'title': '本次项目团队', 'message': '；'.join(team)})
    from .commercial import pending, score_items
    commercial = facts['commercial']
    data = (commercial['confirmation']['data']
            if commercial['confirmation'] and not commercial['stale'] else {})
    gaps = pending(formats, data, score_items(trm, pkg), pkg)
    if commercial['stale'] or gaps:
        message = '资料已变化，请重新核对' if commercial['stale'] else '请核对' + '、'.join(gaps[:4])
        confirmations.append({'task': 'commercial', 'title': '本包声明与证明', 'message': message})
    relationship = relationship_state(p, index, profile.name)
    if relationship['options'] or re.search('与国家电网公司系统人员关系说明', formats):
        if not relationship['confirmation'] or relationship['stale']:
            confirmations.append({'task': 'relationship', 'title': '国网人员关系确认',
                                  'message': '请确认本包适用的人员关系情况'})
    if not trm.format_blocks:
        warnings.append('未解析到完整投标格式，准备检查可能不完整；请核对原件，生成后仍需逐节审阅')
    return {'blockers': list(dict.fromkeys(blockers)), 'confirmations': confirmations,
            'staffing_required': staffing_required,
            'warnings': list(dict.fromkeys(warnings)), 'ready': not blockers and not confirmations}


def generation_error(prepared: dict, allow_incomplete: bool) -> str:
    if prepared['blockers']:
        return '请先完成招标核对：' + '；'.join(prepared['blockers'])
    if prepared['confirmations'] and (prepared['staffing_required'] or not allow_incomplete):
        reason = '；'.join(x['message'] for x in prepared['confirmations'])
        hint = ('。生成草稿也需先完成人员选择。' if prepared['staffing_required'] else
                '。如需提前查看，请明确选择“生成待完善草稿”。')
        return '请先完成投标准备：' + reason + hint
    return ''
