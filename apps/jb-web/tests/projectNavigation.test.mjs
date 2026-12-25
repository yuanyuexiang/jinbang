import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../src/projectNavigation.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } }).outputText
const { preparationAction, reviewAction, projectSteps, nextProjectAction, projectUrl, packageIndex, packageAction, workbenchControls, taskActive, taskFinished, projectView, projectReturnTo } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
const base = { id: 'one', status: 'parsed', confirmed: false, outcome: '', results: {} }

test('primary action follows actual results instead of the furthest historical stage', () => {
  assert.equal(nextProjectAction({ ...base, stage: 'reviewed' }).route, 'trm')
  assert.equal(nextProjectAction({ ...base, confirmed: true }).route, 'workbench')
  assert.equal(nextProjectAction({ ...base, status: 'parsing' }).route, '')
  assert.equal(nextProjectAction({ ...base, outcome: 'won' }).route, '')
})

test('another package or company cannot supply the selected package progress', () => {
  const project = { ...base, confirmed: true, results: { qualify: { profile: '甲' }, generate: { A: { profile: '甲' } } } }
  assert.equal(nextProjectAction(project, { resultKey: 'A', profile: '甲' }).view, 'review')
  assert.equal(nextProjectAction(project, { resultKey: 'B', profile: '甲' }).view, 'prepare')
  assert.equal(nextProjectAction(project, { resultKey: 'A', profile: '乙' }).view, 'prepare')
})

test('navigation preserves encoded company, package and review location', () => {
  const url = new URL(projectUrl('one', 'workbench', { profile: '甲&乙 公司', pkgIndex: 2 }, 'review'), 'http://localhost')
  assert.equal(url.pathname, '/projects/one/workbench')
  assert.equal(url.searchParams.get('profile'), '甲&乙 公司')
  assert.equal(url.searchParams.get('pkg'), '2')
  assert.equal(url.searchParams.get('view'), 'review')
  for (const invalid of ['-1', 'NaN', '1.5', 'Infinity', '9']) assert.equal(packageIndex(invalid, 3), 0)
  assert.equal(packageIndex('2', 3), 2)
})

test('list defers review to the restored company and composite package key', () => {
  const project = { ...base, confirmed: true, results: { generate: {
    '0:A:包1': { profile: '甲' }, '1:B:包1': { profile: '乙' },
  } } }
  assert.equal(nextProjectAction(project).route, '')
  assert.equal(nextProjectAction(project, { resultKey: '0:A:包1' }).view, 'prepare')
  for (const [resultKey, profile, expected] of [
    ['0:A:包1', '甲', 'review'], ['0:A:包1', '乙', 'prepare'],
    ['1:B:包1', '乙', 'review'], ['1:B:包1', '甲', 'prepare'],
  ]) {
    const selection = { resultKey, profile }
    assert.equal(nextProjectAction(project, selection).view, expected)
    assert.deepEqual(packageAction(project, selection), nextProjectAction(project, selection))
  }
  assert.equal(packageAction({ ...project, confirmed: false }, { resultKey: '0:A:包1', profile: '甲' }).route, 'trm')
})

const flow = {
  profile: '甲', generation_id: 'g', generation: { files: ['商务.docx'], summary: {} },
  review: { generation_id: 'g', blocked: false }, blockers: [], can_review: true, can_export: true,
}

test('review and export follow separate server checks, including older responses', () => {
  const actions = changes => {
    const { canReview, canExport } = workbenchControls({ ...flow, ...changes }, '甲', false)
    return [canReview, canExport]
  }
  assert.deepEqual(actions({}), [true, true])
  assert.deepEqual(actions({ review: null }), [true, false])
  assert.deepEqual(actions({ review: { generation_id: 'previous' } }), [true, false])
  assert.deepEqual(actions({ review: { generation_id: 'g', blocked: true } }), [true, false])
  assert.deepEqual(actions({ review_stale: true, can_export: false }), [true, false])
  assert.deepEqual(actions({ can_review: false, can_export: false }), [false, false])
  assert.deepEqual(actions({ can_review: undefined, can_export: undefined, blockers: ['任意提示'] }), [true, false])
  assert.deepEqual(actions({ active_task_id: 't' }), [false, false])
  assert.deepEqual(actions({ stale: true }), [false, false])
  assert.equal(workbenchControls(flow, '甲', true).canExport, false)
})

test('another company and an unfinished version never provide review files', () => {
  for (const state of [
    workbenchControls(flow, '乙', false), workbenchControls(flow, undefined, false),
    workbenchControls({ ...flow, generation: { version: 2 } }, '甲', false),
    workbenchControls(undefined, '甲', false),
  ]) {
    assert.equal(state.generation, undefined)
    assert.equal(state.review, undefined)
    assert.equal(state.canReview, false)
    assert.equal(state.canExport, false)
  }
})

test('only terminal tasks stop polling and unknown views return to preparation', () => {
  for (const status of ['queued', 'running']) assert.equal(taskActive(status), true)
  for (const status of ['done', 'failed']) assert.equal(taskFinished(status), true)
  for (const status of ['queued', 'running', undefined]) assert.equal(taskFinished(status), false)
  assert.equal(projectView('generate'), 'generate')
  assert.equal(projectView('review'), 'review')
  for (const view of ['prepare', 'old', null]) assert.equal(projectView(view), 'prepare')
})

