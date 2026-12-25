import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Empty, Input, Progress, Segmented, Skeleton, Spin, Upload, message } from 'antd'
import { AppstoreOutlined, ArrowRightOutlined, BarChartOutlined, ClockCircleOutlined, FileTextOutlined,
  InboxOutlined, OrderedListOutlined, PlusOutlined, ReloadOutlined, SearchOutlined, ThunderboltFilled,
  UserSwitchOutlined, WarningOutlined } from '@ant-design/icons'
import { api } from '../api'
import { useAuth } from '../auth'
import { errorMessage, taskMessageLabel } from '../uiLabels'
import { projectUrl, taskFinished } from '../projectNavigation'
import { useTask } from '../useTask'
import { useWorkspaceIndex } from '../dashboard/DashboardTools'
import { Board, ProjectList } from '../dashboard/ProjectViews'
import Analytics from '../dashboard/Analytics'
import { filterRows, priorities, searchRows, type Metric, type Scope } from '../dashboard/model'

const stats = [
  { key: 'total', title: '在投项目', icon: FileTextOutlined, hint: '当前搜索范围内的项目总数。在投项目包括已递交、待结果的项目。' },
  { key: 'due', title: '7 天内截止', icon: ClockCircleOutlined, hint: '未来 168 小时内截止且尚未递交的项目。' },
  { key: 'risk', title: '存在风险', icon: WarningOutlined, hint: '解析失败，或至少一个包存在采购信息、文件或审查阻断。' },
  { key: 'human', title: '待人工确认', icon: UserSwitchOutlined, hint: '采购信息、拟实施响应等需要人工核对或重新确认。' },
  { key: 'regenerate', title: '待重新生成', icon: ReloadOutlined, hint: '至少一个包的生成依据或文件已变化，需要更新标书。' },
] as const
const scopes: { label: string; value: Scope }[] = [
  { label: '在投项目', value: 'active' }, { label: '已结束', value: 'closed' }, { label: '全部', value: 'all' },
]

function ImportPanel({ expanded }: { expanded: boolean }) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const upload = useMutation({
    mutationFn: api.upload,
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['projects'] }) },
    onError: e => message.error(errorMessage(e)),
  })
  const { data: task, error: taskError } = useTask(upload.data?.task_id, 1500)
  const busy = upload.isPending || (!!upload.data && !taskFinished(task?.status))
  useEffect(() => {
    if (!task || !taskFinished(task.status)) return
    void qc.invalidateQueries({ queryKey: ['projects'] })
    if (task.status === 'done') {
      message.success('采购文件已读取，请核对采购信息')
      nav(projectUrl(task.project_id, 'trm'))
    }
  }, [task, nav, qc])
  if (!expanded && !busy && task?.status !== 'failed') return null
  return <section className="project-import jb-import">
    {expanded && <Upload.Dragger accept=".zip" disabled={busy} showUploadList={false}
      beforeUpload={(file, files) => {
        if (files.length > 1) { if (file === files[0]) message.warning('一次请上传一个 ZIP 压缩包') }
        else upload.mutate(file)
        return false
      }}>
      <p className="ant-upload-drag-icon"><InboxOutlined /></p>
      <p className="project-import-title">拖入采购文件压缩包，或点击上传</p>
      <p className="project-import-description">支持整批项目或单个采购包的 ZIP 文件，自动识别采购要求和关键日期</p>
    </Upload.Dragger>}
    {upload.isPending && <p role="status">正在上传 {upload.variables.name}…</p>}
    {taskError && <Alert showIcon type="warning" message="暂时无法获取解析进度，正在重试" description={errorMessage(taskError)} />}
    {task && <div role="status"><Progress percent={Math.round(task.progress * 100)}
      status={task.status === 'failed' ? 'exception' : task.status === 'done' ? 'success' : 'active'} />
      {taskMessageLabel(task.message)}
      {task.status === 'failed' && <Button type="link" onClick={() => upload.reset()}>关闭提示</Button>}
    </div>}
  </section>
}

