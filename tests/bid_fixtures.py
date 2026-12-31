"""为验证生成、审查、导出等下游流程明确建立合成任命；不跳过业务校验。"""
from jb_docgen.preparation import save_facts
from jb_kb import repo


def appoint_people(s, project, company, index=0):
    cp = repo.load_profile(s, company)
    people = {x.name: x for x in cp.personnel}
    for name in ('合成负责人', '合成组员', '合成代理人'):
        if name not in people:
            person = repo.upsert_item(s, company, 'personnel', {'name': name, 'title': '工程师'})
            cp.personnel.append(person)
            people[name] = person
    save_facts(s, project, index, cp, 'authorization', {
        'mode': 'agent', 'person_id': people['合成代理人'].id, 'title': '业务专员'}, 'admin')
    save_facts(s, project, index, cp, 'team', {'arrival_commitment': True, 'members': [
        {'person_id': people['合成负责人'].id, 'role': '项目负责人', 'available': True},
        {'person_id': people['合成组员'].id, 'role': '技术人员', 'available': True},
    ]}, 'admin')
