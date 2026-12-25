import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../src/dashboard/analyticsModel.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { analysisDetail, dailyProjects, workload, overviewGroup, projectListUrl } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

test('新增趋势按北京时间跨年、补空日期，并保留可下钻的项目', () => {
  const now = Date.parse('2026-12-31T16:00:03Z')
  const rows = ['2026-12-25T15:59:59', '2026-12-25T16:00:00.123456', '2026-12-31T15:59:59Z',
    '2026-12-31T16:00:00', '2027-01-01T00:00:02+08:00', 'invalid', '']
    .map(created_at => ({ project: { created_at } }))
  const days = dailyProjects(rows, 7, now)
  assert.deepEqual(days.map(d => d.rows.length), [1, 0, 0, 0, 0, 1, 2])
  assert.equal(days[0].key, '2026-12-26')
  assert.equal(days[6].label, '01/01')
  assert.equal(days[6].rows[1], rows[4])
  const month = dailyProjects(rows, 30, now)
  assert.equal(month.length, 30)
  assert.equal(month.flatMap(g => g.rows).length, 5)
})

test('负载按负责人 ID 区分同名成员、排除已递交及已结束项目，未分配另列', () => {
  const row = (id, outcome = '') => ({
    project: { assignee: id ? { id, name: '周工' } : null, outcome },
  })
  const a = row('a'), b = row('b'), c = row('b'), free = row(null)
  const groups = workload([a, b, free, c, row('a', 'submitted'), row('a', 'won'),
    row('a', 'lost'), row(null, 'abandoned')])
  assert.deepEqual(groups.map(g => g.rows), [[b, c], [a], [free]])
  assert.notEqual(groups[0].key, groups[1].key)
  assert.equal(groups[2].label, '未分配')
  assert.deepEqual(workload([])[0].rows, [])
})

test('从工作台返回后按稳定分组标识更新明细，成员已办完时不回退到全部', () => {
  const row = id => ({ project: { assignee: { id, name: '同名成员' }, outcome: '' } })
  const a = row('a'), b = row('b')
  const selection = { key: 'owner-a', label: '同名成员' }
  assert.deepEqual(analysisDetail([a, b], workload([b, a]), selection).rows, [a])
  assert.deepEqual(analysisDetail([b], workload([b]), selection).rows, [])
  assert.deepEqual(analysisDetail([b], workload([b])).rows, [b])
})

test('总览链接保留个人范围和指标，分组键安全编码，不传项目数据', () => {
  assert.equal(projectListUrl({ mine: false, metric: 'total', group: 'total' }), '/projects')
  assert.equal(projectListUrl({ mine: true, metric: 'risk' }), '/projects?owner=me&filter=risk')
  const group = 'owner-1+2&3'
  const url = new URL(projectListUrl({ mine: true, group }), 'http://localhost')
  assert.deepEqual([...url.searchParams], [['owner','me'], ['group',group]])
})

test('总览与项目页按同一北京时间统计新增，空日期和超出时段的项目不计', () => {
  const now = Date.parse('2027-01-01T16:00:00Z')
  const rows = ['2026-12-03T16:00:00Z', '2026-12-26T16:00:00', '2027-01-01T15:59:59Z',
    '2027-01-02T00:00:00+08:00', '2027-01-02T16:00:00', 'bad', ''].map(created_at => ({ project: { created_at } }))
  const select = key => overviewGroup(rows, key, [], now).rows
  for (const n of [7, 30]) {
    const groups = dailyProjects(rows, n, now)
    for (const g of groups) assert.deepEqual(select(g.key), g.rows)
    assert.deepEqual(select('recent-' + n), groups.flatMap(g => g.rows))
  }
  assert.deepEqual(select('2027-01-02'), [rows[3]])
  assert.deepEqual(select('2027-02-30'), [])
})

test('总览的阶段和成员按最新项目重算。分组消失和无效键均不回退全部', () => {
  const row = (id, lane = '准备中', outcome = '') => ({
    project: { assignee: id ? { id, name: '赵工' } : null, outcome }, lane,
  })
  const a = row('a'), b = row('b'), c = row(null), sent = row('a', '已递交', 'submitted')
  const rows = [a, b, c, sent]
  const select = (key, active = rows) => overviewGroup(active, key, ['准备中', '已递交'])
  for (const g of workload(rows)) assert.deepEqual(select(g.key).rows, g.rows)
  assert.deepEqual(select('owner-a').rows, [a])
  assert.deepEqual(select('owner-a', [b,c,sent]).rows, [])
  assert.deepEqual(select('已递交').rows, [sent])
  assert.deepEqual(select('准备中').rows, [a,b,c])
  assert.deepEqual(select('unknown').rows, [])
  assert.equal(select(null), undefined)
})
