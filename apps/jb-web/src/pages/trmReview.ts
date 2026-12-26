import type { PackageTRM, ProjectDetail, PurchaseIssue, SpecDoc, TRM } from '../api'

const requiredFields = {
  batch_no: '采购编号', batch_name: '批次名称', pkg_no: '包号', sub_name: '分标名称',
} as const

type RequiredField = keyof typeof requiredFields
export type ReviewIssue =
  | { kind: 'field'; field: RequiredField; label: string }
  | { kind: 'quote'; field: 'use_quote_spec'; label: string }
  | { kind: 'source'; label: string; action: string }

function missing(field: RequiredField, value?: string): ReviewIssue[] {
  return value?.trim() ? [] : [{ kind: 'field', field, label: requiredFields[field] }]
}

/** 与生成前检查的文档判据一致，只影响展示和原件定位，是否阻断仍由服务端决定。 */
export function specContent(doc: SpecDoc & { n_paragraphs?: number }) {
  if (doc.reference_only) return 'reference'
  if (doc.param_rows.length) return 'parameters'
  return (doc.n_paragraphs ?? 0) > 10 ? 'body' : 'unreadable'
}

export function preferredSpecSource(docs: SpecDoc[] = []) {
  const kinds = docs.map(specContent)
  for (const kind of ['parameters', 'body', 'reference', 'unreadable'] as const) {
    const index = kinds.indexOf(kind)
    if (index >= 0) return `spec:${index}`
  }
}

/** 批次缺项只列一次。编辑中的必填值和明细选择实时更新，其余阻断保留服务端判定。 */
export function reviewIssues(trm: TRM, issues: PurchaseIssue[][]) {
  const batch = [...missing('batch_no', trm.batch_no), ...missing('batch_name', trm.batch_name)]
  const packages = trm.packages.map((pkg, index) => {
    const result = [...missing('pkg_no', pkg.pkg_no), ...missing('sub_name', pkg.sub_name)]
    if (pkg.quote_spec && !pkg.use_quote_spec) {
      result.push({ kind: 'quote', field: 'use_quote_spec', label: '核对报价明细' })
    }
    for (const item of issues[index] ?? []) {
      if (!item.blocking) continue
      if (item.code === 'missing_field' && Object.prototype.hasOwnProperty.call(requiredFields, item.field ?? '')) continue
      if (item.code === 'spec_missing' && item.field === 'use_quote_spec' && pkg.quote_spec) continue
      result.push({ kind: 'source', label: item.message, action: item.action })
    }
    return result
  })
  return { batch, packages }
}

export function packageLabel(pkg: PackageTRM, index: number) {
  return [pkg.sub_no, pkg.sub_name, pkg.pkg_no].map(s => s?.trim()).filter(Boolean).join(' ')
    || `第 ${index + 1} 条（包号待核对）`
}

function labelCounts(labels: string[]) {
  const counts = new Map<string, number>()
  for (const label of labels) counts.set(label, (counts.get(label) ?? 0) + 1)
  return counts
}

/** 不同原件仍然重名时，按记录位置区分，不编造编号。 */
export function distinctLabels(labels: string[]) {
  const counts = labelCounts(labels)
  return labels.map((label, i) => counts.get(label) === 1 ? label : `第 ${i + 1} 条 · ${label}`)
}

/** 同一规范编号可能对应多份正文。保留原序，预览仍按原件下标定位。 */
export function specLabels(docs: { spec_id: string; title?: string; source?: string }[], mode: 'list' | 'preview' = 'list') {
  const counts = labelCounts(docs.map(doc => doc.spec_id))
  return distinctLabels(docs.map(({ spec_id, title, source }) => {
    const filename = source?.split(/[\\/]/).pop()
    if (filename && counts.get(spec_id) !== 1) {
      return !spec_id || filename.includes(spec_id) ? filename : `${spec_id} · ${filename}`
    }
    return (mode === 'preview' && title) || spec_id || title || filename || '技术规范书'
  }))
}

/** 核对页可以只读恢复原件上的分标。仅补齐显示文字，选择仍按项目详情的原始下标。 */
export function packageOptions(rows: ProjectDetail['package_list'], reviewed?: PackageTRM[]) {
  const labels = rows.map((row, i) => {
    const pkg = reviewed?.length === rows.length ? reviewed[i] : undefined
    const match = pkg && pkg.pkg_no === row.pkg_no && (!row.sub_no || pkg.sub_no === row.sub_no)
      && (!row.sub_name || pkg.sub_name === row.sub_name) ? pkg : undefined
    const subNo = row.sub_no || match?.sub_no
    const subName = row.sub_name || match?.sub_name
    const number = [subNo, row.pkg_no || `第 ${i + 1} 包`].filter(Boolean).join(' ')
    const title = match && subName && row.project_name && subName !== row.project_name
      ? `${subName} · ${row.project_name}` : row.project_name || subName || '名称待核对'
    return `${number} · ${title}`
  })
  return distinctLabels(labels).map((label, value) => ({ value, label }))
}

export function scoringSummary(score: PackageTRM['scoring_ref']) {
  const weight = (n: number | null) => n == null ? '权重待核对' : n + '%'
  const parts = [
    score.price_method,
    score.benchmark_c != null && '价格计算系数 ' + score.benchmark_c,
    (score.biz_template || score.weight_biz != null) &&
      ['商务', score.biz_template, weight(score.weight_biz)].filter(Boolean).join(' '),
    (score.tech_template || score.weight_tech != null) &&
      ['技术', score.tech_template, weight(score.weight_tech)].filter(Boolean).join(' '),
    score.weight_price != null && '价格 ' + weight(score.weight_price),
  ]
  return parts.filter(Boolean).join(' · ') || '未识别评审办法，请对照采购原文核对。'
}

export function reviewTarget(issue: ReviewIssue, index: number) {
  if (issue.kind === 'source') return { tab: 'pk', id: 'purchase-source-issues' }
  if (issue.field.startsWith('batch_')) return { tab: 'kt', id: 'purchase-' + issue.field }
  return { tab: 'pk', id: `purchase-${index}-${issue.field}` }
}
