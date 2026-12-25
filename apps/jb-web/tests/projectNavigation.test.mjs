import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../src/projectNavigation.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } }).outputText
const { nextProjectAction, projectUrl, packageIndex, packageAction, workbenchControls, taskActive, taskFinished, projectView, projectReturnTo } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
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
