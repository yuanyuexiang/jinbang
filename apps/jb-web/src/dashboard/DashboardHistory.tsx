import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from 'react'
import { useLocation, useNavigate, useNavigationType } from 'react-router-dom'
import { projectReturnTo } from '../projectNavigation'
import type { AnalysisSelection } from './analyticsModel'
import { isWorkspaceIndex } from './home'
import { projectPageSizes } from './projectPagination'

type View = { search: string; page: number; pageSize: number; analysis?: AnalysisSelection }
type IndexPath = '/dashboard' | '/projects'
type OverviewOrigin = { key: string; params: string }
type Snapshot = {
  key: string; path: IndexPath; params: string; view: View; scroll: number; overview?: OverviewOrigin
}
type History = { last?: Snapshot; pages: Map<string, Snapshot> }
const Memory = createContext<History | null>(null)

// 以浏览器历史条目区分多次下钻。只暂存最近 20 个视图，不缓存项目数据。
const maxViews = 20
export function DashboardHistory({ children }: { children: ReactNode }) {
  const [memory] = useState<History>(() => ({ pages: new Map() }))
  const { pathname, search } = useLocation()
  useLayoutEffect(() => {
    if (isWorkspaceIndex(pathname) || pathname.startsWith('/projects/')) return
    if (pathname.startsWith('/kb/') && projectReturnTo(new URLSearchParams(search).get('returnTo'))) return
    memory.last = undefined
    memory.pages.clear()
  }, [memory, pathname, search])
  return <Memory.Provider value={memory}>{children}</Memory.Provider>
}

export function useDashboardView() {
  const memory = useContext(Memory)!
  const { pathname, key, search: params, state } = useLocation()
  const path: IndexPath = pathname.toLowerCase().startsWith('/dashboard') ? '/dashboard' : '/projects'
  const overview: OverviewOrigin | undefined = state?.overview
  const action = useNavigationType()
  const restore = (): { key: string; view: View; scroll: number } => {
    const saved = memory.pages.get(key) ?? memory.pages.get(state?.dashboardKey)
    const entry = saved?.path === path ? saved : undefined
    const view = entry?.view ?? { search: '', page: 1, pageSize: projectPageSizes[0] }
    return { key, view, scroll: entry?.scroll ?? 0 }
  }
  const [entry, setEntry] = useState(restore)
  // 同一列表内换筛选使用 replace，保留刚输入的关键词。后退和前进恢复各自的视图。
  if (entry.key !== key) setEntry(action === 'REPLACE' ? { ...entry, key } : restore())

  useLayoutEffect(() => {
    const snapshot = { key, path, params, view: entry.view, overview, scroll: 0 }
    memory.last = snapshot
    memory.pages.delete(key)
    memory.pages.set(key, snapshot)
    if (memory.pages.size > maxViews) memory.pages.delete(memory.pages.keys().next().value!)
    return () => { snapshot.scroll = window.scrollY }
  }, [memory, path, key, params, entry.view, overview])
  useLayoutEffect(() => { window.scrollTo(0, entry.scroll) }, [entry.scroll])
  const update = (change: Partial<View>) => setEntry(e => ({ ...e, view: { ...e.view, ...change } }))
  return { ...entry.view, overview, update }
}

export function useDashboardReturn() {
  const saved = useContext(Memory)?.last
  const nav = useNavigate()
  const label = saved?.path === '/dashboard' ? '返回投标总览'
    : saved?.view.analysis ? '返回项目分析'
    : saved ? '返回投标项目' : '全部投标项目'
  return { label, go: () => nav({ pathname: saved?.path ?? '/projects', search: saved?.params ?? '?scope=all' },
    { state: { dashboardKey: saved?.key, overview: saved?.overview } }) }
}
