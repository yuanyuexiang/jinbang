import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Alert, Badge, Button, Drawer, Empty, Input, Modal, Segmented, Spin, Tag, Tooltip } from 'antd'
import { ArrowRightOutlined, BellOutlined, DatabaseOutlined, FileSearchOutlined, SearchOutlined } from '@ant-design/icons'
import { api } from '../api'
import { useAuth } from '../auth'
import { priorities, searchRows, type DashboardRow } from './model'
import { useDashboard } from './useDashboard'
import './dashboard.css'

type Overlay = 'search' | 'tasks' | null
const Context = createContext<(ReturnType<typeof useDashboard> & {
  open: (overlay: Overlay) => void; overlay: Overlay
}) | null>(null)
export function useWorkspaceIndex() {
  const index = useContext(Context)
  if (!index) throw new Error('DashboardProvider is required')
  return index
}

export function DashboardProvider({ children }: { children: ReactNode }) {
  const [overlay, open] = useState<Overlay>(null)
  const { pathname } = useLocation()
  const user = useAuth(s => s.user)
  const enabled = !!user && !user.must_change_password
  const data = useDashboard(enabled && (pathname === '/' || !!overlay))
  useEffect(() => {
    if (!enabled) return
    const shortcut = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        open('search')
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [enabled])
  useEffect(() => open(null), [pathname])
  return <Context.Provider value={{ ...data, open, overlay }}>{children}</Context.Provider>
}

export function DashboardTools() {
  const { rows, overlay, open, checking, loading, error, partial, retry } = useWorkspaceIndex()
  const { pathname } = useLocation()
  const count = pathname === '/' ? priorities(rows).length : 0
  const close = () => open(null)
  return <>
    <button className="jb-find" onClick={() => open('search')} aria-label="全局搜索">
      <SearchOutlined /><span>搜索项目、企业或待办</span><kbd>{/Mac/.test(navigator.platform) ? '⌘' : 'Ctrl'} K</kbd>
    </button>
    <Tooltip title="待办中心">
      <Button aria-label="待办中心" type="text" onClick={() => open('tasks')}>
        <Badge count={count} size="small" offset={[3, -2]}><BellOutlined style={{ fontSize: 19 }} /></Badge>
      </Button>
    </Tooltip>
    {overlay === 'search' && <GlobalSearch onClose={close} />}
    {overlay === 'tasks' && <Drawer open title="待办中心" onClose={close} width="min(560px, 100vw)">
      {error || partial ? <Alert type="warning" showIcon message="部分状态暂不可用，请进入项目核对"
        action={<Button onClick={retry} size="small">重试</Button>} /> : null}
      <TaskList rows={priorities(rows)} loading={loading || checking} onClose={close} />
    </Drawer>}
  </>
}

function GlobalSearch({ onClose }: { onClose: () => void }) {
  const [query, setQuery] = useState('')
  const { rows, loading, error, checking, partial } = useWorkspaceIndex()
  const profiles = useQuery({ queryKey: ['profiles'], queryFn: api.profiles })
  const hits = searchRows(rows, query)
  const companies = profiles.data?.filter(c => c.name.toLowerCase().includes(query.trim().toLowerCase())) ?? []
  return <Modal open title="全局搜索" onCancel={onClose} footer={null} width={630}>
    <Input autoFocus size="large" prefix={<SearchOutlined />} allowClear value={query}
      placeholder="输入项目名、批次、包号、负责人、待办或企业" onChange={e => setQuery(e.target.value)} />
    <div className="jb-search-results">
      {(loading || checking || profiles.isLoading) && <Spin size="small" />}
      {(error || partial || profiles.isError) && <Alert type="warning" message="部分搜索数据暂不可用" />}
      <h4>投标项目与待办 · {hits.length}</h4>
      {hits.map(r => <Link key={r.project.id} to={r.url} onClick={onClose}>
        <FileSearchOutlined /><span>{r.title}<small>{[r.project.batch_no, r.target?.label, r.target?.profile, r.reason].filter(Boolean).join(' · ')}</small></span>
        <ArrowRightOutlined />
      </Link>)}
      <h4>企业资料 · {companies.length}</h4>
      {companies.map(c => <Link key={c.name} to={`/kb/${encodeURIComponent(c.name)}`} onClick={onClose}>
        <DatabaseOutlined /><span>{c.name}</span><ArrowRightOutlined /></Link>)}
      {!loading && !profiles.isLoading && !hits.length && !companies.length && <Empty description="未找到匹配内容" />}
    </div>
  </Modal>
}

function TaskList({ rows, loading, onClose }: { rows: DashboardRow[]; loading: boolean; onClose: () => void }) {
  const id = useAuth(s => s.user?.id)
  const [mine, setMine] = useState(false)
  const items = rows.filter(r => !mine || r.project.assignee?.id === id)
  return <div className="jb-task-list">
    <Segmented options={['全部待办', '我负责的']} onChange={v => setMine(v === '我负责的')} />
    <p>按项目汇总临期、风险与待核对事项。已递交项目不计入。</p>
    {loading && <Spin size="small" />}
    {!loading && !items.length && <Empty description="暂无待办" />}
    {items.map(r => <Link to={r.url} onClick={onClose} key={r.project.id}>
      <strong>{r.title}</strong>
      <span>{[r.target?.profile, r.target?.label, r.reason].filter(Boolean).join(' · ')}</span>
      <div><Tag color={r.deadline.overdue ? 'default' : r.deadline.dueSoon ? 'orange' : 'blue'}>{r.project.deadline || '截止时间待核对'}</Tag>
        {r.action} <ArrowRightOutlined /></div>
    </Link>)}
  </div>
}
