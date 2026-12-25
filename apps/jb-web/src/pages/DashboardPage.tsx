import { Alert, Button, Empty, Segmented, Skeleton } from 'antd'
import { ArrowRightOutlined, PlusOutlined } from '@ant-design/icons'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth'
import { errorMessage } from '../uiLabels'
import { useWorkspaceIndex } from '../dashboard/DashboardTools'
import { useDashboardView } from '../dashboard/DashboardHistory'
import { overviewMine } from '../dashboard/home'
import { OverviewCharts } from '../dashboard/Analytics'
import { projectListUrl } from '../dashboard/analyticsModel'
import OverviewDeadlines from '../dashboard/OverviewDeadlines'
import PriorityPanel from '../dashboard/PriorityPanel'
import ProjectMetrics from '../dashboard/ProjectMetrics'
import { dashboardResults } from '../dashboard/model'

const today = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: 'long', day: 'numeric', weekday: 'long',
})

export default function DashboardPage() {
  const { rows, now, loading, checking, partial, error, retry, open } = useWorkspaceIndex()
  const user = useAuth(s => s.user)
  const nav = useNavigate()
  const { key, search } = useLocation()
  const [params, setParams] = useSearchParams()
  useDashboardView()
  const mine = overviewMine(params.get('owner'), user?.role)
  const period = params.get('period') === '30' ? 30 : 7
  const change = (field: string, value: string) => {
    const next = new URLSearchParams(params)
    next.set(field, value)
    setParams(next, { replace: true })
  }
  const projects = (url: string) => nav(url, { state: { overview: { key, params: search } } })
  const create = () => projects('/projects?new=1')
  const { visible, focus } = dashboardResults(rows, {
    scope: 'active', metric: 'total', search: '', owner: mine ? user?.id : undefined,
  })
  const first = !rows.length && !loading && !error
  return <div className="jb-home jb-overview">
    <header className="jb-home-title">
      <div className="jb-overview-title"><h1>投标总览</h1><span>{today.format(now)}</span></div>
      {!first && <div className="jb-filters">
        <Segmented value={mine ? 'me' : 'all'} onChange={v => change('owner', v)}
          options={[{ label: '全部在投', value: 'all' }, { label: '我负责的', value: 'me' }]} />
      </div>}
      <div className="jb-home-tools">
        <Button type="primary" icon={<PlusOutlined />} onClick={create}>新建项目</Button>
      </div>
    </header>
    {error && <Alert showIcon type="error" message="投标总览更新失败" description={errorMessage(error)}
      action={<Button onClick={retry}>重新加载</Button>} />}
    {partial && <Alert showIcon type="warning" message="部分采购包状态暂时无法核实，风险和待办统计可能不完整。"
      action={<Button onClick={retry}>重试</Button>} />}
    {loading ? <Skeleton active paragraph={{ rows: 8 }} /> : first ? (
      <section className="jb-panel jb-overview-empty">
        <Empty description="还没有投标项目。上传采购文件后，即可查看截止日程、风险和办理进度。">
          <Button type="primary" onClick={create}>导入采购文件</Button>
        </Empty>
      </section>
    ) : !!rows.length && <>
      <ProjectMetrics rows={visible} checking={checking}
        onSelect={metric => projects(projectListUrl({ mine, metric }))} />
      {!visible.length ? <section className="jb-panel jb-overview-empty">
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={mine ? '当前没有由我负责的在投项目' : '当前没有在投项目'}>
          {mine ? <Button onClick={() => change('owner', 'all')}>查看全部在投</Button>
            : <Button onClick={() => projects('/projects?scope=all')}>查看全部项目</Button>}
        </Empty>
      </section> : checking ? <Skeleton active paragraph={{ rows: 6 }} /> : <>
        {focus.length > 0 ? <PriorityPanel items={focus} onTasks={() => open('tasks', mine)} />
          : <div className="jb-panel jb-overview-quiet">
            <span>{partial ? '部分项目状态待核实' : '当前没有优先待办'}</span>
            <Button type="link" onClick={() => projects(projectListUrl({ mine }))}>查看在投项目 <ArrowRightOutlined /></Button>
          </div>}
        <OverviewCharts rows={visible} period={period} now={now} onPeriod={n => change('period', String(n))}
          onSelect={group => projects(projectListUrl({ mine, group: group.key }))}
          deadlines={<OverviewDeadlines rows={visible}
            onDue={() => projects(projectListUrl({ mine, metric: 'due' }))} />} />
      </>}
    </>}
  </div>
}
