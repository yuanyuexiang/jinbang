import type { PreparationState, Project, WorkflowAction, WorkflowState } from './api'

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
  // 跨版本的检查记录不能拿来定位当前文件中的段落。
  const review = generation && flow?.review?.generation_id === flow?.generation_id ? flow?.review : undefined
  const available = !!generation && !!flow && !locked && !flow.active_task_id && !flow.stale
  // 滚动更新期间兼容旧 API。正式导出始终由服务端复核。
  const canReview = available && (flow.can_review ?? true)
  const canExport = canReview && !!flow.generation_id && !!review
    && !flow.issues?.length && (!flow.next_action || flow.next_action === 'export')
    && (!flow.plans?.count || !!flow.plans.confirmed)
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

/** 步骤标题只说明已有记录。进入某一步不代表完成了上一步。 */
export function projectSteps(project: Project, { resultKey, profile }: PackageSelection, flow?: WorkflowState, failed = false, preparation?: PreparationState) {
  const { generation, canExport, review } = workbenchControls(flow, profile, failed)
  const ready = projectReady(project)
  const hasVersion = !!profile && !failed && (flow ? !!generation
    : project.results.generate?.[resultKey]?.profile === profile)
  const needsCheck = !project.confirmed || flow?.next_action === 'confirm_trm' || flow?.preflight?.some(i => i.blocking)
  const busy = !!flow?.active_task_id
  const unavailable = !ready ? '暂不可用' : !profile ? '待选企业' : failed ? '读取失败' : busy ? '任务进行中' : ''
  const readyToGenerate = flow && preparation && preparationAction(project.confirmed, flow, preparation).kind === 'generate'
  const prepare = !hasVersion ? readyToGenerate ? '可生成' : '待准备' : flow?.stale ? '需更新'
    : generation?.generation_mode === 'incomplete_draft' ? '待完善草稿' : '已有文件'
  const check = !hasVersion ? '待生成' : !flow ? '查看状态' : flow.stale ? '历史版本'
    : canExport ? '可正式导出' : flow.review_stale || (!!flow.review && !review)
      ? '待重新检查' : flow.next_action === 'confirm_plans' ? '待确认响应' : !review ? '待检查' : '需处理'
  return [
    { key: 'trm', title: '核对采购信息', status: !ready ? '暂不可用' : needsCheck ? '待核对' : '已有确认版' },
    { key: 'prepare', title: '准备投标文件', status: unavailable || prepare },
    { key: 'review', title: '检查并导出', status: unavailable || check },
  ] as const
}

/** 只有业务确认缺失可以明确生成待完善草稿。选材失效应回到选材区，不能引导用户反复核对采购文件。 */
export function preparationAction(confirmed: boolean, flow: WorkflowState, preparation: PreparationState) {
  const { readiness, tasks } = preparation
  if (!confirmed || flow.next_action === 'confirm_trm' || flow.preflight?.some(issue => issue.blocking)) {
    return { kind: 'procurement' } as const
  }
  if (readiness.blockers.length) return { kind: flow.preflight ? 'materials' : 'procurement' } as const
  if (readiness.ready && !readiness.confirmations.length) return { kind: 'generate' } as const
  const target = readiness.confirmations.find(item => tasks.some(task => task.id === item.task))
  return { kind: 'confirm', target } as const
}

/** 服务端建议决定去向，前端只在检查与导出条件满足时显示对应操作。 */
export function reviewAction(flow: WorkflowState, controls: ReturnType<typeof workbenchControls>): WorkflowAction {
  if (flow.active_task_id || flow.next_action === 'wait') return 'wait'
  if (flow.next_action === 'confirm_trm' || flow.next_action === 'prepare') return flow.next_action
  if (flow.stale || flow.next_action === 'regenerate') return 'regenerate'
  if (controls.canExport) return 'export'
  if (!controls.canReview) return 'resolve'
  if (!controls.review || flow.review_stale || flow.next_action === 'review') return 'review'
  if (flow.next_action === 'confirm_plans' && flow.plans?.count && !flow.plans.confirmed) return 'confirm_plans'
  return 'resolve'
}
