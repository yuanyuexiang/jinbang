import { useMinuteClock } from '../useMinuteClock'
import { useQuery } from '@tanstack/react-query'
import { api, type ProjectSnapshot } from '../api'
import { useAuth } from '../auth'
import { projectReady } from '../projectNavigation'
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
  const rows = list.map(p => dashboardRow(p, snapshots.data?.get(p.id), now))
  return {
    rows, now, loading: projects.isLoading, error: projects.error,
    checking: !!keys.length && snapshots.isPending,
    partial: rows.some(r => r.unavailable),
    retry: () => { void projects.refetch(); if (keys.length) void snapshots.refetch() },
  }
}