export default function ProjectsPage() {
  const { rows, loading, checking, partial, retry, error, open } = useWorkspaceIndex()
  const uid = useAuth(s => s.user?.id)
  const [params, setParams] = useSearchParams()
  const [showUpload, setShowUpload] = useState(false)
  const [analysis, setAnalysis] = useState(false)
  const [search, setSearch] = useState('')
  const scope = scopes.find(s => s.value === params.get('scope'))?.value ?? 'active'
  const metric: Metric = scope === 'closed' ? 'total' : stats.find(s => s.key === params.get('filter'))?.key ?? 'total'
  const board = params.get('view') === 'board'
  const mine = params.get('owner') === 'me'
  const set = (fields: Record<string, string>) => setParams(current => {
    const next = new URLSearchParams(current)
    for (const [key, value] of Object.entries(fields)) value ? next.set(key, value) : next.delete(key)
    return next
  }, { replace: true })

  const first = !rows.length && !loading && !error
  const matching = searchRows(rows.filter(r =>
    (scope === 'all' || r.project.active === (scope === 'active')) &&
    (!mine || r.project.assignee?.id === uid)), search)
  const visible = filterRows(matching, metric)
  const attention = priorities(visible)
  const activeTitle = scope === 'active' ? '在投项目' : scope === 'closed' ? '已结束项目' : '全部项目'
  return <div className="jb-home">
    <header className="jb-home-title">
      <h1>投标工作台</h1>
      <div>
        <Button icon={<BarChartOutlined />} onClick={() => setAnalysis(true)}>项目分析</Button>
        {!first && <Button type="primary" icon={<PlusOutlined />} aria-expanded={showUpload}
          onClick={() => setShowUpload(!showUpload)}>{showUpload ? '收起上传' : '新建项目'}</Button>}
      </div>
    </header>
    <ImportPanel expanded={showUpload || first} />
    {error && <Alert type="error" showIcon message="项目列表更新失败" description={errorMessage(error)}
      action={<Button onClick={retry}>重新加载</Button>} />}
    {partial && scope !== 'closed' && <Alert type="warning" showIcon message="部分采购包状态暂时无法核实，风险和待办统计可能不完整。"
      action={<Button onClick={retry} size="small">重试</Button>} />}
    {loading ? <Skeleton active paragraph={{ rows: 6 }} /> : !first && <>
      <div className="jb-filters">
        <Segmented options={scopes} value={scope} onChange={v => set({ scope: v, filter: '' })} />
        <Button size="small" aria-pressed={mine} type={mine ? 'primary' : 'text'}
          onClick={() => set({ owner: mine ? '' : 'me' })}>我负责的</Button>
        <Input aria-label="搜索投标项目" prefix={<SearchOutlined />} placeholder="搜索项目、批次、包号或负责人"
          allowClear value={search} onChange={e => setSearch(e.target.value)} />
      </div>
      {scope !== 'closed' && <div className="jb-stats">
        {stats.map(({ key, title, hint, icon: Icon }) => <button type="button" key={key} title={hint} className={`jb-stat-${key}`}
          aria-pressed={metric === key} onClick={() => set({ filter: metric === key || key === 'total' ? '' : key })}>
          <span><Icon /></span>
          <div>{key === 'total' ? activeTitle : title}<strong>{checking && !['total', 'due'].includes(key) ?
            '—' : filterRows(matching, key).length}</strong></div>
        </button>)}
      </div>}
      {attention.length > 0 && <section className="jb-panel jb-priority">
        <header><h2><ThunderboltFilled />优先处理</h2>
          <button onClick={() => open('tasks')}>全部待办 <ArrowRightOutlined /></button>
        </header>
        {attention.slice(0, 2).map(row =>
          <Link key={row.project.id} to={row.url}>
            <span className={`jb-deadline-tag jb-${row.deadline.tone}`} title={row.project.deadline}>
              {row.deadline.label}{row.deadline.dueSoon && !row.deadline.label.includes('分钟') && ' ' + row.project.deadline.slice(-5)}
            </span>
            <strong title={row.title}>{row.title}</strong>
            <span className="jb-priority-detail">{[row.target?.label, row.reason].filter(Boolean).join(' · ')}</span>
            <span className="jb-priority-action">{row.action} <ArrowRightOutlined /></span>
          </Link>)}
      </section>}
      <section className="jb-panel jb-projects">
        <header>
          <h2>{metric === 'total' ? '项目列表' : stats.find(s => s.key === metric)?.title}
            <span aria-live="polite">{visible.length}</span></h2>
          {checking && <Spin size="small" />}
          {metric !== 'total' && <Button type="link" size="small" onClick={() => set({ filter: '' })}>清除筛选</Button>}
          <Segmented size="small" value={board ? 'board' : 'list'} onChange={v => set({ view: v })}
            options={[{ value: 'list', icon: <OrderedListOutlined />, label: '列表' },
              { value: 'board', icon: <AppstoreOutlined />, label: '看板' }]} />
        </header>
        {!visible.length ? <Empty description={checking ? '正在核对各包状态' : '没有符合条件的项目'}>
          {!checking && <Button onClick={() => { setSearch(''); set({ scope: 'all', filter: '', owner: '' }) }}>查看全部项目</Button>}
        </Empty> : board ? <Board rows={visible} /> : <ProjectList key={params.toString() + search} rows={visible} />}
      </section>
    </>}
    {analysis && <Analytics rows={matching} onClose={() => setAnalysis(false)} />}
  </div>
}
