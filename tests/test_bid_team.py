"""人员库 → 本包任命 → Word 原表：用合成采购格式覆盖换列、合并表头、角色与版本隔离。"""
from io import BytesIO
from types import SimpleNamespace

import pytest
from docx import Document
from jb_agents.draft_review import semantic_issues
from jb_agents.writer import _facts_block
from jb_docgen import generate, preparation, workflow
from jb_docgen.builder import GenContext
from jb_docgen.master_builder import _fill_personnel
from jb_docgen.personnel_table import find_summary, summary_columns, summary_preview
from jb_kb import repo
from jb_kb.models import CompanyProfile, Person
from jb_parser.trm import TRM, PackageTRM, SpecDoc
from jb_store import Project, session


def _profile():
    return CompanyProfile(name='合成服务商', personnel=[
        Person(id='agent', name='签署员', position='业务代表'),
        Person(id='other', name='同名', title='工程师', position='研发主管', major='电力',
               phone='联系方式乙', qualification_number='资格乙', qualification_name='资格名称乙',
               qualification_level='二级', qualification_major='资格专业乙'),
        Person(id='lead', name='同名', title='高级工程师', position='总工', major='通信',
               birth_date='1995-01-02', working_years=10, working_years_as_of='2026-01-01',
               relevant_experience_years=0, qualification_name='资格名称甲', qualification_level='一级',
               qualification_number='资格甲', qualification_major='资格专业甲',
               qualification_issuer='发证机构甲', qualification_valid_until='2028-01-01',
               title_major='职称专业甲', title_number='职称甲', registration_number='注册甲',
               phone='联系方式甲', id_no='身份证甲', address='私有地址', email='私有邮箱',
               experience_source='内部依据', work_experience='个人履历',
               summary_fields={'作业范围': '自定义值', '姓名': '不能改名', '拟任职务': '不能改岗'}),
        Person(id='unused', name='未选人员'), Person(id='draft', name='待审核', status='draft')])


def _team():
    return {'members': [
        {'person_id': 'other', 'tier': '其他主要人员', 'role': '技术负责人', 'available': True},
        {'person_id': 'lead', 'tier': '项目负责人', 'role': '项目主管', 'available': True,
         'duties': '统筹实施', 'period': '全周期'},
    ], 'arrival_commitment': True}


def _ctx():
    cp = _profile()
    cp.bid_context = {'team': _team(), 'authorization': {'mode': 'agent', 'person_id': 'agent',
                                                       'name': '签署员', 'attachments': []},
                      'deadline': '2026-01-01 10:00'}
    return GenContext(TRM(), PackageTRM(), cp)


def _master(path):
    doc = Document()
    for paragraph in ('第五章 响应文件格式', '商务文件', '授权委托书', '技术文件', '（四）项目团队情况',
                      '表1 拟委任的主要人员汇总表'):
        doc.add_paragraph(paragraph)
    table = doc.add_table(rows=3, cols=13)
    for c, label in enumerate(['层级', '拟任职务', '姓名', '现任职务', '职称', '专\n业', '', '', '', '', '', '', '作业范围']):
        if label:
            table.cell(0, c).merge(table.cell(1, c)).text = label
    table.cell(0, 6).merge(table.cell(0, 11)).text = '执业或职业资格证明'
    for i, label in enumerate(['证书名称', '级别', '证号', '专业', '发证机关', '有效期至'], 6):
        table.cell(1, i).text = label
    doc.add_paragraph('注：以下为原格式说明。')
    doc.save(path)
    return path


def _cells(row):
    return [c.text for c in row.cells]


def test_two_level_headers_preview_and_final_word_match(tmp_path):
    ctx = _ctx()
    path = _master(tmp_path / 'template.docx')
    columns = summary_columns(path)
    preview = summary_preview(columns, ctx.profile.personnel, ctx.profile.bid_context['deadline'])
    assert preview['custom'] == ['作业范围']
    assert 'lead' not in preview['missing']
    assert preview['missing']['other'] == ['执业或职业资格证明/发证机关', '执业或职业资格证明/有效期至', '作业范围']
    result = generate(ctx.trm, ctx.pkg, ctx.profile, str(tmp_path), master_docx=str(path))
    assert result.mode['technical'] == 'master', result.notes
    doc = Document(result.technical_path)
    table, = [t for t in doc.tables if '拟任职务' in _cells(t.rows[0])]
    assert len(table.rows) == 4 and table.cell(0, 6)._tc is table.cell(0, 11)._tc
    assert _cells(table.rows[2]) == ['项目负责人', '项目主管', '同名', '总工', '高级工程师', '通信',
                                     '资格名称甲', '一级', '资格甲', '资格专业甲', '发证机构甲', '2028-01-01', '自定义值']
    assert _cells(table.rows[3])[:10] == ['其他主要人员', '技术负责人', '同名', '研发主管', '工程师', '电力',
                                         '资格名称乙', '二级', '资格乙', '资格专业乙']
    assert not any(x in doc.element.body.xml for x in ['签署员', '未选人员', '待审核', '内部依据', '身份证甲'])
    assert any('作业范围' in d['message'] for d in result.gap_details['team'])
    assert len(Document(path).tables[0].rows) == 3


