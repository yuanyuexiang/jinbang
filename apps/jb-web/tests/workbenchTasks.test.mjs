import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../src/pages/workbenchTasks.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } }).outputText
const { workbenchTasks, canEnterReview } = await import('data:text/javascript;base64,' + Buffer.from(compiled).toString('base64'))
const selection = { projectId: 'p1', profile: '企业甲', pkgIndex: 1, step: 'prepare', requestedId: null }
const done = { id: 'g1', project_id: 'p1', profile: '企业甲', pkg_index: 1, kind: 'generate', status: 'done', is_latest: true, version: 1 }
const failed = { ...done, id: 'g2', status: 'failed', is_latest: false, version: 2 }
const flow = { profile: '企业甲', generation_id: 'g1', generation: { version: 1 } }

test('同一项目其他采购包的任务会锁定生成，但不会冒充当前包结果', () => {
  const task = { ...done, id: 'g3', pkg_index: 0, status: 'running' }
  const other = { ...task, id: 'g4', project_id: 'p2' }
  const state = workbenchTasks([other, task], [], flow, selection)
  assert.equal(state.active, task)
  assert.equal(state.activeHere, false)
  assert.equal(state.result, undefined)
  assert.equal(workbenchTasks([task], [], flow, { ...selection, pkgIndex: 0 }).activeHere, true)
  assert.equal(workbenchTasks([other], [], flow, selection).active, undefined)
})

test('离开后可恢复当前版本的未读结果，旧链接与其他企业不进入当前文件', () => {
  assert.equal(workbenchTasks([done], [done], flow, selection).result, done)
  assert.equal(workbenchTasks([done], [], flow, selection).result, undefined)
  assert.equal(workbenchTasks([done], [done], flow, { ...selection, profile: '企业乙' }).result, undefined)
  const link = { ...selection, step: 'review', requestedId: 'g0' }
  assert.equal(workbenchTasks([done], [done], flow, link).otherVersion, true)
  assert.equal(workbenchTasks([done], [done], { ...flow, stale: true }, selection).result, undefined)
})

test('失败原因可从历史链接恢复，已有更新版本时不能对旧失败任务重试', () => {
  const link = { ...selection, step: 'generate', requestedId: 'g2' }
  assert.equal(workbenchTasks([failed, done], [failed], flow, selection).result, failed)
  assert.equal(workbenchTasks([failed, done], [], flow, link).canRetry, true)
  const newer = { ...flow, generation: { version: 3 } }
  assert.equal(workbenchTasks([failed], [failed], newer, selection).result, undefined)
  const history = workbenchTasks([failed], [], newer, link)
  assert.equal(history.result, failed)
  assert.equal(history.canRetry, false)
})

test('只有留在原发起页、服务端已加载对应生成结果才自动进入审阅', () => {
  assert.ok(canEnterReview('generate', 'g1', 'g1', done, 'g1'))
  assert.ok(!canEnterReview('prepare', 'g1', 'g1', done, 'g1'))
  assert.ok(!canEnterReview('generate', 'g1', undefined, done, 'g1'))
  assert.ok(!canEnterReview('generate', 'g1', 'g1', done, 'g0'))
  assert.ok(!canEnterReview('generate', 'g2', 'g2', failed, 'g1'))
})
