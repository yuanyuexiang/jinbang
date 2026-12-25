import type { PackageTRM, PurchaseIssue, TRM } from '../api'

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
