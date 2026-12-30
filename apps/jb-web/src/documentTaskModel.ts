import type { DocumentTask } from './api'
import { projectUrl, taskActive } from './projectNavigation'

export function documentTaskPercent(task: DocumentTask) {
  if (task.status === 'done') return 100
  return Math.max(0, Math.min(99, Math.round(task.progress * 100) || 0))
}

function timestamp(iso: string) {
  return Date.parse(/z$|[+-]\d\d:\d\d$/i.test(iso) ? iso : iso + 'Z')
}

export function documentTaskElapsed(task: DocumentTask, now = Date.now()) {
  const end = taskActive(task.status) ? now : timestamp(task.updated_at)
  const seconds = Math.max(0, Math.floor((end - timestamp(task.created_at)) / 1000))
  if (!Number.isFinite(seconds)) return '—'
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  return (hours ? hours + '小时' : '') + (hours || minutes ? minutes + '分' : '') + seconds % 60 + '秒'
}

// 历史任务不能借用用户上次打开的包，也不能把新版文件标成旧任务的结果。
export function documentTaskUrl(task: DocumentTask) {
  if (task.pkg_index == null || !task.profile || (task.status === 'done' && !task.is_latest)) {
    return projectUrl(task.project_id, 'files')
  }
  const selection = { profile: task.profile, pkgIndex: task.pkg_index }
  return projectUrl(task.project_id, 'workbench', selection, task.status === 'done' ? 'review' : 'generate')
    + '&genTask=' + encodeURIComponent(task.id)
}

export function documentTaskAction(task: DocumentTask) {
  if (task.pkg_index == null || !task.profile) return '查看项目'
  if (task.status === 'done') return task.is_latest ? '查看草稿' : '查看项目文件'
  return task.status === 'failed' ? '查看原因' : '查看进度'
}

// 初次读取只恢复记录。发起后第一次查询就已完成的短任务也要通知。
export function newlyFinished(tasks: DocumentTask[], previous: DocumentTask[] | undefined, submitted: Set<string>) {
  const active = new Set(previous?.filter(t => taskActive(t.status)).map(t => t.id))
  return tasks.filter(t => !taskActive(t.status) && (active.has(t.id) || submitted.has(t.id)))
}
