import type { DocumentTask, PackageSnapshot, Project, ProjectSnapshot, WorkflowAction } from '../api'
import { deadlineInfo } from '../deadline'
import { documentTaskAction, documentTaskPercent, documentTaskUrl } from '../documentTaskModel'
import { projectReady, projectUrl, taskActive } from '../projectNavigation'

export type Metric = 'total' | 'due' | 'risk' | 'human' | 'regenerate'
export type Scope = 'active' | 'closed' | 'all'
export const lanes = ['待核对', '准备中', '检查与整改', '可导出', '已递交', '已结束'] as const
type Lane = typeof lanes[number]
type Step = { lane: Lane; action: string; reason: string; url: string }

export interface DashboardRow extends Step {
  project: Project
  title: string
  deadline: ReturnType<typeof deadlineInfo>
  risk: boolean
  human: boolean
  regenerate: boolean
  packages: PackageSnapshot[]
  target?: PackageSnapshot
  documentTask?: DocumentTask
  unavailable: boolean
}

const actions: Record<WorkflowAction, [Lane, string, string]> = {
  wait: ['准备中', '查看进度', '项目任务进行中'],
  confirm_trm: ['待核对', '核对采购信息', '采购要求待核对'],
  prepare: ['准备中', '准备投标文件', '核对材料与本次安排'],
  regenerate: ['检查与整改', '更新标书', '生成依据已变化'],
  review: ['检查与整改', '检查文件', '本版文件待检查'],
  confirm_plans: ['检查与整改', '确认响应', '拟实施响应待负责人确认'],
  resolve: ['检查与整改', '处理问题', '请先解决导出阻断项'],
  export: ['可导出', '查看并导出', '本包当前版本可正式导出'],
}

// 正常未生成、尚未检查不记作异常。其他已知阻断均有服务端依据。
const routine = new Set(['not_generated', 'task_active', 'trm_unconfirmed', 'review_required', 'plans_unconfirmed'])
const risk = (pkg: PackageSnapshot) => pkg.issues.some(i => !routine.has(i.code))
const human = (pkg: PackageSnapshot) => ['confirm_trm', 'confirm_plans'].includes(pkg.next_action)
  || pkg.issues.some(i => ['plans_unconfirmed', 'confirmation_stale'].includes(i.code))
const regenerate = (pkg: PackageSnapshot) => pkg.next_action === 'regenerate'
function effectiveStep(pkg: PackageSnapshot) {
  return pkg.next_action === 'export' && !pkg.can_export ? 'resolve' : pkg.next_action
}

export function generationStatus(task: DocumentTask) {
  if (task.status === 'queued') return '草稿排队中'
  if (task.status === 'running') return '草稿生成中 ' + documentTaskPercent(task) + '%'
  return task.status === 'failed' ? '生成失败' : '草稿已生成'
}

// 生成会锁住整个项目。其他包的 wait 仅表示等待，不能用其上次生成的企业和包号定位任务。
export function packageStep(id: string, pkg: PackageSnapshot, task?: DocumentTask): Step {
  if (task && taskActive(task.status)) {
    if (pkg.pkg_index === task.pkg_index) return generationStep(task)
    return { lane: '准备中', action: '查看本包', reason: '请等待本项目生成完成',
      url: projectUrl(id, 'workbench', { profile: pkg.profile ?? undefined, pkgIndex: pkg.pkg_index }, 'prepare') }
  }
  const step = effectiveStep(pkg)
  const [lane, action, hint] = actions[step]
  const selection = { profile: pkg.profile ?? undefined, pkgIndex: pkg.pkg_index }
  const view = ['review', 'confirm_plans', 'resolve', 'export'].includes(step) ? 'review' : 'prepare'
  const url = step === 'confirm_trm' ? projectUrl(id, 'trm', selection)
    : step === 'wait' ? projectUrl(id, 'files')
    : projectUrl(id, 'workbench', selection, view)
  const reason = pkg.issues.find(i => !routine.has(i.code))?.message || hint
  return { lane, action, reason, url }
}

function generationStep(task: DocumentTask): Step {
  return { lane: '准备中', action: documentTaskAction(task), reason: generationStatus(task), url: documentTaskUrl(task) }
}

function priority(pkg: PackageSnapshot) {
  if (risk(pkg)) return 0
  if (human(pkg)) return 1
  if (pkg.next_action === 'review') return 2
  return pkg.can_export ? 4 : 3
}