def test_no_reassignment_or_exposure_in_plain_document(tmp_path):
    ctx = _ctx()
    result = generate(ctx.trm, ctx.pkg, ctx.profile, str(tmp_path))
    doc = Document(result.technical_path)
    assert '项目团队情况' in [p.text for p in doc.paragraphs]
    summary, = [t for t in doc.tables if '姓名' in _cells(t.rows[0])]
    assert [_cells(row)[:5] for row in summary.rows[1:]] == [
        ['1', '项目负责人', '项目主管', '同名', '高级工程师'],
        ['2', '其他主要人员', '技术负责人', '同名', '工程师']]
    assert '签署员' not in doc.element.body.xml and '未选人员' not in doc.element.body.xml
    context = ctx.profile.bid_context
    context.pop('team')
    doc = Document(generate(ctx.trm, ctx.pkg, ctx.profile, str(tmp_path)).technical_path)
    assert '同名' not in doc.element.body.xml and '签署员' not in doc.element.body.xml


def test_reordered_columns_dated_values_and_sources_not_interchangeable():
    doc = Document()
    doc.add_paragraph('项目团队情况')
    heads = ['序号', '姓名', '在本项目中担任职务', '专业技术职称', '参加工作时间', '工作年限（年）',
             '相关工作年限', '年龄（岁）', '身份证号码', '职称证书编号', '资格证书编号', '注册证号',
             '本项目分工', '投入时间', '工作经历', '联系电话', '职称专业', '资格证书专业', '本人签字', '备注']
    table = doc.add_table(rows=2, cols=len(heads))
    for cell, label in zip(table.rows[0].cells, heads):
        cell.text = label
    ctx = _ctx()
    preview = summary_preview(list(find_summary(doc).columns.values()), ctx.profile.personnel, '')
    assert preview['assignments'] == {'duties': '本项目分工', 'period': '投入时间'}
    assert '投入时间' not in preview['missing']['lead']
    _fill_personnel(doc, ctx)
    assert _cells(table.rows[1]) == ['1', '同名', '项目主管', '高级工程师', '【待补充：人员汇总表 同名 · 参加工作时间】',
                                    '10年', '0年', '30', '身份证甲', '职称甲', '资格甲', '注册甲',
                                    '统筹实施', '全周期', '个人履历', '联系方式甲', '职称专业甲', '资格专业甲', '', '']
    assert '内部依据' not in doc.element.body.xml
    facts = _facts_block(ctx.profile)[0]
    assert not any(v in facts for v in ('联系方式甲', '身份证甲', '私有地址', '私有邮箱', '自定义值'))


def test_prescribed_posts_repeat_and_do_not_consume_notes():
    doc = Document()
    doc.add_paragraph('表1 主要人员汇总表')
    t = doc.add_table(rows=5, cols=3)
    for row, values in zip(t.rows, [['岗位', '姓名', '专业'], ['技术负责人', '', ''], ['技术负责人', '', ''],
                                    ['项目主管', '', ''], ['注：按原件填写', '不可改', '']]):
        for cell, label in zip(row.cells, values):
            cell.text = label
    assert find_summary(doc).indices == [1, 2, 3]
    _fill_personnel(doc, _ctx())
    assert _cells(t.rows[1]) == ['技术负责人', '同名', '电力']
    assert _cells(t.rows[2]) == ['项目主管', '同名', '通信']
    assert _cells(t.rows[3]) == ['注：按原件填写', '不可改', '']
    assert '预设岗位尚未安排人员：技术负责人' in doc.element.body.xml


