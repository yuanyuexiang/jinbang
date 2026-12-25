import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Alert, Button, Drawer, Empty, Segmented, Skeleton, Tooltip } from 'antd'
import { RightOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { lanes, type DashboardRow } from './model'
import { analysisDetail, dailyProjects, workload, type AnalysisSelection, type Group, type Period } from './analyticsModel'
import './Analytics.css'

const colors = ['#c89644', '#4071b4', '#213d63', '#218170', '#87acd6', '#a4afbd']
const periods: { label: string; value: Period }[] = [{ label: '近 7 天', value: 7 }, { label: '近 30 天', value: 30 }]
type ChartProps = { groups: Group[]; active?: string; select: (group: Group) => void; overview?: boolean }

function Trend({ groups, active, select, overview }: ChartProps) {
  const fillId = useId()
  const peak = Math.max(2, Math.ceil(Math.max(...groups.map(g => g.rows.length)) / 2) * 2)
  const points = groups.map((g, i) => ({
    x: i * 100 / (groups.length - 1), y: 100 - g.rows.length * 100 / peak,
  }))
  const line = points.map(({ x, y }) => x + ',' + y).join(' ')
  return <div className="jb-trend">
    {[peak, peak / 2, 0].map((tick, i) =>
      <span className="jb-trend-grid" key={tick} style={{ top: i * 50 + '%' }}><span>{tick}</span></span>)}
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id={fillId} x2="0" y2="1">
        <stop stopColor="#2165e8" stopOpacity=".18" />
        <stop offset="1" stopColor="#2165e8" stopOpacity=".02" />
      </linearGradient></defs>
      <polygon points={`0,100 ${line} 100,100`} fill={`url(#${fillId})`} />
      <polyline fill="none" points={line} stroke="#2165e8" strokeWidth="2.5"
        vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
    {groups.map((g, i) => {
      const label = `${g.label} 新增 ${g.rows.length} 个项目`
      const step = groups.length === 7 ? 1 : 6
      const last = i === groups.length - 1
      const minor = !last && i % (step * 2) !== 0
      return <div key={g.key} className="jb-trend-date" style={{
        left: points[i].x + '%', width: `min(44px, ${100 / (groups.length - 1)}%)`,
      }}>
        <Tooltip title={label} trigger={['hover', 'focus']}>
          <button type="button" aria-label={label} aria-pressed={overview ? undefined : active === g.key}
            onClick={() => select(g)}>
            <i style={{ top: points[i].y + '%' }} />
          </button>
        </Tooltip>
        {(last || i % step === 0) && <span className={minor ? 'jb-trend-minor' : ''}>{g.label}</span>}
      </div>
    })}
  </div>
}

function Stages({ groups, active, select, overview }: ChartProps) {
  const total = groups.reduce((sum, g) => sum + g.rows.length, 0)
  let offset = 0
  return <div className="jb-stages">
    <div className="jb-stages-ring">
      <svg viewBox="0 0 120 120" aria-hidden="true">
        {!total && <circle cx="60" cy="60" r="48" fill="none" stroke="#edf2fa" strokeWidth="15" />}
        {!!total && groups.map((g, i) => {
          const length = g.rows.length / total * 100
          const start = offset
          offset += length
          return length > 0 && <circle key={g.key} cx="60" cy="60" r="48" pathLength="100"
            fill="none" stroke={colors[i]} strokeWidth={active === g.key ? 19 : 15}
            strokeDasharray={`${length} ${100 - length}`} strokeDashoffset={-start}
            onClick={() => select(g)}><title>{g.label} · {g.rows.length} 个</title></circle>
        })}
      </svg>
      {overview ? <button className="jb-stages-total" type="button"
        onClick={() => select({ key: 'total', label: '在投项目', rows: groups.flatMap(g => g.rows) })}>
        <b>{total}</b>在投项目
      </button> : <span><b>{total}</b>项目总数</span>}
    </div>
    <div className="jb-stages-legend">{groups.map((g, i) => <button type="button" key={g.key}
      aria-pressed={overview ? undefined : active === g.key} disabled={!overview && !g.rows.length} onClick={() => select(g)}>
      <i style={{ background: colors[i] }} />{g.label}<b>{g.rows.length}</b>
    </button>)}</div>
  </div>
}

function Owners({ groups, active, select, overview }: ChartProps) {
  const max = Math.max(...groups.map(g => g.rows.length))
  if (!max && !overview) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待办项目" />
  return <div className="jb-owners">
    {groups.map(g => <button type="button" key={g.key} aria-pressed={overview ? undefined : active === g.key}
      disabled={!overview && !g.rows.length} onClick={() => select(g)}>
      <span title={g.label}>{g.label}</span>
      <i><i style={{ width: max ? g.rows.length / max * 100 + '%' : '0%' }} /></i>
      <b>{g.rows.length}</b>
    </button>)}
    {!max && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待办项目" />}
  </div>
}

function chartGroups(rows: DashboardRow[], period: Period, now?: number) {
  return {
    days: dailyProjects(rows, period, now),
    stages: lanes.map(lane => ({ key: lane, label: lane, rows: rows.filter(r => r.lane === lane) })),
    owners: workload(rows),
  }
}

interface OverviewProps {
  rows: DashboardRow[]
  period: Period
  now?: number
  onPeriod: (period: Period) => void
  onSelect: (group: Group) => void
  deadlines: ReactNode
}

export function OverviewCharts({ rows, period, now, onPeriod, onSelect, deadlines }: OverviewProps) {
  const { days, stages, owners } = chartGroups(rows, period, now)
  const recent = days.flatMap(group => group.rows)
  const recentLabel = `近 ${period} 天新增`
  return <div className="jb-overview-charts">
    {deadlines}
    <section className="jb-panel jb-chart-card" aria-label="阶段分布">
      <header><h2>阶段分布</h2><small>每个项目计一次</small></header>
      <Stages groups={stages.filter(g => g.key !== '已结束')} select={onSelect} overview />
    </section>
    <section className="jb-panel jb-chart-card" aria-label="新增项目">
      <header>
        <h2>新增项目
          <button type="button" className="jb-trend-total" aria-label={`${recentLabel} ${recent.length} 个项目`}
            onClick={() => onSelect({ key: `recent-${period}`, label: recentLabel, rows: recent })}>
            {recent.length}<RightOutlined />
          </button>
        </h2>
        <Segmented<Period> options={periods} value={period} onChange={onPeriod} />
      </header>
      <Trend groups={days} select={onSelect} overview />
      {period === 30 && <select className="jb-trend-picker" aria-label="按新增日期查看项目" value=""
        onChange={event => {
          const group = days.find(day => day.key === event.target.value)
          if (group) onSelect(group)
        }}>
        <option disabled value="">按新增日期查看项目</option>
        {days.slice().reverse().map(day =>
          <option value={day.key} key={day.key}>{day.label} · 新增 {day.rows.length} 个项目</option>)}
      </select>}
    </section>
    <section className="jb-panel jb-chart-card" aria-label="成员负载">
      <header><h2>成员负载</h2><small>仅统计未递交项目</small></header>
      <Owners groups={owners} select={onSelect} overview />
    </section>
  </div>
}

interface Props {
  rows: DashboardRow[]
  range: string
  selection: AnalysisSelection
  loading: boolean
  incomplete: boolean
  onChange: (selection: AnalysisSelection) => void
  onClose: () => void
}

export default function Analytics({ rows, range, selection, loading, incomplete, onChange, onClose }: Props) {
  const { period, filter } = selection
  const heading = useRef<HTMLHeadingElement>(null)
  const { days, stages, owners } = chartGroups(rows, period)
  const detail = analysisDetail(rows, [...days, ...stages, ...owners], filter)
  const chart = { active: filter?.key, select: ({ key, label }: Group) => onChange({ period, filter: { key, label } }) }
  useEffect(() => {
    if (!loading && filter) {
      heading.current?.focus({ preventScroll: true })
      heading.current?.scrollIntoView({ block: 'nearest' })
    }
  }, [loading, filter])

  return <Drawer title="项目分析" width="min(760px, 100vw)" open onClose={onClose}
    styles={{ body: { background: '#f4f7fa', padding: 0 } }}>
    <div className="jb-analysis">
      <div className="jb-analysis-scope"><span>{range}</span>{!loading && <b>{rows.length} 个项目</b>}</div>
      {incomplete && <Alert type="warning" showIcon message="部分项目或采购包状态暂时无法核实，统计可能不完整。" />}
      {loading ? <Skeleton active /> : !rows.length ? <Empty description="当前筛选范围内暂无项目" /> : <>
        <section>
          <header>
            <h3>新增项目 <b>{days.reduce((sum, g) => sum + g.rows.length, 0)}</b></h3>
            <Segmented<Period> options={periods} value={period} onChange={period => onChange({ period })} />
          </header>
          <p>按北京时间统计，选择数据点查看当天新增项目。</p>
          <Trend groups={days} {...chart} />
        </section>
        <div className="jb-analysis-split">
          <section>
            <h3>阶段分布</h3>
            <p>选择阶段查看对应项目</p>
            <Stages groups={stages} {...chart} />
          </section>
          <section>
            <h3>成员负载</h3>
            <p>仅统计未递交、未结束的项目</p>
            <Owners groups={owners} {...chart} />
          </section>
        </div>
        <section>
          <header>
            <h3 ref={heading} tabIndex={-1} aria-live="polite">项目明细 · {detail.label}（{detail.rows.length}）</h3>
            {filter && <Button type="link" size="small" onClick={() => onChange({ period })}>重置筛选</Button>}
          </header>
          {!detail.rows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此筛选条件下暂无项目" />}
          {detail.rows.map(row => <Link className="jb-analysis-row" key={row.project.id} to={row.url}>
            <div>
              <strong>{row.title}</strong>
              <p>{[row.target?.label, row.target?.profile, row.project.assignee?.name || '未分配'].filter(Boolean).join(' · ')}</p>
              <p>{row.lane} · {row.reason}</p>
            </div>
            <span>{row.action} <RightOutlined /></span>
          </Link>)}
        </section>
      </>}
    </div>
  </Drawer>
}
