import { useEffect, type DragEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Empty, Input, Progress, Segmented, Select, Skeleton, Spin, Tabs, Upload, message } from 'antd'
import { AppstoreOutlined, ArrowLeftOutlined, BarChartOutlined, CloseOutlined, InboxOutlined,
  OrderedListOutlined, SearchOutlined } from '@ant-design/icons'
import { api } from '../api'
import { useAuth } from '../auth'
import { errorMessage, taskMessageLabel } from '../uiLabels'
import { projectUrl, taskFinished } from '../projectNavigation'
import { useTask } from '../useTask'
import { useWorkspaceIndex } from '../dashboard/DashboardTools'
import { Board, ProjectList } from '../dashboard/ProjectViews'
import Analytics from '../dashboard/Analytics'
import { metrics } from '../dashboard/ProjectMetrics'
import { overviewGroup } from '../dashboard/analyticsModel'
import { useDashboardView } from '../dashboard/DashboardHistory'
import { dashboardResults, lanes, type Metric, type Scope } from '../dashboard/model'

const scopes: { label: string; key: Scope }[] = [
  { label: '在投项目', key: 'active' }, { label: '已结束', key: 'closed' }, { label: '全部', key: 'all' },
]

function ImportPanel() {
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
  // 单选上传组件会在 beforeUpload 前只取拖入的第一个文件，需先检查整次拖放。
  const guardDrop = (event: DragEvent<HTMLElement>) => {
    const { files, items } = event.dataTransfer
    const count = event.type === 'drop' ? files.length : items.length
    if (!busy && count <= 1) return
    event.preventDefault()
    event.stopPropagation()
    if (event.type === 'drop') {
      message.warning(busy ? '请等待当前文件处理完成' : '一次请上传一个 ZIP 压缩包')
    }
  }
  return <section className="project-import" aria-label="导入采购文件"
    onDragOverCapture={guardDrop} onDropCapture={guardDrop}>
    <Upload.Dragger accept=".zip" disabled={busy} showUploadList={false}
      beforeUpload={file => {
        if (!file.name.toLowerCase().endsWith('.zip')) message.warning('请选择 ZIP 格式的采购文件压缩包')
        else upload.mutate(file)
        return Upload.LIST_IGNORE
      }}>
      <div className="project-import-content">
        <InboxOutlined className="project-import-icon" />
        <div>
          <p className="project-import-title">拖入采购文件压缩包，或<span>点击上传</span></p>
          <p className="project-import-description">支持整批项目或单个采购包的 ZIP 文件，自动识别采购要求和关键日期</p>
        </div>
      </div>
    </Upload.Dragger>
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
  const { rows, now, loading, checking, partial, retry, error } = useWorkspaceIndex()
  const uid = useAuth(s => s.user?.id)
  const [params, setParams] = useSearchParams()
  const { state } = useLocation()
  const { analysis, search, page, pageSize, overview, update } = useDashboardView()
  const activeScope = scopes.find(s => s.key === params.get('scope')) ?? scopes[0]
  const scope = activeScope.key
  const metric: Metric = scope === 'closed' ? 'total' : metrics.find(s => s.key === params.get('filter'))?.key ?? 'total'
  const board = params.get('view') === 'board'
  const mine = params.get('owner') === 'me'
  const set = (fields: Record<string, string>) => {
    if (!('view' in fields)) update({ page: 1 })
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(fields)) value ? next.set(key, value) : next.delete(key)
    setParams(next, { replace: true, state })
  }

  const first = !rows.length && !loading && !error
  const result = dashboardResults(rows, { scope, metric, search, owner: mine ? uid : undefined })
  const group = overviewGroup(result.visible, params.get('group'), lanes, now)
  const visible = group?.rows ?? result.visible
  const metricLabel = metric === 'total' ? '' : metrics.find(s => s.key === metric)?.title
  const range = [activeScope.label, mine && '我负责的', metricLabel, group?.label, search.trim() && `“${search.trim()}”`].filter(Boolean).join(' · ')
  const clear = () => {
    update({ search: '' })
    set({ scope: 'all', filter: '', owner: '', group: '' })
  }
  return <div className="jb-home jb-project-index">
    <ImportPanel />
    {!first && <Tabs className="jb-project-scopes" activeKey={scope} items={scopes}
      onChange={scope => set({ scope, filter: '', group: '' })}
      tabBarExtraContent={<Button aria-pressed={mine} type={mine ? 'primary' : 'default'}
        onClick={() => set({ owner: mine ? '' : 'me', group: '' })}>我负责的</Button>} />}
    {(overview || group) && <div className="jb-project-origin">
      {overview && <Link to={{ pathname: '/dashboard', search: overview.params }}
        state={{ dashboardKey: overview.key }}><ArrowLeftOutlined /> 返回投标总览</Link>}
      {group && <button type="button" onClick={() => set({ group: '' })} aria-label={`清除分组筛选，${group.label}`}>
        {group.label} <CloseOutlined />
      </button>}
    </div>}
    {error && <Alert type="error" showIcon message="项目列表更新失败" description={errorMessage(error)}
      action={<Button onClick={retry}>重新加载</Button>} />}
    {partial && scope !== 'closed' && <Alert type="warning" showIcon message="部分采购包状态暂时无法核实，风险和待办统计可能不完整。"
      action={<Button onClick={retry} size="small">重试</Button>} />}
    {loading ? <Skeleton active paragraph={{ rows: 6 }} /> : !first && (
      <section className="jb-panel jb-projects">
        <header>
          <h2>{board ? '项目看板' : '项目列表'}<span aria-live="polite">{visible.length}</span></h2>
          {checking && <Spin size="small" />}
          <Button icon={<BarChartOutlined />} onClick={() => update({ analysis: { period: 7 } })}>项目分析</Button>
        </header>
        <div className="jb-project-toolbar">
          <Input aria-label="搜索投标项目" prefix={<SearchOutlined />} placeholder="筛选项目、批次、包号或负责人"
            allowClear value={search} onChange={e => update({ search: e.target.value, page: 1 })} />
          {scope !== 'closed' && <Select className="jb-metric-filter" aria-label="按指标筛选项目"
            value={metric} onChange={value => set({ filter: value === 'total' ? '' : value })}
            options={metrics.map(s => ({ label: s.key === 'total' ? '全部指标' : s.title, value: s.key }))} />}
          <Segmented value={board ? 'board' : 'list'} onChange={v => set({ view: v })}
            options={[{ value: 'list', icon: <OrderedListOutlined />, label: '列表' },
              { value: 'board', icon: <AppstoreOutlined />, label: '看板' }]} />
        </div>
        {!visible.length ? <Empty description={checking ? '正在核对各包状态' : '没有符合条件的项目'}>
          {!checking && <Button onClick={clear}>查看全部项目</Button>}
        </Empty> : board ? <Board rows={visible} allRows={rows} />
          : <ProjectList rows={visible} page={page} pageSize={pageSize}
              onPage={(page, pageSize) => update({ page, pageSize })} />}
      </section>
    )}
    {analysis && <Analytics rows={visible} range={range} selection={analysis} loading={loading || checking}
      incomplete={!!error || partial} onChange={analysis => update({ analysis })}
      onClose={() => update({ analysis: undefined })} />}
  </div>
}