def test_certificate_numbers_and_majors_follow_the_parent_header():
    doc = Document()
    doc.add_paragraph('表1 拟委任的主要人员汇总表')
    table = doc.add_table(rows=3, cols=12)
    for col, (parent, leaf) in enumerate([
        ('人员资格', '姓名'), ('人员资格', '拟任职务'), ('职称证书', '名称'), ('职称证书', '编号'),
        ('执业资格', '证号'), ('注册证书', '编号'), ('注册证书', '单位'), ('安全生产考核', '编号'),
        ('特种作业证', '证号'), ('培训证书', '证书编号'), ('教育经历', '专业'), ('学历', '参加工作时间'),
    ]):
        table.cell(0, col).text, table.cell(1, col).text = parent, leaf
    ctx = _ctx()
    lead = next(x for x in ctx.profile.personnel if x.id == 'lead')
    lead.graduation_major, lead.first_employment = '所学专业甲', '2018-01'
    lead.registration_unit, lead.safety_certificate_number = '注册单位甲', '安考甲'
    lead.summary_fields.update({'特种作业证/证号': '特种甲', '培训证书/证书编号': '培训甲'})
    preview = summary_preview(list(find_summary(doc).columns.values()), [lead], '')
    assert preview['custom'] == ['特种作业证/证号', '培训证书/证书编号']
    assert not preview['missing']
    _fill_personnel(doc, ctx)
    assert _cells(table.rows[2]) == ['同名', '项目主管', '高级工程师', '职称甲', '资格甲', '注册甲',
                                     '注册单位甲', '安考甲', '特种甲', '培训甲', '所学专业甲', '2018-01']
    assert '资格乙' not in table.cell(3, 8).text and '待补充' in table.cell(3, 8).text


def test_combined_columns_preserve_partial_facts_without_substituting_title():
    doc = Document()
    doc.add_paragraph('主要人员汇总表')
    table = doc.add_table(rows=2, cols=5)
    for cell, label in zip(table.rows[0].cells, ['姓名', '岗位', '现担任职务/专业', '通讯电话和地址', '学历及学位']):
        cell.text = label
    ctx = _ctx()
    other = next(x for x in ctx.profile.personnel if x.id == 'other')
    other.position, other.education = '', '本科'
    preview = summary_preview(list(find_summary(doc).columns.values()), [other], '')
    assert preview['missing']['other'] == ['现担任职务/专业', '通讯电话和地址', '学历及学位']
    _fill_personnel(doc, ctx)
    position, contact, degree = _cells(table.rows[2])[2:]
    assert '电力' in position and '工程师' not in position
    assert '联系方式乙' in contact and '本科' in degree
    assert all('待补充' in c for c in [position, contact, degree])


@pytest.fixture()
def project(client, tmp_path):
    cp = _profile()
    with session() as s:
        repo.save_profile(s, cp.name, cp)
        trm = TRM(batch_name='演练采购', batch_no='DEMO', packages=[
            PackageTRM(sub_no=sn, pkg_no='包1', sub_name='服务',
                       spec_docs=[SpecDoc(source='合成正文', n_paragraphs=20)]) for sn in ('A', 'B')])
        p = Project(filename='演练.zip', zip_path='', trm=trm.model_dump(), trm_confirmed=trm.model_dump(),
                    status='confirmed')
        s.add(p)
        s.flush()
        folder = tmp_path / 'uploads' / p.id
        folder.mkdir(parents=True, exist_ok=True)
        p.zip_path = str(folder / '演练.zip')
        pid = p.id
    return f'/api/projects/{pid}', {'profile': cp.name, 'pkg_index': 0}


def _save(client, path, params, item, data):
    state = client.get(path + '/preparation', params=params).json()
    return client.put(path + '/preparation/' + item, params=params,
                      json={'data': data, 'revision': state['revision']})


def _generate_documents(client, path, q):
    response = client.post(path + '/generate', params={**q, 'with_draft': False})
    assert response.status_code == 202, response.text
    task = client.get('/api/tasks/' + response.json()['task_id']).json()
    assert task['status'] == 'done', task['message']

    def download(kind):
        name = next(name for name in task['result']['files'] if kind in name)
        return Document(BytesIO(client.get(path + '/files/' + name).content))

    return download('商务文件'), download('技术文件')


def test_fresh_packages_cannot_share_an_appointment_revision(client, project):
    path, first = project
    second = {**first, 'pkg_index': 1}  # 两个分标各有一个“包1”，均未保存过选材或人员。
    revision = client.get(path + '/preparation', params=first).json()['revision']
    payload = {'person_id': 'agent', 'title': '业务代表'}
    response = client.put(path + '/preparation/authorization', params=second,
                          json={'data': payload, 'revision': revision})
    assert response.status_code == 409
    state = client.get(path + '/preparation', params=second).json()
    assert state['revision'] != revision and not state['facts']['authorization']['confirmation']
    assert _save(client, path, second, 'authorization', payload).is_success


