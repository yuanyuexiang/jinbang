import { ArrowRightOutlined, ClockCircleOutlined, FlagFilled, RightOutlined, UserOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import type { DashboardRow } from './model'

export default function PriorityPanel({ items, onTasks }: { items: DashboardRow[]; onTasks: () => void }) {
  const [lead, ...next] = items
  const { project, target } = lead
  const details = [target?.label || project.batch_no, target?.profile].filter(Boolean).join(' · ')
  return <section className="jb-priority" aria-label="优先处理">
    <div className="jb-focus">
      <div className="jb-focus-top">
        <span><FlagFilled /> 优先处理</span>
        <span title={project.deadline}><ClockCircleOutlined /> {lead.deadline.summary}</span>
        {!!next.length && <button className="jb-more-tasks" type="button" onClick={onTasks}>全部待办</button>}
      </div>
      <h2 title={lead.title}>{lead.title}</h2>
      <div className="jb-focus-meta">
        <span><UserOutlined /> {project.assignee?.name || '未分配'}</span>
        {details && <span title={details}>{details}</span>}
      </div>
      <div className="jb-focus-bottom">
        <Link to={lead.url}>{lead.action}<ArrowRightOutlined /></Link>
        <span title={lead.reason}>{lead.reason}</span>
      </div>
    </div>
    {!!next.length && <div className="jb-panel jb-upcoming">
      <header><h2>接下来</h2><button type="button" onClick={onTasks}>全部待办 <ArrowRightOutlined /></button></header>
      {next.map(row => <Link key={row.project.id} to={row.url}>
        <div>
          <strong title={row.title}>{row.title}</strong>
          <small>
            <span className={`jb-${row.deadline.tone}`} title={row.project.deadline}>{row.deadline.summary}</span>
            <span>{row.action}</span>
          </small>
        </div>
        <RightOutlined />
      </Link>)}
    </div>}
  </section>
}
