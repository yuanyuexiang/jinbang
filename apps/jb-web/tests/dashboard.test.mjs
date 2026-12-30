import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

// 与其他前端测试一样直接运行 TypeScript，保留日程和路由的真实实现。
function moduleUrl(path) {
  const source = readFileSync(new URL(`../src/${path}.ts`, import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
  })
  const code = outputText.replace(/from ['"](?:\.\.\/|\.\/)(deadline|projectNavigation|documentTaskModel)['"]/g,
    (_, dep) => `from '${moduleUrl(dep)}'`)
  return `data:text/javascript;base64,${Buffer.from(code).toString('base64')}`
}

const { dashboardResults, dashboardRow, filterRows, packageStep, priorities, rowStatus, searchRows, textMatches, moveCard } =
  await import(moduleUrl('dashboard/model'))
const now = Date.parse('2026-12-25T10:00:00Z') // 北京时间 18:00
const base = {
  id: 'p1', batch_name: '配电设备采购项目', filename: '示例.zip', batch_no: 'DEMO-001',
  pkg_nos: ['包1'], status: 'confirmed', confirmed: true, outcome: '', active: true, deadline: '',
}
function pkg(index, profile, action, ...codes) {
  return {
    pkg_index: index, result_key: `${index}:标${index + 1}:包1`, label: `标${index + 1} 包1`, profile,
    next_action: action, can_export: action === 'export', generation_id: `g${index}`,
    issues: codes.map(code => ({ code, message: `原因-${code}` })),
  }
}
function row(fields, packages = [], error = null) {
  const project = { ...base, ...fields }
  return dashboardRow(project, { project_id: project.id, packages, error }, now)
}

test('同项目多包等待时，进度入口按实际生成任务定位企业和采购包', () => {
  const packages = [pkg(0, '甲', 'wait', 'task_active', 'layout_issue'), pkg(1, '旧企业', 'wait', 'task_active')]
  const task = { id: 'g2', project_id: base.id, status: 'running', progress: 0.655, pkg_index: 1, profile: '新公司 + 乙' }
  const item = dashboardRow(base, { packages }, now, task)
  assert.equal(item.action, '查看进度')
  assert.equal(item.reason, '草稿生成中 66%')
  assert.equal(item.target.profile, task.profile)
  assert.equal(packages[1].profile, '旧企业')
  assert.deepEqual(Object.fromEntries(new URL(item.url, 'https://example.test').searchParams),
    { pkg: '1', profile: task.profile, view: 'generate', genTask: task.id })
  assert.equal(dashboardRow(base, undefined, now, task).url, item.url)
  assert.equal(searchRows([item], '新公司')[0].url, item.url)
  assert.equal(searchRows([item], '包1')[0].url, item.url)
  assert.equal(searchRows([item], '旧企业').length, 0)
  assert.equal(packageStep(base.id, packages[1], task).url, item.url)
  for (const targeted of [searchRows([item], '标1')[0], filterRows([item], 'risk')[0]]) {
    assert.equal(targeted.action, '查看本包')
    assert.match(targeted.url, /pkg=0&view=prepare/)
    assert.equal(targeted.documentTask.id, task.id)
  }
  assert.equal(packageStep(base.id, packages[1]).url, '/projects/p1/files')
})

test('最近生成结果保留下一步业务操作，旧草稿不再作为当前文件展示', () => {
  const state = { packages: [pkg(0, '甲', 'export')] }
  const task = { id: 'g0', project_id: base.id, status: 'done', pkg_index: 0, profile: '甲', is_latest: true }
  const fresh = dashboardRow(base, state, now, task)
  assert.equal(fresh.action, '查看并导出')
  assert.equal(fresh.documentTask, task)
  assert.equal(dashboardRow(base, state, now, { ...task, is_latest: false }).documentTask, undefined)
  assert.equal(dashboardRow({ ...base, outcome: 'won' }, state, now, task).documentTask, undefined)
  const failed = dashboardRow(base, state, now, { ...task, status: 'failed', is_latest: false })
  assert.equal(failed.action, '查看并导出')
  assert.equal(failed.documentTask.status, 'failed')
})

test('临期按实际截止时刻排序，已递交仍可跟进但不再列入制标待办', () => {
  const due = deadline => row({ deadline, days_left: 0 }, [pkg(0, null, 'prepare', 'not_generated')])
  const near = due('2026-12-25 18:01')
  const edge = due('2027-01-01 18:00')
  const closed = ['submitted', 'won', 'lost', 'abandoned'].map(outcome => row({
    outcome, active: outcome === 'submitted', deadline: near.project.deadline,
  }, [pkg(0, '甲', 'regenerate', 'inputs_changed')]))
  const rows = [edge, due('2027-01-01 18:01'), due('2026-12-25 18:00'),
    due('2026-12-25 17:30'), due('2026-12-26'), near, ...closed]
  assert.deepEqual(filterRows(rows, 'due'), [near, edge])
  assert.deepEqual(priorities(rows), [near, edge])
  const risk = row({ deadline: '2027-01-08 09:00' }, [pkg(0, '甲', 'resolve', 'layout_issue')])
  assert.deepEqual(priorities([risk, edge, near]), [near, edge, risk])
  assert.deepEqual(closed.map(r => r.lane), ['已递交', '已结束', '已结束', '已结束'])
  assert.ok(closed.every(r => !r.target && !r.risk && !r.human && !r.regenerate))
})

test('日常流程不算风险，真正阻断、人工确认与状态读取失败分开显示', () => {
  const prepare = row({}, [pkg(0, null, 'prepare', 'not_generated')])
  const checking = row({}, [pkg(0, '甲', 'review', 'review_required')])
  const busy = row({}, [pkg(0, '甲', 'wait', 'task_active')])
  const stale = row({}, [pkg(0, '甲', 'prepare', 'confirmation_stale')])
  const confirm = row({ confirmed: false, status: 'parsed' }, [pkg(0, null, 'confirm_trm', 'trm_unconfirmed')])
  const failed = row({ status: 'failed', confirmed: false })
  const unknown = row({}, [pkg(0, '乙', 'export')], '无法读取工作流')
  const rows = [prepare, checking, busy, stale, confirm, failed, unknown]
  assert.deepEqual(filterRows(rows, 'risk'), [stale, failed])
  assert.deepEqual(filterRows(rows, 'human'), [stale, confirm])
  assert.deepEqual(filterRows(rows, 'regenerate'), [])
  assert.deepEqual(priorities(rows), [stale, failed, checking, confirm, unknown])
  assert.ok(unknown.unavailable && !unknown.target)
  assert.ok(row({}, []).unavailable)
  assert.equal(confirm.url, '/projects/p1/trm?pkg=0')
})

test('同名包按企业与索引跳转，筛选切换目标包不污染原项目', () => {
  const risk = pkg(0, '甲工程', 'resolve', 'review_required', 'placeholders')
  const human = pkg(1, '乙 & 乙+公司', 'confirm_plans', 'plans_unconfirmed')
  const changed = pkg(2, '丙/供应商', 'regenerate', 'inputs_changed')
  const source = row({}, [risk, human, changed])
  for (const [metric, target, view] of [
    ['risk', risk, 'review'], ['human', human, 'review'], ['regenerate', changed, 'prepare'],
  ]) {
    const results = filterRows([source], metric)
    assert.equal(results.length, 1)
    assert.equal(results[0].target.result_key, target.result_key)
    const url = new URL(results[0].url, 'https://example.test')
    assert.equal(url.pathname, '/projects/p1/workbench')
    assert.deepEqual(Object.fromEntries(url.searchParams), { profile: target.profile, pkg: String(target.pkg_index), view })
  }
  assert.equal(source.target, risk)
  assert.equal(source.reason, '原因-placeholders')
  assert.equal(row({}, [human]).risk, false)
})

test('采购信息尚未确认时也保留目标分包及企业', () => {
  const target = pkg(1, '乙 & 乙+公司', 'confirm_trm', 'source_conflict')
  const item = row({ confirmed: false, status: 'parsed' },
    [pkg(0, '甲', 'confirm_trm', 'trm_unconfirmed'), target])
  const url = new URL(item.url, 'https://example.test')
  assert.equal(url.pathname, '/projects/p1/trm')
  assert.deepEqual(Object.fromEntries(url.searchParams), { profile: target.profile, pkg: '1' })
  const [other] = searchRows([item], '甲')
  const otherUrl = new URL(other.url, 'https://example.test')
  assert.equal(otherUrl.pathname, '/projects/p1/trm')
  assert.deepEqual(Object.fromEntries(otherUrl.searchParams), { profile: '甲', pkg: '0' })
})

test('历史导出记录不能解锁当前版本，未读到摘要时保守显示', () => {
  const old = { ...base, stage: 'exported', results: { generate: { 包1: { export_blocked: false } } } }
  const ready = pkg(0, '甲', 'export')
  assert.notEqual(dashboardRow(old, undefined, now).lane, '可导出')
  assert.notEqual(row({ ...old, status: 'parsing' }, [ready]).lane, '可导出')
  assert.notEqual(row({ ...old, confirmed: false }, [ready]).lane, '可导出')
  assert.notEqual(row(old, [ready, pkg(1, '乙', 'review', 'review_required')]).lane, '可导出')
  const conflict = { ...ready, can_export: false }
  assert.notEqual(row(old, [conflict]).lane, '可导出')
  assert.notEqual(packageStep(old.id, conflict).lane, '可导出')
  assert.equal(textMatches(row(old, [conflict]), '可导出'), false)
  assert.equal(row(old, [ready]).lane, '可导出')
})

test('项目搜索匹配负责人、批次、原文件和非首选包的企业', () => {
  const item = row({ assignee: { id: 'user-id', name: '张工' } },
    [pkg(0, '甲', 'resolve', 'layout_issue'), pkg(1, '乙公司', 'export')])
  for (const query of ['张工', '配电设备', '  demo-001 ', '示例.ZIP', '包1', '标2', '乙公司', '处理问题']) {
    assert.ok(textMatches(item, query), query)
  }
  assert.equal(textMatches(item, 'user-id'), false)
  assert.equal(textMatches(row({ batch_name: '' }), '不存在'), false)
})

test('搜索次要企业或分包名时，链接进入命中包，普通项目查询仍指向优先事项', () => {
  const first = pkg(0, '甲公司', 'resolve', 'layout_issue')
  const other = pkg(1, '乙 & 乙+公司', 'confirm_plans', 'plans_unconfirmed')
  const source = row({}, [first, other])
  for (const query of ['标2', ' 乙 & 乙+公司 ', '确认响应']) {
    const results = searchRows([source], query)
    assert.equal(results.length, 1)
    const [hit] = results
    assert.equal(hit.target.result_key, other.result_key)
    assert.equal(hit.action, '确认响应')
    assert.equal(filterRows(results, 'risk').length, 0)
    assert.equal(filterRows(results, 'human').length, 1)
    const url = new URL(hit.url, 'https://example.test')
    assert.deepEqual(Object.fromEntries(url.searchParams), { profile: other.profile, pkg: '1', view: 'review' })
  }
  assert.equal(source.target, first)
  assert.equal(searchRows([source], '配电设备')[0].url, source.url)
  assert.deepEqual(searchRows([source], '未知企业'), [])
  assert.equal(searchRows([source], '包1').length, 1)
})

test('拖动仅调整顺序，未知目标与原地拖动保持不变', () => {
  const ids = Object.freeze(['a', 'b', 'c'])
  assert.deepEqual(moveCard(ids, 'c', 'a'), ['c', 'a', 'b'])
  assert.deepEqual(moveCard(ids, 'a', 'c'), ['b', 'c', 'a'])
  for (const [from, to] of [['a', 'a'], ['a', 'deleted'], ['deleted', 'b']]) {
    assert.deepEqual(moveCard(ids, from, to), ids)
  }
})

test('工作台、看板和分析使用同一范围，保留所选指标对应的企业和包', () => {
  const owner = { id: 'me', name: '张工' }
  const primary = pkg(0, '甲公司', 'resolve', 'review_blocked')
  const confirm = pkg(1, '乙公司', 'confirm_plans', 'plans_unconfirmed')
  const project = row({ assignee: owner }, [primary, confirm])
  const personal = row({ id: 'p2', assignee: owner }, [pkg(0, '丙', 'prepare')])
  const someone = row({ id: 'p3', assignee: { ...owner, id: 'other' } }, [primary])
  const closed = row({ id: 'p4', active: false, outcome: 'lost', assignee: owner })
  const all = [project, personal, someone, closed]
  const options = { owner: 'me', search: '', scope: 'active', metric: 'risk' }
  const { visible, matching } = dashboardResults(all, options)
  assert.deepEqual(matching, [project, personal])
  assert.deepEqual(visible, [project])
  const selected = dashboardResults(all, { ...options, metric: 'human' }).visible
  assert.equal(selected.length, 1)
  assert.equal(selected[0].target, confirm)
  assert.equal(rowStatus(selected[0]), '其他包需处理')
  assert.equal(rowStatus(project), '需处理')
  assert.match(selected[0].url, /pkg=1&view=review/)
  assert.deepEqual(dashboardResults(all, { ...options, search: '乙公司' }).visible, [])
  assert.deepEqual(dashboardResults(all, { ...options, scope: 'closed', metric: 'total' }).visible, [closed])
  assert.equal(project.target, primary)
})

test('默认总览突出首要办理项并限定后续两项，看清具体筛选结果时避免重复提示', () => {
  const rows = [3, 2, 1, 4].map(n => row({ id: 'p' + n, deadline: '2026-12-' + (25 + n) + ' 09:30' },
    [pkg(0, '甲', 'resolve', 'review_blocked')]))
  const options = { scope: 'active', metric: 'total', search: '' }
  const result = dashboardResults(rows, options)
  assert.deepEqual(result.focus.map(r => r.project.id), ['p1', 'p2', 'p3'])
  assert.equal(result.visible.length, 4)
  assert.deepEqual(dashboardResults(rows, { ...options, search: '配电' }).focus, [])
  assert.deepEqual(dashboardResults(rows, { ...options, metric: 'risk' }).focus, [])
  assert.deepEqual(dashboardResults([], options).focus, [])
})