def test_staffing_gate_and_package_scoped_generation(client, project):
    path, q = project
    draft = {**q, 'with_draft': False, 'allow_incomplete': True}
    for args in (q, draft):
        r = client.post(path + '/generate', params=args)
        assert r.status_code == 409 and all(label in r.text for label in ('项目负责人', '其他主要人员', '授权委托人'))
    assert _save(client, path, q, 'authorization', {'person_id': 'agent', 'title': '业务代表'}).is_success
    lead = _team()['members'][1]
    assert _save(client, path, q, 'team', {'members': [lead], 'arrival_commitment': True}).is_success
    assert client.post(path + '/generate', params=draft).status_code == 409
    assert _save(client, path, q, 'team', _team()).is_success
    state = client.get(path + '/preparation', params=q).json()
    assert state['readiness']['ready'] and not state['readiness']['staffing_required']
    assert not state['team_summary']['original'] and '学历' in state['team_summary']['missing']['lead']
    team = next(t for t in state['tasks'] if t['id'] == 'team')
    assert not team['complete'] and '同名（项目主管）缺少：学历' in team['current_notes']
    assert client.get(path + '/materials', params=q).json()['selection']['personnel'] == ['lead', 'other']
    other = {**q, 'pkg_index': 1}
    assert not client.get(path + '/preparation', params=other).json()['readiness']['ready']
    com, doc = _generate_documents(client, path, q)
    assert '授权代表姓名：签署员' in com.element.body.xml and '职务：业务代表' in com.element.body.xml
    table, = [t for t in doc.tables if '拟任岗位' in _cells(t.rows[0])]
    assert [r.cells[4].text for r in table.rows[1:]] == ['高级工程师', '工程师']
    assert '签署员' not in doc.element.body.xml
    assert _save(client, path, other, 'authorization', {'person_id': 'lead', 'title': '总工'}).is_success
    assert _save(client, path, other, 'team', _team()).is_success
    assert not client.get(path + '/workflow', params=q).json()['stale']
    assert client.get(path + '/preparation', params=q).json()['revision'] == state['revision']
    assert client.delete('/api/profiles/合成服务商/personnel/lead').is_success
    state = client.get(path + '/preparation', params=q).json()
    assert state['facts']['team']['stale'] and state['readiness']['staffing_required']
    assert client.post(path + '/generate', params=draft).status_code == 409
    assert not state['readiness']['blockers']  # 应提示重选团队，而不是不可编辑的选材项


@pytest.mark.parametrize('order', [('authorization', 'team'), ('team', 'authorization')])
def test_agent_can_be_other_member_in_either_order_and_both_documents(client, project, order):
    path, q = project
    team = _team()
    team['members'][0]['person_id'] = 'agent'
    values = {'team': team, 'authorization': {'mode': 'agent', 'person_id': 'agent', 'title': '业务代表'}}
    for kind in order:
        assert _save(client, path, q, kind, values[kind]).is_success

    state = client.get(path + '/preparation', params=q).json()
    assert state['readiness']['ready']
    assert [p['id'] for p in state['profile']['personnel']].count('agent') == 1
    facts = state['facts']
    assert not facts['authorization']['stale'] and not facts['team']['stale']
    assert facts['authorization']['confirmation']['data']['person_id'] == 'agent'
    members = facts['team']['confirmation']['data']['members']
    assert [(m['person_id'], m['tier'], m['role']) for m in members] == [
        ('lead', '项目负责人', '项目主管'), ('agent', '其他主要人员', '技术负责人')]
    assert client.get(path + '/materials', params=q).json()['selection']['personnel'] == ['lead', 'agent']

    commercial, technical = _generate_documents(client, path, q)
    assert '授权代表姓名：签署员　职务：业务代表' in commercial.element.body.xml
    table, = [t for t in technical.tables if '拟任岗位' in _cells(t.rows[0])]
    assert [_cells(row)[:4] for row in table.rows[1:]] == [
        ['1', '项目负责人', '项目主管', '同名'], ['2', '其他主要人员', '技术负责人', '签署员']]

    # 只改变其中一个身份，不应连带删掉另一个身份。
    change = {'team': _team(), 'authorization': {'person_id': 'other', 'title': '研发主管'}}
    changed, unchanged = order
    assert _save(client, path, q, changed, change[changed]).is_success
    fresh = client.get(path + '/preparation', params=q).json()
    assert fresh['facts'][unchanged] == facts[unchanged]
    assert fresh['readiness']['ready']


@pytest.mark.parametrize('person_id', ['draft', 'foreign', ''])
def test_authorization_requires_an_approved_company_person(client, project, person_id):
    data = {'mode': 'agent', 'person_id': person_id, 'title': '业务代表'}
    response = _save(client, *project, 'authorization', data)
    assert response.status_code == 409 and '企业人员库' in response.text


