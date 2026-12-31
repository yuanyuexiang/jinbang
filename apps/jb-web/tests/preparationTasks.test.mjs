import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/components/preparationTasks.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { assignAgentAsOther, automaticFinancialIds, bidPersonnel, memberTier, personLabel, preparationTasks, nextPreparationTask, sameMaterials } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

const checklist = (tasks, confirmations) => preparationTasks({
  tasks, readiness: { confirmations: confirmations.map(task => ({ task })) },
})
const ids = tasks => tasks.map(t => t.id)

test('人员角色以本包任命为准，只兼容明确的历史负责人称谓', () => {
  assert.equal(memberTier({ tier: '项目负责人', role: '项目主管' }), '项目负责人')
  assert.equal(memberTier({ role: '项目经理' }), '项目负责人')
  assert.equal(memberTier({ role: '项目负责人' }), '项目负责人')
  assert.equal(memberTier({ role: '技术负责人' }), '其他主要人员')
})

test('同名人员的显示标签按档案区分，不展示身份证、电话', () => {
  const a = { id: 'person-012345', name: '同名', department: '工程部', position: '主管', major: '通信', id_no: '个人证号', phone: '私人号码' }
  const b = { ...a, id: 'person-123456' }
  assert.equal(personLabel(a, [a]), '同名 · 工程部 · 主管 · 通信')
  assert.equal(personLabel(a, [a, b]), '同名 · 工程部 · 主管 · 通信 · 012345')
  assert.notEqual(personLabel(a, [a, b]), personLabel(b, [a, b]))
})

const confirmed = data => ({ stale: false, confirmation: { data } })
const people = [
  { id: 'first', name: '张工', status: 'approved' },
  { id: 'second', name: '张工', status: 'approved', position: '主管', available: true },
  { id: 'draft', name: '待审', status: 'draft' },
  { id: 'blank', name: '  ', status: 'approved' },
  { id: '', name: '无档案编号', status: 'approved' },
]
const signed = confirmed({ mode: 'agent', person_id: 'second' })
const lead = { person_id: 'first', tier: '项目负责人', role: '项目经理', available: true }
const other = { person_id: 'second', tier: '其他主要人员', role: '技术负责人', available: true }
const selected = confirmed({ members: [lead, other] })
const personnel = facts => bidPersonnel({ profile: { personnel: people }, facts })

test('授权和技术团队共用本企业已审核人员，先授权可复用原档案且不代填岗位与可投入状态', () => {
  const { agent, names, teamOptions, agentOptions } = personnel({ authorization: signed })
  assert.equal(agent.id, 'second')
  assert.notEqual(names.get('first'), names.get('second'))
  assert.deepEqual(teamOptions.map(x => x.value), ['first', 'second'])
  assert.deepEqual(agentOptions.map(x => x.value), ['first', 'second'])
  assert.doesNotMatch(teamOptions[0].label, /授权委托人/)
  assert.match(teamOptions[1].label, /授权委托人/)
  const members = assignAgentAsOther([lead], agent)
  assert.deepEqual(members, [lead, { person_id: 'second', tier: '其他主要人员' }])
  assert.equal(assignAgentAsOther(members, agent), undefined)
  assert.equal(assignAgentAsOther([lead], people[0]), undefined)
  const vacant = { tier: '其他主要人员', role: '技术负责人', available: true }
  assert.deepEqual(assignAgentAsOther([lead, vacant], agent), [lead, { ...other, available: undefined }])
  assert.equal(vacant.available, true)
})

test('先选技术团队后仍可授权给任一成员，同名人员按 ID 区分；过期、法人或无效授权不提示兼任', () => {
  const { agentOptions, tiers } = personnel({ team: selected })
  assert.deepEqual(agentOptions.map(x => x.value), ['first', 'second'])
  assert.ok(agentOptions.every(x => !x.disabled))
  assert.match(agentOptions[0].label, /项目负责人/)
  assert.match(agentOptions[1].label, /其他主要人员/)
  assert.equal(tiers.get('second'), '其他主要人员')
  assert.equal(personnel({ team: { ...selected, stale: true } }).tiers.size, 0)
  for (const authorization of [undefined, { ...signed, stale: true }, confirmed({ mode: 'legal' }),
    ...['foreign', 'draft', 'blank'].map(person_id => confirmed({ mode: 'agent', person_id }))]) {
    const { agent, teamOptions } = personnel({ authorization })
    assert.equal(agent, undefined)
    assert.ok(teamOptions.every(x => !x.label.includes('授权委托人')))
    assert.equal(assignAgentAsOther([], agent), undefined)
  }
})

test('生成前确认以服务端顺序为准，其他资料、选填项和旧文件问题不会混入', () => {
  const groups = checklist([
    { id: 'system', required: true },
    { id: 'other', required: true },
    { id: 'registration', required: true },
    { id: 'relationship', required: true },
    { id: 'commercial', required: true },
    { id: 'team', required: true, complete: true },
    { id: 'statistics' },
  ], ['commercial', 'relationship', 'commercial'])
  assert.deepEqual(ids(groups.confirmations), ['commercial', 'relationship'])
  assert.deepEqual(ids(groups.pending), ['commercial', 'relationship', 'registration'])
  assert.deepEqual(ids(groups.review), ['registration'])
  assert.deepEqual(ids(groups.completed), ['team'])
  assert.deepEqual(ids(groups.optional), ['statistics'])
  assert.deepEqual(ids(groups.history), ['system', 'other'])
})

test('保存后按最新清单定位下一项，允许部分保存，不重复打开当前项', () => {
  const groups = checklist([
    { id: 'registration', required: true },
    { id: 'commercial' },
    { id: 'team', required: true, complete: true },
  ], ['commercial'])
  assert.equal(nextPreparationTask(groups.pending, 'registration').id, 'commercial')
  assert.equal(nextPreparationTask(groups.pending, 'commercial').id, 'registration')
  assert.equal(nextPreparationTask(groups.review, 'registration'), undefined)
  assert.equal(nextPreparationTask([], 'registration'), undefined)
})

test('自动选择兼容缺省和 null，显式清空、顺序变化或其他类别被更新均可区分', () => {
  assert.equal(sameMaterials({}, { financials: null }), true)
  assert.equal(sameMaterials({ certificates: [] }, { certificates: null }), false)
  assert.equal(sameMaterials({}, { certificates: [] }), false)
  assert.equal(sameMaterials({ certificates: [] }, { certificates: [] }), true)
  assert.equal(sameMaterials({ products: ['a', 'b'] }, { products: ['b', 'a'] }), false)
  assert.equal(sameMaterials({ personnel: ['k'], financials: ['f'] }, { financials: ['f'], personnel: ['k'] }), true)
  assert.equal(sameMaterials({ personnel: ['k'] }, {}), false)
})

test('自动选材只显示指定年度的已审核独立审计报告，未指定时才取最近三个', () => {
  const reports = Object.freeze([
    ...['2023年', '2024', '2022', '2025'].map(year => ({ id: year, year, status: 'approved', report_kind: 'independent' })),
    { id: 'pending', year: '2026', status: 'pending', report_kind: 'independent' },
    { id: 'comparison', year: '2025', status: 'approved', report_kind: 'comparative' },
  ])
  assert.deepEqual(automaticFinancialIds(reports, [2022, 2023]), ['2023年', '2022'])
  assert.deepEqual(automaticFinancialIds(reports, [2026]), [])
  assert.deepEqual(automaticFinancialIds(reports, []), ['2025', '2024', '2023年'])
})
