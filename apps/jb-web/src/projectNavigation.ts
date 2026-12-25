import type { Project, WorkflowState } from './api'

export interface ProjectSelection { profile?: string; pkgIndex?: number }
export type ProjectView = 'prepare' | 'generate' | 'review'

export function projectView(raw: string | null): ProjectView {
  return raw === 'generate' || raw === 'review' ? raw : 'prepare'
}

/** 企业资料页只接受指向本应用投标办理页的返回地址。 */
export function projectReturnTo(value: string | null) {
  return value && /^\/projects\/[a-z0-9]+\/(?:workbench|qualify)(?:\?[^#]*)?$/.test(value)
    ? value : null
}

export function taskActive(status: string) {
  return status === 'queued' || status === 'running'
}

export function taskFinished(status?: string) {
  return status === 'done' || status === 'failed'
}

/** 项目级任务会锁住所有包，只有当前企业和采购包的完整生成结果可以进入审阅。 */
export function workbenchControls(flow: WorkflowState | undefined, profile: string | undefined, locked: boolean) {
  const otherCompany = !!profile && !!flow?.profile && profile !== flow.profile
  const generation = profile && flow?.profile === profile && flow.generation?.files?.length
    && flow.generation.summary ? flow.generation : undefined
  const review = generation ? flow?.review : undefined
  const available = !!generation && !!flow && !locked && !flow.active_task_id && !flow.stale
  // 滚动更新期间兼容旧 API。正式导出始终由服务端复核。
  const canReview = available && (flow.can_review ?? true)
  const canExport = canReview && !!review && review.generation_id === flow.generation_id
    && !review.blocked && !flow.review_stale && !flow.blockers.length && (flow.can_export ?? true)
  return { otherCompany, generation, review, canReview, canExport }
}

export function projectUrl(id: string, route = '', selection: ProjectSelection = {}, view?: ProjectView) {
  const params = new URLSearchParams()
  if (selection.profile) params.set('profile', selection.profile)
  if (selection.pkgIndex !== undefined) params.set('pkg', String(selection.pkgIndex))
  if (view) params.set('view', view)
  return `/projects/${id}${route ? `/${route}` : ''}${params.size ? `?${params}` : ''}`
}

type PackageSelection = { resultKey: string; profile?: string }

export function projectReady(project: Project) {
  return ['parsed', 'confirmed'].includes(project.status)
}

export function packageAction(project: Project, selection: PackageSelection) {
  if (!project.confirmed) return { label: '核对采购信息', route: 'trm' }
  const generated = project.results.generate?.[selection.resultKey]
  if (selection.profile && generated?.profile === selection.profile) {
    return { label: '继续审阅标书', route: 'workbench', view: 'review' as const }
  }
  return { label: '准备投标文件', route: 'workbench', view: 'prepare' as const }
}

export function nextProjectAction(project: Project, selection?: PackageSelection) {
  if (['won', 'lost', 'abandoned'].includes(project.outcome)) return { label: '查看项目结果', route: '' }
  if (!projectReady(project)) return { label: '查看项目状态', route: '' }
  if (!project.confirmed) return { label: '核对采购信息', route: 'trm' }
  if (selection) return packageAction(project, selection)
  // 列表尚未恢复企业和包。由项目入口在恢复选择后决定是否进入审阅。
  if (Object.keys(project.results.generate ?? {}).length) return { label: '继续办理', route: '' }
  return { label: '准备投标文件', route: 'workbench', view: 'prepare' as const }
}

export function packageIndex(raw: string | number | undefined | null, count: number) {
  const index = Number(raw ?? 0)
  return Number.isInteger(index) && index >= 0 && index < count ? index : 0
}
