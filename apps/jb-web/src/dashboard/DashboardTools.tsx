import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Alert, Badge, Button, Drawer, Empty, Input, type InputRef, Modal, Segmented, Spin, Tabs, Tag, Tooltip } from 'antd'
import { ArrowRightOutlined, BellOutlined, DatabaseOutlined, FileSearchOutlined, SearchOutlined } from '@ant-design/icons'
import { api } from '../api'
import { useAuth } from '../auth'
import { priorities, searchRows, type DashboardRow } from './model'
import { isWorkspaceIndex, overviewMine } from './home'
import { useDashboard } from './useDashboard'
import { DocumentTaskButton, DocumentTaskList } from './DocumentTaskList'
import { useDocumentTasks } from '../documentTasks'
import { taskActive } from '../projectNavigation'
import './dashboard.css'
import './DashboardTools.css'

type Overlay = 'search' | 'tasks' | 'background'
type Panel = { overlay: Overlay; mine: boolean } | null
const Context = createContext<(ReturnType<typeof useDashboard> & {
  open: (overlay: Overlay | null, mine?: boolean) => void
  panel: Panel
}) | null>(null)
export function useWorkspaceIndex() {
  const index = useContext(Context)
  if (!index) throw new Error('DashboardProvider is required')
  return index
}

export function DashboardProvider({ children }: { children: ReactNode }) {
  const [panel, setPanel] = useState<Panel>(null)
  const open = useCallback((overlay: Overlay | null, mine = false) => {
    setPanel(overlay ? { overlay, mine } : null)
  }, [])
  const { pathname } = useLocation()
  const user = useAuth(s => s.user)
  const enabled = !!user && !user.must_change_password
  const data = useDashboard(enabled && (isWorkspaceIndex(pathname) || (!!panel && panel.overlay !== 'background')))
  useEffect(() => {
    if (!enabled) return
    const shortcut = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || e.altKey || e.shiftKey) return
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        open('search')
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [enabled, open])
  useEffect(() => open(null), [pathname, open])
  return <Context.Provider value={{ ...data, open, panel }}>{children}</Context.Provider>
}

export function DashboardTools() {
  const { rows, panel, open, checking, loading, error, partial, retry } = useWorkspaceIndex()
  const { tasks: documents, refreshTasks } = useDocumentTasks()
  const running = documents.filter(t => t.mine && taskActive(t.status)).length
  const { pathname, search } = useLocation()
  const user = useAuth(s => s.user)
  const index = isWorkspaceIndex(pathname)
  const owner = new URLSearchParams(search).get('owner')
  const scopeMine = index && (pathname.toLowerCase().startsWith('/dashboard')
    ? overviewMine(owner, user?.role) : owner === 'me')
  const mine = panel ? panel.mine : scopeMine
  const tasks = index || panel?.overlay === 'tasks'
    ? priorities(mine ? rows.filter(r => r.project.assignee?.id === user?.id) : rows) : []
  const close = () => open(null)
  return <>
    <button type="button" className="jb-find" onClick={() => open('search')} aria-label="全局搜索"
      aria-keyshortcuts="Control+k Meta+k" aria-haspopup="dialog" aria-expanded={panel?.overlay === 'search'} title="搜索项目、企业或待办">
      <SearchOutlined /><span>全局搜索</span><kbd>{/Mac/.test(navigator.platform) ? '⌘' : 'Ctrl'} K</kbd>
    </button>
    <DocumentTaskButton onOpen={() => { refreshTasks(); open('background', scopeMine) }} />
    <Tooltip title="待办中心">
      <Button aria-label="待办中心" type="text" onClick={() => open('tasks', scopeMine)}>
        <Badge count={index ? tasks.length : 0} size="small" offset={[3, -2]}><BellOutlined style={{ fontSize: 19 }} /></Badge>
      </Button>
    </Tooltip>
    {panel?.overlay === 'search' && <GlobalSearch onClose={close} />}
    {(panel?.overlay === 'tasks' || panel?.overlay === 'background') && <Drawer open title="任务中心" onClose={close}
      width="min(560px, 100vw)" styles={{ body: { paddingTop: 4 } }}>
      <Tabs activeKey={panel.overlay} destroyOnHidden onChange={key => {
        if (key === 'background') refreshTasks()
        open(key === 'tasks' ? 'tasks' : 'background', mine)
      }} items={[
        { key: 'background', label: running ? '后台任务 (' + running + ')' : '后台任务', children: <DocumentTaskList close={close} /> },
        { key: 'tasks', label: '业务待办', children: <>
          {error || partial ? <Alert type="warning" showIcon message="部分状态暂不可用，请进入项目核对"
            action={<Button onClick={retry} size="small">重试</Button>} /> : null}
          <TaskList rows={tasks} mine={mine} loading={loading || checking} onClose={close} />
        </> },
      ]} />
    </Drawer>}
  </>
}

