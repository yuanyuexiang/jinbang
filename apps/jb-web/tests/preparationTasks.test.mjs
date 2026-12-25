import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/components/preparationTasks.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { automaticFinancialIds, preparationTasks, nextPreparationTask, sameMaterials } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

const checklist = (tasks, confirmations) => preparationTasks({
  tasks, readiness: { confirmations: confirmations.map(task => ({ task })) },
})
const ids = tasks => tasks.map(t => t.id)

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
