import type { DocumentTask, Task, WorkflowState } from '../api'
import type { ProjectView } from '../projectNavigation'

type Selection = {
  projectId: string
  profile?: string
  pkgIndex: number
  requestedId: string | null
  step: ProjectView
}

// 项目内互斥，其他包的活动任务也要显示。完成记录只根据所选企业和采购包恢复。
export function workbenchTasks(tasks: DocumentTask[], unread: DocumentTask[], flow: WorkflowState | undefined,
  { projectId, profile, pkgIndex, requestedId, step }: Selection) {
  const project = tasks.filter(t => t.project_id === projectId)
  const active = project.find(t => t.status === 'running' || t.status === 'queued')
  const matches = (t: DocumentTask) => t.profile === profile && t.pkg_index === pkgIndex
  const latest = project.find(matches)
  const selected = requestedId ? project.find(t => t.id === requestedId && matches(t)) : latest
  const requested = selected?.id === requestedId
  const current = selected?.status === 'done' && selected.is_latest && flow?.generation_id === selected.id
    && flow.profile === profile && !!flow.generation
  const version = flow?.generation?.version
  const recentFailure = selected?.status === 'failed' && selected === latest
    && (!version || !selected.version || selected.version > version)
  const showFailure = selected?.status === 'failed' && (requested || (recentFailure && unread.includes(selected)))
  const showSuccess = current && step !== 'review' && (step === 'generate' || (!flow.stale && unread.includes(selected)))
  return {
    active, activeHere: !!active && matches(active), selected,
    result: showSuccess || showFailure ? selected : undefined,
    canRetry: recentFailure,
    otherVersion: step === 'review' && !!requestedId && !!flow && requestedId !== flow.generation_id,
  }
}

/** 从任务中心重新进入、切换步骤、或返回的文件仍是旧版本时，都不应自动切换页面。 */
export function canEnterReview(step: ProjectView, requestedId: string | null, submittedId: string | undefined,
  task: Task | DocumentTask | undefined, generationId: string | null | undefined) {
  return step === 'generate' && !!submittedId && submittedId === requestedId && submittedId === task?.id
    && task.status === 'done' && task.kind === 'generate' && submittedId === generationId
}