def test_other_member_is_not_mistaken_for_the_lead_when_also_authorized():
    context = {'authorization': {'name': '乙工', 'person_id': 'other'}, 'team': {'members': [
        {'name': '甲工', **_team()['members'][1]}, {'name': '乙工', **_team()['members'][0]},
    ]}}
    assert not semantic_issues('甲工担任项目负责人，乙工担任技术负责人。', context)
    assert semantic_issues('乙工担任项目负责人，甲工担任技术负责人。', context)
    context['authorization'] = {'name': '甲工', 'person_id': 'lead'}
    assert not semantic_issues('甲工担任项目负责人，乙工担任技术负责人。', context)


def test_signatory_can_also_be_assigned_and_role_changes_invalidate_only_this_package(client, project):
    path, q = project
    assert _save(client, path, q, 'authorization', {'person_id': 'lead', 'title': '总工'}).is_success
    assert _save(client, path, q, 'team', _team()).is_success
    with session() as s:
        p = s.get(Project, path.rsplit('/', 1)[-1])
        _, cp, digest = workflow.inputs(s, p, q['profile'])
        selected = workflow.selected_profile(p, 0, cp)
        assert selected.bid_context['authorization']['person_id'] == 'lead'
        assert [v.id for v in selected.personnel] == ['lead', 'other']
        assert not cp.bid_context and not cp.authorized_rep
        workflow.save_qualification_report(p, cp.name, {'packages': [{}, {}]}, digest, True,
                                           workflow.qualification_bases(s, p, cp))
        assert not workflow.qualification_state(s, p, cp.name, 0)['stale']
    changed = _team()
    changed['members'][0]['role'] = '安全员'
    assert _save(client, path, q, 'team', changed).is_success
    with session() as s:
        p = s.get(Project, path.rsplit('/', 1)[-1])
        assert workflow.qualification_state(s, p, cp.name, 0)['stale']
        assert not workflow.qualification_state(s, p, cp.name, 1)['stale']


@pytest.mark.parametrize('invalid', [
    {'person_id': 'draft'}, {'person_id': 'lead'}, {'person_id': 'foreign'}, {'tier': '授权委托人'},
    {'role': '授权委托人'}, {'role': '    '}, {'tier': '项目负责人'}, {'role': '项目经理'},
])
def test_invalid_assignment_is_rejected(client, project, invalid):
    team = _team()
    team['members'][0].update(invalid)
    assert _save(client, *project, 'team', team).status_code == 409


def test_preparation_uses_original_summary_headers(client, project, tmp_path, monkeypatch):
    path, params = project
    master = _master(tmp_path / 'original.docx')
    with session() as s:
        project_row = s.get(Project, path.rsplit('/', 1)[-1])
        project_row.zip_path = str(master)
        assert workflow.inputs(s, project_row, params['profile'], 0)[1].personnel[2].id == 'lead'
    monkeypatch.setattr('jb_parser.package_files', lambda *a, **kw: SimpleNamespace(main_doc=master, spec_docs={}))
    data = client.get(path + '/preparation', params=params).json()['team_summary']
    assert '执业或职业资格证明/专业' in data['headers'] and data['custom'] == ['作业范围']
    assert 'lead' not in data['missing'] and '作业范围' in data['missing']['other']
    preparation._requirements.cache_clear()


def test_vertical_tier_merge_resized_when_more_people_are_chosen(tmp_path):
    doc = Document()
    doc.add_paragraph('表1 拟委任的主要人员汇总表')
    table = doc.add_table(rows=4, cols=4)
    for c, header in enumerate(['层级', '姓名', '职务', '职称']):
        table.cell(0, c).text = header
    table.cell(1, 0).text = '项目负责人'
    table.cell(2, 0).merge(table.cell(3, 0)).text = '其他主要人员'
    ctx = _ctx()
    for i in range(2):
        ctx.profile.personnel.append(Person(id=str(i), name=f'成员{i}', title='助理工程师'))
        ctx.profile.bid_context['team']['members'].append({'person_id': str(i), 'role': '现场实施'})
    _fill_personnel(doc, ctx)
    path = tmp_path / 'merged.docx'
    doc.save(path)
    result, = Document(path).tables
    assert len(result.rows) == 5
    assert result.cell(2, 0)._tc is result.cell(4, 0)._tc
    assert _cells(result.rows[4]) == ['其他主要人员', '成员1', '现场实施', '助理工程师']
    assert _cells(result.rows[1]) == ['项目负责人', '同名', '项目主管', '高级工程师']
