import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/pages/trmReview.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const {
  distinctLabels, packageLabel, packageOptions, preferredSpecSource, reviewIssues, reviewTarget,
  scoringSummary, specContent, specLabels,
} = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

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

test('已有附件但没有可响应正文时保留阻断，区分缺附件、转引和原件冲突', () => {
  const issue = { code: 'spec_missing', field: 'spec_docs', blocking: true, message: '未识别到技术规范正文', action: '核对原件' }
  const found = { ...issue, message: '已找到两份附件，未能读取正文', action: '请查看原件核实' }
  const conflict = { ...issue, code: 'source_conflict', field: 'sources', message: '原件冲突' }
  const doc = { param_rows: [], n_paragraphs: 3 }
  const data = { ...trm, packages: [
    { ...pkg, spec_docs: [doc] }, { ...pkg, spec_docs: [] },
    { ...pkg, spec_docs: [doc, { ...doc, reference_only: true }] },
  ] }
  const [short, missing, reference] = reviewIssues(data, [
    [found, conflict], [issue], [{ ...issue, message: '附件指向采购文件，请核实明细' }],
  ]).packages
  assert.equal(short.length, 2)
  assert.equal(short[0].label, found.message)
  assert.equal(short[0].action, found.action)
  assert.equal(reviewTarget(short[0], 0).id, 'purchase-source-issues')
  assert.equal(short[1].label, conflict.message)
  assert.equal(missing[0].label, issue.message)
  assert.equal(reference[0].label, '附件指向采购文件，请核实明细')
  assert.deepEqual(reviewIssues(data, []).packages, [[], [], []])
})

test('同编号的不同规范按原文件名区分，保留预览下标，历史参数无文件名时用记录位置', () => {
  const docs = [
    { spec_id: 'S1', title: '技术规范', source: '原包/甲设备.doc' },
    { spec_id: 'S2', title: '测试规范', source: '原包/测试规范.docx' },
    { spec_id: 'S1', title: '技术规范', source: '原包\\乙设备.doc' },
    { spec_id: 'S1', title: '技术规范', source: '原包/S1-丙设备.doc' },
  ]
  assert.deepEqual(specLabels(docs), ['S1 · 甲设备.doc', 'S2', 'S1 · 乙设备.doc', 'S1-丙设备.doc'])
  assert.deepEqual(specLabels(docs, 'preview'), ['S1 · 甲设备.doc', '测试规范', 'S1 · 乙设备.doc', 'S1-丙设备.doc'])
  assert.deepEqual(specLabels([{ spec_id: 'S1' }, { spec_id: 'S1' }]), ['第 1 条 · S1', '第 2 条 · S1'])
})

test('原件入口优先参数、正文和转引，保留原始下标，只有短附件时仍可核对', () => {
  const short = { param_rows: [], n_paragraphs: 10 }
  const reference = { ...short, reference_only: true, n_paragraphs: 12 }
  const body = { ...short, n_paragraphs: 11 }
  const params = { param_rows: [{ row: 1 }], n_paragraphs: 0 }
  const docs = [short, reference, body, params]
  assert.deepEqual(docs.map(specContent), ['unreadable', 'reference', 'body', 'parameters'])
  assert.equal(specContent({ param_rows: [] }), 'unreadable')
  assert.equal(preferredSpecSource(docs), 'spec:3')
  assert.equal(preferredSpecSource(docs.slice(0, 3)), 'spec:2')
  assert.equal(preferredSpecSource(docs.slice(0, 2)), 'spec:1')
  assert.equal(preferredSpecSource([short]), 'spec:0')
  assert.equal(preferredSpecSource([]), undefined)
})

test('同号包的下拉与页签可区分，回读只补标签，不更改原始选择或串用冲突分标', () => {
  const legacy = Object.freeze({ sub_name: '', sub_no: '', pkg_no: '包1', project_name: '' })
  const rows = [legacy, legacy]
  const reviewed = [pkg, { ...pkg, sub_no: '标2', sub_name: '仪器' }]
  assert.deepEqual(packageOptions(rows, reviewed), [
    { value: 0, label: '标1 包1 · 配件' }, { value: 1, label: '标2 包1 · 仪器' },
  ])
  assert.deepEqual(distinctLabels([legacy, { ...legacy, pkg_no: '包2' }, legacy].map(packageLabel)),
    ['第 1 条 · 包1', '包2', '第 3 条 · 包1'])
  assert.deepEqual(packageOptions(rows).map(o => o.label), ['第 1 条 · 包1 · 名称待核对', '第 2 条 · 包1 · 名称待核对'])
  assert.deepEqual(packageOptions(rows, [pkg]), packageOptions(rows))
  assert.equal(packageOptions([{ ...legacy, sub_no: '标3' }], [pkg])[0].label, '标3 包1 · 名称待核对')
  assert.equal(packageOptions([{ ...legacy, pkg_no: '包2' }], [pkg])[0].label, '包2 · 名称待核对')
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
