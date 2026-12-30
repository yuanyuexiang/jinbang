import { useMinuteClock } from '../useMinuteClock'
import { useQuery } from '@tanstack/react-query'
import { api, type DocumentTask, type ProjectSnapshot } from '../api'
import { useAuth } from '../auth'
import { useDocumentTasks } from '../documentTasks'
import { projectReady, taskActive } from '../projectNavigation'
import { dashboardRow } from './model'

// 分批读取摘要，不在每个项目、每个采购包里分别发请求。
async function loadSnapshots(ids: string[], signal: AbortSignal) {
  const results = new Map<string, ProjectSnapshot>()
  for (let offset = 0; offset < ids.length; offset += 20) {
    const batch = ids.slice(offset, offset + 20)
    try {
      for (const item of await api.dashboard(batch, signal)) results.set(item.project_id, item)
    } catch (err) {
      if (signal.aborted) throw err
    }
    for (const id of batch) {
      if (!results.has(id)) results.set(id, { project_id: id, packages: [], error: '无法读取工作流' })
    }
  }
  return results
}

export function useDashboard(enabled = true) {
  const uid = useAuth(s => s.user?.id)
  const now = useMinuteClock(enabled)
  const { tasks, unread } = useDocumentTasks()
  const projects = useQuery({
    queryKey: ['projects', 'index', uid], queryFn: api.projectIndex, enabled,
    refetchOnWindowFocus: true, refetchInterval: q => q.state.data?.some(p =>
      p.status === 'pending' || p.status === 'parsing') ? 5000 : 30000,
  })
  const list = projects.data ?? []
  const keys = list.filter(p => !p.outcome && projectReady(p)).map(p => [p.id, p.updated_at, p.status])
  const snapshots = useQuery({
    queryKey: ['projects', 'workflow-summary', uid, keys],
    queryFn: ({ signal }) => loadSnapshots(keys.map(([id]) => id), signal),
    enabled: enabled && !!keys.length,
    refetchOnWindowFocus: true,
    refetchInterval: q => Array.from(q.state.data?.values() ?? []).some(s =>
      s.packages.some(p => p.next_action === 'wait')) ? 10000 : 90000,
    gcTime: 60000,
  })
  // 接口按进行中优先、更新时间倒序返回。新结果已查阅后，不再把旧失败提示翻出来。
  const latest = new Map<string, DocumentTask>()
  for (const task of tasks) if (!latest.has(task.project_id)) latest.set(task.project_id, task)
  const rows = list.map(p => {
    const task = latest.get(p.id)
    const visible = task && (taskActive(task.status) || unread.includes(task))
    return dashboardRow(p, snapshots.data?.get(p.id), now, visible ? task : undefined)
  })
  return {
    rows, now, loading: projects.isLoading, error: projects.error,
    checking: !!keys.length && snapshots.isPending,
    partial: rows.some(r => r.unavailable),
    retry: () => { void projects.refetch(); if (keys.length) void snapshots.refetch() },
  }
}
