import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, notification, Space } from 'antd'
import { Link } from 'react-router-dom'
import { api, type DocumentTask } from './api'
import { useAuth } from './auth'
import { taskActive } from './projectNavigation'
import { taskMessageLabel } from './uiLabels'
import { documentTaskAction, documentTaskUrl, newlyFinished } from './documentTaskModel'

export { documentTaskUrl, documentTaskPercent, documentTaskElapsed } from './documentTaskModel'

type TaskContext = {
  tasks: DocumentTask[]
  loading: boolean
  error: Error | null
  trackTask: (taskId: string) => void
  refreshTasks: () => void
  markRead: (ids: string[]) => void
  unread: DocumentTask[]
}
const Context = createContext<TaskContext | null>(null)
const empty: DocumentTask[] = []
const offline = new Error('网络已断开')

export function useDocumentTasks() {
  const state = useContext(Context)
  if (!state) throw new Error('DocumentTaskProvider is required')
  return state
}

// 本地只保留已读任务编号，进度、企业和文件信息均由登录后的接口恢复。
function loadRead(key: string): string[] {
  try {
    const ids = JSON.parse(localStorage.getItem(key) || '[]')
    if (Array.isArray(ids)) return ids.filter(id => typeof id === 'string')
  } catch { /* 禁用存储时仍可在本次会话中标记已读。 */ }
  return []
}

export function DocumentTaskProvider({ children }: { children: ReactNode }) {
  const user = useAuth(s => s.user)
  const qc = useQueryClient()
  const [notice, holder] = notification.useNotification({ placement: 'topRight', top: 76, maxCount: 3 })
  const readKey = 'jinbang.documentTasks.read.' + user?.id
  const [read, setRead] = useState(() => loadRead(readKey))
  const markRead = useCallback((ids: string[]) => {
    setRead(current => ids.some(id => !current.includes(id))
      ? Array.from(new Set([...ids, ...current])).slice(0, 300) : current)
  }, [])
  useEffect(() => {
    try { localStorage.setItem(readKey, JSON.stringify(read)) } catch { /* 仅本次会话有效 */ }
  }, [readKey, read])
  useEffect(() => {
    const sync = (e: StorageEvent) => { if (e.key === readKey) markRead(loadRead(readKey)) }
    window.addEventListener('storage', sync)
    return () => window.removeEventListener('storage', sync)
  }, [markRead, readKey])

  const previous = useRef<DocumentTask[]>()
  const submitted = useRef(new Set<string>())
  const query = useQuery({
    queryKey: ['document-tasks', user?.id],
    queryFn: async ({ signal }) => (await api.documentTasks(signal)).tasks,
    enabled: !!user && !user.must_change_password,
    refetchInterval: q => {
      if (q.state.error) return 5000
      return submitted.current.size || q.state.data?.some(t => taskActive(t.status)) ? 2500 : 30000
    },
    refetchOnWindowFocus: true,
    gcTime: 0,
  })
  const { refetch } = query
  const refreshTasks = useCallback(() => { void refetch() }, [refetch])
  const trackTask = useCallback((id: string) => {
    submitted.current.add(id)
    refreshTasks()
  }, [refreshTasks])
  const tasks = query.data ?? empty
  const unread = tasks.filter(t => t.mine && !taskActive(t.status) && !read.includes(t.id))

  useEffect(() => {
    if (!query.data) return
    const finished = newlyFinished(tasks, previous.current, submitted.current)
    // 其他成员已完成的任务不在个人历史列表里，离开活动列表后也要刷新项目。
    const changed = new Set(finished.map(t => t.project_id))
    for (const prior of previous.current ?? []) {
      if (taskActive(prior.status) && !tasks.some(t => t.id === prior.id)) changed.add(prior.project_id)
    }
    previous.current = tasks
    for (const task of tasks) submitted.current.delete(task.id)
    if (!changed.size) return
    void qc.invalidateQueries({ queryKey: ['projects'] })
    for (const projectId of changed) {
      for (const key of ['workflow', 'project-detail', 'preparation', 'requirements', 'qualification']) {
        void qc.invalidateQueries({ queryKey: [key, projectId] })
      }
    }
    for (const task of finished) {
      if (!task.mine) continue
      const failed = task.status === 'failed'
      notice.open({
        key: task.id, type: failed ? 'error' : 'success', duration: failed ? 10 : 7,
        message: failed ? '投标文件生成失败' : '投标文件草稿已生成',
        description: <div style={{ overflowWrap: 'anywhere' }}>
          {[task.project_name, task.profile, task.package_label].filter(Boolean).join(' · ')}
          {failed && <div>{taskMessageLabel(task.message)}</div>}
        </div>,
        actions: <Space>
          <Button size="small" type="text" onClick={() => notice.destroy(task.id)}>稍后查看</Button>
          <Link to={documentTaskUrl(task)} onClick={() => { markRead([task.id]); notice.destroy(task.id) }}>
            {documentTaskAction(task)}
          </Link>
        </Space>,
      })
    }
  }, [query.data, tasks, qc, notice, markRead])

  return <Context.Provider value={{ tasks, loading: query.isLoading, error: query.isPaused ? offline : query.error,
    trackTask, refreshTasks, markRead, unread }}>
    {holder}
    {children}
  </Context.Provider>
}
