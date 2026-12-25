import { ArrowRightOutlined, CalendarOutlined, RightOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { filterRows, type DashboardRow } from './model'
import './OverviewDeadlines.css'

const beijing = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

export default function OverviewDeadlines({ rows, onDue }: { rows: DashboardRow[]; onDue: () => void }) {
  const due = filterRows(rows, 'due')
  const uncertain = rows.some(row => !row.project.outcome && row.deadline.timestamp === null)
  return <section className="jb-panel jb-overview-deadlines" aria-label="投标截止日程">
    <header>
      <h2>投标截止日程</h2>
      <button type="button" onClick={onDue}>全部 {due.length} 项 <ArrowRightOutlined /></button>
    </header>
    <p>未来 7 天 · 北京时间{uncertain && ' · 未含时刻待核对的项目'}</p>
    {due.length ? <ol>
      {due.slice(0, 3).map(({ project, title, target, deadline, url, action }) => {
        const { timestamp } = deadline
        if (timestamp === null) return null
        const detail = [target?.label || project.batch_no, project.assignee?.name || '未分配'].filter(Boolean).join(' · ')
        return <li key={project.id} className={`is-${deadline.tone}`}>
          <Link to={url}>
            <time dateTime={new Date(timestamp).toISOString()} title={project.deadline}>
              {beijing.format(timestamp)}
              <small>{deadline.label}</small>
            </time>
            <span className="jb-due-project">
              <strong title={title}>{title}</strong>
              <small title={detail}>{detail}</small>
            </span>
            <span className="jb-due-action">{action} <RightOutlined /></span>
          </Link>
        </li>
      })}
    </ol> : <div className="jb-due-empty">
      <CalendarOutlined />暂无已明确时刻的临期项目
    </div>}
  </section>
}
