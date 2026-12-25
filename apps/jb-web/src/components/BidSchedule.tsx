import { useMinuteClock } from '../useMinuteClock'
import { CalendarOutlined, InfoCircleOutlined } from '@ant-design/icons'
import { Popover } from 'antd'
import type { ProjectDetail } from '../api'
import { bidSchedule, deadlineInfo } from '../deadline'
import './BidSchedule.css'

export function DeadlineBadge({ value }: { value: string }) {
  const info = deadlineInfo(value, useMinuteClock())
  return <span className={`bid-deadline-badge is-${info.tone}`}>{info.label}</span>
}

type Event = ReturnType<typeof bidSchedule>[number]

function EventDetails({ event }: { event: Event }) {
  return <div className="bid-schedule-details">
    <strong>{event.title}</strong>
    <div>{event.raw || '未记录具体时间，请对照采购原件核对。'}</div>
    {event.note && event.note !== event.raw && <div>公告记载　{event.note}</div>}
    {(event.raw || event.note) && <div className="bid-schedule-source">{event.source}</div>}
  </div>
}

function eventHint(event: Event, now: number, next: boolean) {
  if (!event.raw) return event.display === '待核对' ? '' : '时点待核对'
  if (event.timestamp === null) return event.date ? '时点待核对' : '请核对原文'
  if (event.derived) return '倒推 · 待核对'
  if (event.timestamp <= now) return event.title === '开标' ? '时间已到' : '已截止'
  return next ? '下一节点' : ''
}

export default function BidSchedule({ project }: { project: ProjectDetail }) {
  const now = useMinuteClock()
  const events = bidSchedule(project)
  const upcoming = events.find(event => event.timestamp !== null && event.timestamp > now)
  return <section className="bid-schedule" aria-label="投标日程">
    <div className="bid-schedule-head">
      <strong><CalendarOutlined /> 投标日程</strong>
      <span>北京时间</span>
      <span>点击节点查看依据</span>
    </div>
    <ol>
      {events.map(event => {
        const next = event === upcoming
        const hint = eventHint(event, now, next)
        const state = event.timestamp === null ? 'unknown' : event.timestamp <= now ? 'past' : next ? 'next' : 'future'
        return <li key={event.title} className={`is-${state}`}>
          <Popover trigger={['hover', 'click']} placement="top" content={<EventDetails event={event} />}>
            <button type="button" aria-label={`${event.title} ${event.display} ${hint}，查看依据`}>
              <span className="bid-schedule-node" />
              <span className="bid-schedule-event">{event.title} <InfoCircleOutlined /></span>
              <span className="bid-schedule-time">{event.display}</span>
              {hint && <span className="bid-schedule-hint">{hint}</span>}
            </button>
          </Popover>
        </li>
      })}
    </ol>
  </section>
}