test('企业资料只保留有效投标回程，原样带回企业和包序号', () => {
  const route = projectUrl('one', 'workbench', { profile: '甲&乙 公司', pkgIndex: 1 }, 'prepare')
  assert.equal(projectReturnTo(route), route)
  assert.equal(projectReturnTo('/projects/abc123/qualify'), '/projects/abc123/qualify')
  for (const path of [null, '', '//host/projects/one/workbench', '/projects/one/trm',
    '/projects/one/workbench/../other', '/projects/one/workbench#other']) {
    assert.equal(projectReturnTo(path), null)
  }
})

test('步骤栏按所选企业和包展示实际记录，切到第三步不会自动完成前两步', () => {
  const packageA = { resultKey: 'a', profile: '甲' }
  const project = { ...base, confirmed: true, results: { generate: { a: { profile: '甲' } } } }
  const labels = (options, state) => projectSteps(project, { ...packageA, ...options }, state).map(step => step.status)
  assert.deepEqual(labels({}), ['已有确认版', '已有文件', '查看状态'])
  assert.deepEqual(labels({ resultKey: 'b' }), ['已有确认版', '待准备', '待生成'])
  assert.deepEqual(labels({ profile: '乙' }, flow), ['已有确认版', '待准备', '待生成'])
  assert.deepEqual(labels({}, flow), ['已有确认版', '已有文件', '可正式导出'])
  assert.deepEqual(labels({}, { ...flow, stale: true }), ['已有确认版', '需更新', '历史版本'])
  assert.equal(labels({}, { ...flow, review_stale: true })[2], '待重新检查')
  assert.equal(labels({}, { ...flow, next_action: 'confirm_trm' })[0], '待核对')
  assert.equal(projectSteps(project, packageA, flow, true)[2].status, '读取失败')
  assert.equal(projectSteps(base, packageA)[0].status, '待核对')
})

test('准备页分开处理采购缺项、选材失效、待确认事项和可生成状态', () => {
  const first = { task: 'team', title: '团队' }
  const state = { tasks: [{ id: 'team' }], readiness: { ready: true, blockers: [], confirmations: [] } }
  const action = (ready, values = {}, confirmed = true) => preparationAction(confirmed,
    { ...flow, preflight: [], ...values }, { ...state, readiness: { ...state.readiness, ...ready } })
  assert.equal(action({}, {}, false).kind, 'procurement')
  assert.equal(action({}, { next_action: 'confirm_trm' }).kind, 'procurement')
  assert.equal(action({}, { preflight: [{ blocking: true }] }).kind, 'procurement')
  assert.equal(action({ blockers: ['资料已删除'] }).kind, 'materials')
  assert.equal(action({ blockers: ['旧接口'] }, { preflight: undefined }).kind, 'procurement')
  assert.deepEqual(action({ confirmations: [{ task: 'unknown' }, first] }), { kind: 'confirm', target: first })
  assert.equal(action({ ready: false, confirmations: [{ task: 'unknown' }] }).target, undefined)
  assert.equal(action({}, { preflight: [{ blocking: false }] }).kind, 'generate')
})

test('检查页覆盖八种服务端建议，导出仍取决于同版检查、拟实施响应及所有限制', () => {
  function check(changes, expected) {
    const state = { ...flow, ...changes }
    const controls = workbenchControls(state, '甲', false)
    assert.equal(reviewAction(state, controls), expected)
    assert.equal(controls.canExport, expected === 'export')
  }
  check({ next_action: 'wait', active_task_id: 't' }, 'wait')
  check({ next_action: 'confirm_trm' }, 'confirm_trm')
  check({ next_action: 'prepare', stale: true }, 'prepare')
  check({ next_action: 'regenerate', stale: true }, 'regenerate')
  check({ next_action: 'review', review_stale: true }, 'review')
  check({ next_action: 'confirm_plans', plans: { count: 3, confirmed: null } }, 'confirm_plans')
  check({ next_action: 'resolve', blockers: ['待补充'] }, 'resolve')
  check({ next_action: 'export', plans: { count: 3, confirmed: { count: 3 } } }, 'export')
  check({ next_action: 'export', plans: { count: 3, confirmed: null } }, 'resolve')
  check({ next_action: 'export', issues: [{ code: 'review_blocked' }] }, 'resolve')
  check({ next_action: 'export', can_export: false }, 'resolve')
  check({ next_action: 'export', generation_id: null, review: { generation_id: null } }, 'resolve')
  check({ next_action: 'export', review: { generation_id: 'previous' } }, 'review')
  assert.equal(workbenchControls({ ...flow, review: { generation_id: 'previous' } }, '甲', false).review, undefined)
})

test('本包可以生成时同步更新步骤栏，待确认或没有就绪信息时不提前显示可生成', () => {
  const project = { ...base, confirmed: true }
  const selection = { profile: '甲', resultKey: 'a' }
  const state = { next_action: 'prepare', profile: null, generation: null, blockers: ['尚未生成'] }
  const pending = { tasks: [], readiness: { blockers: [], confirmations: [], ready: false } }
  const label = p => projectSteps(project, selection, state, false, p)[1].status
  assert.equal(label(), '待准备')
  assert.equal(label(pending), '待准备')
  assert.equal(label({ ...pending, readiness: { ...pending.readiness, ready: true } }), '可生成')
})
