import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

function moduleUrl(name) {
  const code = readFileSync(new URL('../src/' + name + '.ts', import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(code, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
  })
  const source = outputText.replace(/from ['"]\.\/projectNavigation['"]/g, () => "from '" + moduleUrl('projectNavigation') + "'")
  return 'data:text/javascript;base64,' + Buffer.from(source).toString('base64')
}
const { documentTaskUrl, documentTaskAction, documentTaskPercent, documentTaskElapsed, newlyFinished } = await import(moduleUrl('documentTaskModel'))
const active = { id: 'task01', project_id: 'p1', pkg_index: 2, profile: '企业 甲&乙', status: 'running', progress: 0.245,
  created_at: '2026-12-01T12:00:00', updated_at: '2026-12-01T12:01:35+00:00' }
const done = { ...active, status: 'done', is_latest: true }
const failed = { ...active, status: 'failed' }

test('任务直达原企业、采购包，只有最新生成的文件可以进入审阅', () => {
  for (const task of [active, done, failed]) {
    const url = new URL(documentTaskUrl(task), 'http://localhost')
    assert.equal(url.pathname, '/projects/p1/workbench')
    assert.equal(url.searchParams.get('profile'), active.profile)
    assert.equal(url.searchParams.get('pkg'), '2')
    assert.equal(url.searchParams.get('view'), task === done ? 'review' : 'generate')
    assert.equal(url.searchParams.get('genTask'), task.id)
  }
  assert.equal(documentTaskAction(failed), '查看原因')
  assert.equal(documentTaskAction(done), '查看草稿')
  for (const task of [{ ...done, is_latest: false }, { ...active, pkg_index: null }, { ...failed, profile: null }]) {
    assert.equal(documentTaskUrl(task), '/projects/p1/files')
  }
})

test('服务器时间兼容 UTC 后缀和无后缀，终态耗时固定，未完成时不显示 100%', () => {
  const now = Date.parse('2026-12-01T13:02:03Z')
  assert.equal(documentTaskElapsed(active, now), '1小时2分3秒')
  assert.equal(documentTaskElapsed(done, now), '1分35秒')
  assert.equal(documentTaskPercent(active), 25)
  assert.equal(documentTaskPercent({ ...active, progress: 0.999 }), 99)
  assert.equal(documentTaskPercent(done), 100)
})

test('首次加载和刷新不重复弹通知，切页后完成、快速完成、失败任务都可识别', () => {
  const tracked = new Set()
  assert.deepEqual(newlyFinished([done], undefined, tracked), [])
  assert.deepEqual(newlyFinished([done], [done], tracked), [])
  assert.deepEqual(newlyFinished([done], [active], tracked), [done])
  assert.deepEqual(newlyFinished([failed], [active], tracked), [failed])
  assert.deepEqual(newlyFinished([done], [], new Set([active.id])), [done])
  assert.deepEqual(newlyFinished([active], [], new Set([active.id])), [])
})
