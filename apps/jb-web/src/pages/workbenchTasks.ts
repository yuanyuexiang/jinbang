import type { DocumentTask, Task, WorkflowState } from '../api'
import type { ProjectView } from '../projectNavigation'

type Selection = {
  projectId: string
  profile?: string
  pkgIndex: number
  requestedId: string | null
  step: ProjectView
  submittedId?: string
  progressError?: boolean
}

export type RetryOptions = { id: string; withDraft: boolean }

// 项目内互斥，其他包的活动任务也要显示。完成记录只根据所选企业和采购包恢复。
export function workbenchTasks(tasks: DocumentTask[], unread: DocumentTask[], flow: WorkflowState | undefined,
  { projectId, profile, pkgIndex, requestedId, step, submittedId, progressError }: Selection) {
  const project = tasks.filter(t => t.project_id === projectId)
  // 摘要出错时 React Query 仍保留旧的 running；只用它定位单任务，不再用它锁定页面。
  const lastActive = project.find(t => t.status === 'running' || t.status === 'queued')
  const active = progressError ? undefined : lastActive
  const effectiveId = active?.id ?? flow?.active_task_id ?? submittedId ?? lastActive?.id
  const summary = project.find(t => t.id === effectiveId && (!progressError || t !== lastActive))
  const matches = (t: DocumentTask) => t.profile === profile && t.pkg_index === pkgIndex
  const latest = project.find(matches)
  const selected = requestedId ? project.find(t => t.id === requestedId && matches(t)) : latest
  const requested = selected?.id === requestedId
  const current = selected?.status === 'done' && selected.is_latest && flow?.generation_id === selected.id
    && flow.profile === profile && !!flow.generation
  const version = flow?.generation?.version
  const recentFailure = selected?.status === 'failed' && selected === latest
    && (!version || !selected.version || selected.version > version)
  const samePackage = !!selected?.package_identity && selected.package_identity === flow?.package_identity
  const retry = recentFailure && samePackage && typeof selected.with_draft === 'boolean'
    ? { id: selected.id, withDraft: selected.with_draft } : undefined
  const retryWarning = !recentFailure || !flow || retry ? undefined : !samePackage
    ? '采购包已变化或无法核实原包，请返回准备资料重新选择采购包。'
    : '原任务未记录 AI 起草设置，请返回准备资料核对设置后重新生成。'
  const showFailure = selected?.status === 'failed' && (requested || (recentFailure && samePackage && unread.includes(selected)))
  const showSuccess = current && step !== 'review' && (step === 'generate' || (!flow.stale && unread.includes(selected)))
  return {
    active, activeHere: !!active && matches(active), selected, summary, effectiveId,
    detailId: summary ? undefined : effectiveId,
    result: showSuccess || showFailure ? selected : undefined,
    canRetry: !!retry, retry, retryWarning,
    otherVersion: step === 'review' && !!requestedId && !!flow && requestedId !== flow.generation_id,
  }
}

export function taskInProgress(flow: WorkflowState | undefined, id: string | undefined,
  task: Task | DocumentTask | undefined, detailFailed: boolean) {
  if (flow?.active_task_id) return true
  if (!id || flow?.generation_id === id || task?.status === 'done' || task?.status === 'failed') return false
  // 摘要和详情均不可用时，仍以成功读取的工作流为准。提交时服务端另有项目锁。
  return !(detailFailed && flow)
}

/** 从任务中心重新进入、切换步骤、或返回的文件仍是旧版本时，都不应自动切换页面。 */
export function canEnterReview(step: ProjectView, requestedId: string | null, submittedId: string | undefined,
  task: Task | DocumentTask | undefined, generationId: string | null | undefined) {
  return step === 'generate' && !!submittedId && submittedId === requestedId && submittedId === task?.id
    && task.status === 'done' && task.kind === 'generate' && submittedId === generationId
}
