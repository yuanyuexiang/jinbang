import { CalendarOutlined, InfoCircleOutlined } from '@ant-design/icons'
import { Popover } from 'antd'
import type { ProjectDetail } from '../api'
import { deadlineInfo, scheduleTimeline } from '../deadline'
import { useMinuteClock } from '../useMinuteClock'
import './BidSchedule.css'

export function DeadlineBadge({ value }: { value: string }) {
  const info = deadlineInfo(value, useMinuteClock())
  return <span className={`bid-deadline-badge is-${info.tone}`}>{info.label}</span>
}

type Event = ReturnType<typeof scheduleTimeline>['events'][number]

function EventDetails({ event }: { event: Event }) {
  return <div className="bid-schedule-details">
    <strong>{event.title}</strong>
    <div>{event.raw || '未记录具体时间，请对照采购原件核对。'}</div>
    {event.note && event.note !== event.raw && <div>公告记载　{event.note}</div>}
    {(event.raw || event.note) && <div className="bid-schedule-source">{event.source}</div>}
  </div>
}

export default function BidSchedule({ project }: { project: ProjectDetail }) {
  const { today, events } = scheduleTimeline(project, useMinuteClock())
  return <section className="bid-schedule" aria-label="投标日程">
    <div className="bid-schedule-head">
      <strong><CalendarOutlined /> 投标日程</strong>
      <span>北京时间　{today}</span>
      <span>点击节点查看依据</span>
    </div>
    <ol>
      {events.map(event => {
        const flag = event.state === 'next' ? '下一明确节点'
          : event.state === 'derived' ? '倒推 · 待核对' : ''
        return <li key={event.title} className={`is-${event.state}`}>
          <Popover trigger={['hover', 'click']} placement="top" content={<EventDetails event={event} />}>
            <button type="button" aria-label={`${event.title} ${flag} ${event.display} ${event.hint}，查看依据`}>
              <span className="bid-schedule-node" />
              {flag && <span className="bid-schedule-flag">{flag}</span>}
              <span className="bid-schedule-event">{event.title} <InfoCircleOutlined /></span>
              <span className="bid-schedule-time">{event.display}</span>
              {event.hint && <span className="bid-schedule-hint">{event.hint}</span>}
            </button>
          </Popover>
        </li>
      })}
    </ol>
  </section>
}
