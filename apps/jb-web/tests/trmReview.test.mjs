import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/pages/trmReview.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { reviewIssues, reviewTarget, packageLabel, scoringSummary } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

const pkg = { sub_no: '标1', sub_name: '配件', pkg_no: '包1' }
const trm = { batch_no: 'A', batch_name: '测试采购', packages: [pkg] }

test('评审办法区分未知、零和真实权重，保留评分模板', () => {
  assert.equal(scoringSummary({}), '未识别评审办法，请对照采购原文核对。')
  assert.equal(scoringSummary({ price_method: '最低价法', weight_price: 100 }), '最低价法 · 价格 100%')
  assert.equal(scoringSummary({ benchmark_c: 0, weight_biz: 0, tech_template: '模板甲' }),
    '价格计算系数 0 · 商务 0% · 技术 模板甲 权重待核对')
})

test('批次缺项只计一次，包内编辑不串包，留空后重新列出缺项', () => {
  const data = { ...trm, batch_no: ' ', packages: [{ ...pkg, sub_name: '' }, { ...pkg, sub_no: '标2' }] }
  const batch = { code: 'missing_field', field: 'batch_no', blocking: true }
  const issues = [[batch, { ...batch, field: 'sub_name' }], [batch]]
  const first = reviewIssues(data, issues)
  assert.deepEqual(first.packages.map(row => row.length), [1, 0])
  assert.equal(first.batch.length, 1)
  assert.deepEqual(reviewTarget(first.batch[0], 1), { tab: 'kt', id: 'purchase-batch_no' })
  assert.deepEqual(reviewTarget(first.packages[0][0], 0), { tab: 'pk', id: 'purchase-0-sub_name' })
  data.batch_no = 'A'
  data.packages[0].sub_name = '配件'
  data.packages[1].pkg_no = '   '
  const next = reviewIssues(data, issues)
  assert.deepEqual(next.batch, [])
  assert.deepEqual(next.packages.map(row => row.length), [0, 1])
  assert.deepEqual(reviewTarget(next.packages[1][0], 1), { tab: 'pk', id: 'purchase-1-pkg_no' })
  assert.equal(packageLabel(data.packages[1], 1), '标2 配件')
})

test('报价明细可定位；选择后保留独立的原件冲突，提示不计入阻断', () => {
  const data = { ...trm, packages: [{ ...pkg, quote_spec: {} }] }
  const issues = [[
    { field: 'use_quote_spec', code: 'spec_missing', blocking: true },
    { field: 'sources', blocking: true, message: '附件冲突', action: '核对原件' },
    { code: 'warning', blocking: false },
  ]]
  const [before] = reviewIssues(data, issues).packages
  assert.equal(before.length, 2)
  assert.deepEqual(reviewTarget(before[0], 0), { tab: 'pk', id: 'purchase-0-use_quote_spec' })
  data.packages[0].use_quote_spec = true
  const [after] = reviewIssues(data, issues).packages
  assert.deepEqual(after, [{ kind: 'source', label: '附件冲突', action: '核对原件' }])
  assert.equal(reviewTarget(after[0], 0).id, 'purchase-source-issues')
})

test('后端缺少技术正文和其他未适配阻断不能被补录普通字段消除', () => {
  const issues = [[
    { field: 'spec_docs', blocking: true, message: '正文缺失' },
    { code: 'missing_field', field: 'additional', blocking: true, message: '另有缺项' },
  ]]
  assert.deepEqual(reviewIssues(trm, issues).packages[0].map(i => i.label), ['正文缺失', '另有缺项'])
  assert.equal(packageLabel({ sub_no: '', sub_name: '', pkg_no: '' }, 2), '第 3 条（包号待核对）')
})

test('两个包缺少同名字段，补齐一个后另一个仍定位到自己的输入框', () => {
  const data = { ...trm, packages: [
    { ...pkg, sub_name: '' }, { ...pkg, sub_name: '', pkg_no: '包2' },
  ] }
  const issue = { code: 'missing_field', field: 'sub_name', blocking: true }
  const pending = [[issue], [issue]]
  const before = reviewIssues(data, pending)
  assert.deepEqual(before.packages.map((row, i) => reviewTarget(row[0], i).id),
    ['purchase-0-sub_name', 'purchase-1-sub_name'])
  data.packages[0].sub_name = '第一分标'
  const after = reviewIssues(data, pending)
  assert.deepEqual(after.packages.map(row => row.length), [0, 1])
  assert.equal(reviewTarget(after.packages[1][0], 1).id, 'purchase-1-sub_name')
})