function GlobalSearch({ onClose }: { onClose: () => void }) {
  const input = useRef<InputRef>(null)
  const [query, setQuery] = useState('')
  const { rows, loading, error, checking, partial } = useWorkspaceIndex()
  const profiles = useQuery({ queryKey: ['profiles'], queryFn: api.profiles })
  const hits = searchRows(rows, query)
  const companies = profiles.data?.filter(c => c.name.toLowerCase().includes(query.trim().toLowerCase())) ?? []
  const busy = loading || checking || profiles.isLoading
  const incomplete = !!error || partial || profiles.isError
  const navigateResults = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    const fromInput = event.target instanceof HTMLInputElement
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp' && !(fromInput && event.key === 'Enter')) return
    const links = Array.from(event.currentTarget.querySelectorAll<HTMLAnchorElement>('.jb-search-results a'))
    if (!links.length) return
    event.preventDefault()
    if (event.key === 'Enter' && query.trim() && links.length === 1 && !busy && !incomplete) {
      links[0].click()
      return
    }
    const index = links.indexOf(event.target as HTMLAnchorElement)
    const next = event.key === 'ArrowUp' ? (fromInput ? links.length - 1 : index - 1) : index + 1
    if (links[next]) links[next].focus()
    else input.current?.focus()
  }
  return <Modal open title="全局搜索" onCancel={onClose} footer={null} width={650} className="jb-search-dialog">
    <div onKeyDown={navigateResults}>
      <Input ref={input} autoFocus size="large" prefix={<SearchOutlined />} allowClear value={query}
        aria-label="搜索项目、企业或待办" placeholder="项目名、批次、包号、负责人、待办或企业"
        onChange={e => setQuery(e.target.value)} />
      <div className="jb-search-info">
        <span role="status">{busy ? <><Spin size="small" /> 正在搜索</> : `${hits.length} 个项目 · ${companies.length} 家企业`}</span>
        <span><kbd>↑</kbd> <kbd>↓</kbd> 选择　<kbd>Enter</kbd> 打开　<kbd>Esc</kbd> 关闭</span>
      </div>
      {incomplete && <Alert type="warning" message="部分搜索数据暂不可用" showIcon />}
      <div className="jb-search-results" aria-busy={busy}>
        {!!hits.length && <h4>投标项目与待办</h4>}
        {hits.map(r => <Link key={r.project.id} to={r.url} onClick={onClose}>
          <FileSearchOutlined /><span>{r.title}
            <small>{[r.project.batch_no, r.target?.label, r.target?.profile, r.project.assignee?.name, r.reason].filter(Boolean).join(' · ')}</small>
          </span>
          <span className="jb-search-action"><span>{r.action}</span><ArrowRightOutlined /></span>
        </Link>)}
        {!!companies.length && <h4>企业资料</h4>}
        {companies.map(c => <Link key={c.name} to={`/kb/${encodeURIComponent(c.name)}`} onClick={onClose}>
          <DatabaseOutlined /><span>{c.name}</span><ArrowRightOutlined />
        </Link>)}
        {!busy && !incomplete && !hits.length && !companies.length && <Empty description="未找到匹配内容" />}
      </div>
    </div>
  </Modal>
}

function TaskList({ rows, mine, loading, onClose }: {
  rows: DashboardRow[]; mine: boolean; loading: boolean; onClose: () => void
}) {
  const { open } = useWorkspaceIndex()
  return <div className="jb-task-list">
    <Segmented options={['全部待办', '我负责的']} value={mine ? '我负责的' : '全部待办'}
      onChange={v => open('tasks', v === '我负责的')} />
    <p>按项目汇总临期、风险与待核对事项。已递交项目不计入。</p>
    {loading && <Spin size="small" />}
    {!loading && !rows.length && <Empty description="暂无待办" />}
    {rows.map(r => <Link to={r.url} onClick={onClose} key={r.project.id}>
      <strong>{r.title}</strong>
      <span>{[r.target?.profile, r.target?.label, r.reason].filter(Boolean).join(' · ')}</span>
      <div><Tag color={r.deadline.overdue ? 'default' : r.deadline.dueSoon ? 'orange' : 'blue'}>{r.project.deadline || '截止时间待核对'}</Tag>
        {r.action} <ArrowRightOutlined /></div>
    </Link>)}
  </div>
}
