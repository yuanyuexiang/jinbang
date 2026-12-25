import type { ProjectDetail } from './api'

export const OUTCOME_COLOR: Record<string, string> = {
  '': 'processing', submitted: 'green', won: 'success', lost: 'error', abandoned: 'default',
}

type DeadlineInfo = {
  label: string
  summary: string
  tone: 'late' | 'urgent' | 'soon' | 'normal' | 'unknown'
  dueSoon: boolean
  overdue: boolean
  timestamp: number | null
}

const MINUTE = 60_000
const DAY = 1440 * MINUTE
const BEIJING = 480 * MINUTE

// 公告与项目时间按北京时间录入，不使用浏览器本地时区或 Date.parse 的宽松日期推断。
function beijingDate(value: string) {
  if (!value) return null
  const match = /^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2}))?$/.exec(value.trim())
    ?? /^(\d{4})年(\d{1,2})月(\d{1,2})日(?:\s*(\d{1,2})[:：时](\d{2})[时分]?)?$/.exec(value.trim())
  if (!match) return null
  const [, year, month, day, hour, minute] = match.map(Number)
  const base = Date.UTC(year, month - 1, day)
  const check = new Date(base)
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1
    || check.getUTCDate() !== day || hour > 23 || minute > 59) return null
  const timestamp = match[4] ? base - BEIJING + (hour * 60 + minute) * MINUTE : null
  return { base, timestamp }
}

export function deadlineInfo(value: string, now = Date.now()): DeadlineInfo {
  const timestamp = beijingDate(value)?.timestamp ?? null
  if (timestamp === null) {
    const summary = value ? value + ' · 时间待核对' : '截止时间待核对'
    return { label: '待核对', summary, tone: 'unknown', dueSoon: false, overdue: false, timestamp }
  }
  const left = timestamp - now
  if (left <= 0) return { label: '已截止', summary: value + ' 已截止', tone: 'late', dueSoon: false, overdue: true, timestamp }
  const days = Math.floor((timestamp + BEIJING) / DAY) - Math.floor((now + BEIJING) / DAY)
  const date = days === 0 ? '今天' : days === 1 ? '明天' : `${days} 天后`
  const dueSoon = left <= 7 * DAY
  const remaining = left <= 60 * MINUTE ? ` · 剩 ${Math.ceil(left / MINUTE)} 分钟` : ''
  const time = new Date(timestamp + BEIJING).toISOString().slice(11, 16)
  return {
    label: date + remaining,
    summary: dueSoon ? `${date} ${time} 截止${remaining}` : value + ' 截止',
    tone: left <= DAY ? 'urgent' : dueSoon ? 'soon' : 'normal',
    dueSoon, overdue: false, timestamp,
  }
}

type ScheduleProject = Pick<ProjectDetail, 'key_terms' | 'deadline' | 'open_time' | 'deadline_manual'>

export function bidSchedule(project: ScheduleProject) {
  const { key_terms: terms, deadline_manual: manual } = project
  const source = manual ? '项目信息 · 人工维护' : '采购公告'
  const clarify = terms.clarify_deadline?.trim() || ''
  const marker = '（2.2.1 倒推，需核对）'
  // 人工清空时间后仍保留公告供对照，不能把旧时间重新当成有效时间。
  const bid = manual ? project.deadline : project.deadline || terms.bid_deadline
  const opening = manual ? project.open_time : project.open_time || terms.bid_open_time
  const events = [
    { title: '平台确认响应', value: terms.response_deadline, source: '邀请函 · 确认响应时间' },
    { title: '澄清截止', value: clarify, source: '采购文件 · 澄清要求', derived: clarify.endsWith(marker) },
    { title: '递交登记', value: terms.registration_deadline, derived: true,
      source: '邀请函 · 按原投标截止时间提前一天倒推，请核对登记要求' },
    { title: '投标截止', value: bid, source, note: terms.bid_deadline_text || terms.bid_deadline },
    { title: '开标', value: opening, source, note: terms.bid_open_note || terms.bid_open_time },
  ]
  return events.map(event => {
    const raw = event.value?.trim() || ''
    const parsed = beijingDate(event.derived ? raw.replace(marker, '').trim() : raw)
    const timestamp = parsed?.timestamp ?? null
    const date = parsed ? new Date(parsed.base).toISOString().slice(0, 10) : ''
    const time = timestamp === null ? '' : new Date(timestamp + BEIJING).toISOString().slice(11, 16)
    const openNote = event.title === '开标' && !manual ? terms.bid_open_note : ''
    const display = date ? [date, time].filter(Boolean).join(' ') : raw || openNote || '待核对'
    return {
      ...event, raw, display, timestamp, date,
      // 同日缺少时点的事项排在当日明确时点之后，不按零点判断逾期。
      order: timestamp ?? (parsed ? parsed.base - BEIJING + DAY - 1 : Infinity),
    }
  }).sort((a, b) => a.order - b.order)
}

type ScheduleEvent = ReturnType<typeof bidSchedule>[number]

function eventState(event: ScheduleEvent, now: number, next?: number | null) {
  if (event.derived && event.date) return 'derived'
  if (event.timestamp === null) return 'unknown'
  if (event.timestamp <= now) return 'past'
  return event.timestamp === next ? 'next' : 'future'
}

function timeHint(event: ScheduleEvent, now: number) {
  if (!event.date) return event.display === '待核对' ? '' : '请核对原文'
  // 只按北京日历日比较日期。缺时分时，排序用的日末值不能用于倒计时或判定逾期。
  const days = Math.floor((event.order + BEIJING) / DAY) - Math.floor((now + BEIJING) / DAY)
  const day = days === 0 ? '今天' : days === 1 ? '明天' : days === -1 ? '昨天'
    : days > 0 ? `${days} 天后` : `${-days} 天前`
  if (event.timestamp === null) return `${day} · 时点待核对`
  if (event.derived) return day
  const left = event.timestamp - now
  if (left <= 0) return `${day} · ${event.title === '开标' ? '时间已到' : '已截止'}`
  if (left > DAY) return day
  const minutes = Math.ceil(left / MINUTE)
  if (minutes < 60) return `${day} · 剩 ${minutes} 分钟`
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  return `${day} · 剩 ${hours} 小时${remainder ? ` ${remainder} 分` : ''}`
}

export function scheduleTimeline(project: ScheduleProject, now: number) {
  const events = bidSchedule(project)
  // 只突出已明确的下一时点。倒推值单独标注，同一时刻截止、开标时两项都保留。
  const next = events.find(e => !e.derived && e.timestamp !== null && e.timestamp > now)?.timestamp
  return {
    today: new Date(now + BEIJING).toISOString().slice(0, 16).replace('T', ' '),
    events: events.map(event => ({
      ...event, state: eventState(event, now, next), hint: timeHint(event, now),
    })),
  }
}
