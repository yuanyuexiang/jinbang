"""本包任命：负责人层级和采购原文中的岗位名称是两个不同的事实。"""
from __future__ import annotations

from typing import Literal

from jb_kb.models import CompanyProfile, Person
from pydantic import BaseModel, ConfigDict, Field, model_validator

LEAD = '项目负责人'
OTHER = '其他主要人员'
LEAD_POSTS = (LEAD, '项目经理')
SIGNATORY_POSTS = ('授权委托人', '被授权人', '授权代表', '委托代理人', '授权代理人')


def tier_of(member: dict) -> str:
    """旧记录仅有岗位；兼容明确的负责人称谓，不把技术负责人等当成项目负责人。"""
    return member.get('tier') or (LEAD if member.get('role') in LEAD_POSTS else OTHER)


class TeamMember(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    person_id: str = Field(min_length=1)
    tier: Literal['项目负责人', '其他主要人员'] = OTHER
    role: str = Field(min_length=1, max_length=200)
    duties: str = Field(default='', max_length=1000)
    period: str = Field(default='', max_length=200)
    available: bool  # 必须明确本包可投入状态，不从全局状态推断

    @model_validator(mode='after')
    def validate_post(self):
        if self.role in SIGNATORY_POSTS:
            raise ValueError('授权委托人请在本次授权中选择，不是技术团队岗位')
        if self.role in LEAD_POSTS:
            if 'tier' in self.model_fields_set and self.tier != LEAD:
                raise ValueError('项目负责人或项目经理的角色应为项目负责人')
            self.tier = LEAD
        return self


class Team(BaseModel):
    model_config = ConfigDict(extra='forbid')
    members: list[TeamMember] = Field(default_factory=list, max_length=300)
    arrival_commitment: bool = False


def assignment_issues(state: dict) -> list[str]:
    """允许分次保存名单，但不把未选人或授权岗位混入技术团队的版本交给生成任务。"""
    saved = state['confirmation']
    if state['stale']:
        return ['人员资料或采购要求已变化，请重新确认本包项目负责人和其他主要人员']
    members = [m for m in saved['data']['members'] if m['available']] if saved else []
    issues = []
    if sum(tier_of(m) == LEAD for m in members) != 1:
        issues.append('请选择 1 名项目负责人')
    if not any(tier_of(m) == OTHER for m in members):
        issues.append('请至少选择 1 名其他主要人员')
    if any(not m['role'].strip() or m['role'].strip() in SIGNATORY_POSTS for m in members):
        issues.append('请按采购文件填写拟任岗位，不能以签署授权代替技术岗位')
    return issues


def roster(profile: CompanyProfile) -> list[tuple[Person, dict]]:
    """项目只用已任命人员。没有本包上下文时兼容离线调用方传入的已选名单。"""
    context = profile.bid_context
    people = {p.id: p for p in profile.personnel if p.status == 'approved' and p.id}
    if 'team' in context or 'personnel_candidates' in context or 'authorization' in context:
        members = context.get('team', {}).get('members', [])
        ordered = sorted(members, key=lambda m: tier_of(m) != LEAD)
        return [(people[m['person_id']], {**m, 'tier': tier_of(m)}) for m in ordered
                if m.get('person_id') in people and m.get('available') is not False
                and m.get('role') not in SIGNATORY_POSTS]
    saved = context.get('reference_assignments', {})
    return [(p, saved.get(p.id, {})) for p in profile.personnel if p.status == 'approved']
