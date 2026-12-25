import { createContext, useContext, useLayoutEffect, useRef, useState, type MutableRefObject, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { projectReturnTo } from '../projectNavigation'
import type { AnalysisSelection } from './analyticsModel'

type View = { search: string; page: number; analysis?: AnalysisSelection }
type Snapshot = { key: string; params: string; view: View }
const Memory = createContext<MutableRefObject<Snapshot | undefined> | null>(null)

// 只在本次登录中暂存视图。搜索词、成员和图表选择不进 URL，也不缓存业务数据。
export function DashboardHistory({ children }: { children: ReactNode }) {
  const last = useRef<Snapshot>()
  const { pathname, search } = useLocation()
  useLayoutEffect(() => {
    if (pathname === '/' || pathname.startsWith('/projects/')) return
    if (pathname.startsWith('/kb/') && projectReturnTo(new URLSearchParams(search).get('returnTo'))) return
    last.current = undefined
  }, [pathname, search])
  return <Memory.Provider value={last}>{children}</Memory.Provider>
}

export function useDashboardView() {
  const memory = useContext(Memory)!
  const { key, search: params, state } = useLocation()
  const [view, setView] = useState<View>(() => {
    const saved = memory.current
    return saved && (saved.key === key || saved.key === state?.dashboardKey)
      ? saved.view : { search: '', page: 1 }
  })
  useLayoutEffect(() => { memory.current = { key, params, view } }, [memory, key, params, view])
  return { ...view, update: (change: Partial<View>) => setView(v => ({ ...v, ...change })) }
}

export function useDashboardReturn() {
  const saved = useContext(Memory)?.current
  const nav = useNavigate()
  const label = saved?.view.analysis ? '返回项目分析'
    : saved && (saved.params || saved.view.search || saved.view.page > 1) ? '返回工作台' : '全部投标项目'
  return { label, go: () => nav({ pathname: '/', search: saved?.params }, { state: { dashboardKey: saved?.key } }) }
}