// 每个项目只占一行。命中筛选后优先定位匹配的包，不把某个包的结论套到其他包。
export function dashboardRow(project: Project, state: ProjectSnapshot | undefined, now: number, task?: DocumentTask): DashboardRow {
  const { id, outcome, confirmed, status } = project
  const title = project.batch_name || project.filename
  const deadline = deadlineInfo(project.deadline, now)
  const packages = !outcome && projectReady(project) && !state?.error ? state?.packages ?? [] : []
  const target = [...packages].sort((a, b) => priority(a) - priority(b))[0]
  const url = projectUrl(id)
  const failed = status === 'failed'
  const unavailable = !outcome && projectReady(project) && !!state && (!packages.length || !!state.error)
  const details = { project, title, deadline, packages, target, unavailable,
    risk: !outcome && (failed || packages.some(risk)),
    human: !outcome && projectReady(project) && (!confirmed || packages.some(human)),
    regenerate: packages.some(regenerate) }
  if (outcome) return { ...details, lane: outcome === 'submitted' ? '已递交' : '已结束',
    reason: project.outcome_cn, action: '查看项目', url }
  if (!projectReady(project)) return { ...details, lane: '待核对', url,
    reason: failed ? '采购文件解析失败' : '正在读取采购文件', action: failed ? '查看原因' : '查看进度' }
  if (task && taskActive(task.status)) {
    // 摘要里的企业是上次成功生成的企业，搜索与待办需显示本次任务所选的企业。
    const current = packages.map(p => p.pkg_index === task.pkg_index ? { ...p, profile: task.profile } : p)
    return { ...details, ...generationStep(task), documentTask: task, packages: current,
      target: current.find(p => p.pkg_index === task.pkg_index) }
  }
  if (!confirmed) return { ...details, lane: '待核对', action: '核对采购信息',
    reason: target?.issues.find(i => !routine.has(i.code))?.message || '采购信息待人工核对',
    url: projectUrl(id, 'trm', { pkgIndex: target?.pkg_index, profile: target?.profile ?? undefined }) }
  if (!target) return { ...details, lane: '待核对', url, action: '进入项目',
    reason: unavailable ? '本包状态待核实' : '正在核对状态' }
  // 已结束的任务只是提示，不能替换当前的检查、整改或导出操作。
  const documentTask = task && (task.status === 'failed' || task.is_latest) ? task : undefined
  return { ...details, documentTask, ...packageStep(id, target) }
}

export function rowStatus(row: DashboardRow) {
  if (row.project.outcome) return row.project.outcome_cn
  if (!row.risk) return row.lane
  return row.target && !risk(row.target) ? '其他包需处理' : '需处理'
}

export function filterRows(rows: DashboardRow[], metric: Metric) {
  if (metric === 'total') return rows
  if (metric === 'due') return rows.filter(r => !r.project.outcome && r.deadline.dueSoon)
    .sort((a, b) => a.deadline.timestamp! - b.deadline.timestamp!)
  const match = { risk, human, regenerate }[metric]
  return rows.filter(r => r[metric]).map(row => {
    if (!row.project.confirmed || !row.target || match(row.target)) return row
    const target = row.packages.find(match)
    return target ? { ...row, target, ...packageStep(row.project.id, target, row.documentTask) } : row
  })
}

export function textMatches(row: DashboardRow, search: string) {
  const p = row.project
  const fields = [row.title, p.filename, p.batch_no, ...p.pkg_nos, p.assignee?.name,
    row.action, row.reason, row.documentTask?.profile, row.documentTask?.package_label, ...row.packages.map(packageText)]
  return fields.join(' ').toLowerCase().includes(search.trim().toLowerCase())
}

function packageText(pkg: PackageSnapshot) {
  return [pkg.label, pkg.profile, ...actions[effectiveStep(pkg)], ...pkg.issues.map(i => i.message)].join(' ')
}

export function searchRows(rows: DashboardRow[], search: string): DashboardRow[] {
  const query = search.trim().toLowerCase()
  if (!query) return rows
  return rows.filter(row => textMatches(row, query)).map(row => {
    const p = row.project
    if ([row.title, p.batch_no, p.filename, p.assignee?.name].join(' ').toLowerCase().includes(query)) return row
    const matches = row.packages.filter(pkg => packageText(pkg).toLowerCase().includes(query))
    const active = row.documentTask && taskActive(row.documentTask.status) ? row.documentTask : undefined
    const target = matches.find(pkg => pkg.pkg_index === active?.pkg_index)
      ?? matches.sort((a, b) => priority(a) - priority(b))[0]
    if (!target) return row
    const step = p.confirmed ? packageStep(p.id, target, row.documentTask) : {
      url: projectUrl(p.id, 'trm', { pkgIndex: target.pkg_index, profile: target.profile ?? undefined }),
      reason: target.issues.find(i => !routine.has(i.code))?.message || '采购信息待人工核对',
    }
    return { ...row, ...step, target, packages: matches, risk: matches.some(risk),
      human: !p.confirmed || matches.some(human), regenerate: matches.some(regenerate) }
  })
}

export function priorities(rows: DashboardRow[]) {
  return rows.filter(r => !r.project.outcome && (r.risk || r.human || r.deadline.dueSoon ||
    r.target?.next_action === 'review' || r.unavailable)).sort((a, b) => {
    const rank = (r: DashboardRow) => r.deadline.dueSoon ? 0 : r.risk ? 1 : 2
    return rank(a) - rank(b) ||
      (a.deadline.timestamp ?? Infinity) - (b.deadline.timestamp ?? Infinity)
  })
}

export function moveCard(ids: string[], from: string, to: string) {
  if (from === to || !ids.includes(from) || !ids.includes(to)) return ids
  const next = ids.filter(id => id !== from)
  next.splice(ids.indexOf(to), 0, from)
  return next
}

// 先在可见范围内匹配项目与采购包，再应用指标。列表、看板、分析共用同一组目标包。
export function dashboardResults(rows: DashboardRow[], selection: {
  scope: Scope; metric: Metric; search: string; owner?: string
}) {
  const { scope, metric, search, owner } = selection
  const matching = searchRows(rows.filter(({ project }) =>
    (scope === 'all' || project.active === (scope === 'active')) &&
    (!owner || project.assignee?.id === owner)), search)
  const visible = filterRows(matching, metric)
  const focus = scope === 'closed' || metric !== 'total' || search.trim()
    ? [] : priorities(visible).slice(0, 3)
  return { matching, visible, focus }
}
