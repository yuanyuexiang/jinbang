import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/deadline.ts', import.meta.url), 'utf8')
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020,
} }).outputText
const { deadlineInfo, bidSchedule, scheduleTimeline } = await import(
  `data:text/javascript;base64,${Buffer.from(code).toString('base64')}`,
)
const minute = 60_000
const day = 1440 * minute
const value = '2027-01-01 09:30'
const deadline = Date.parse('2027-01-01T01:30:00Z')

test('the exact Beijing submission minute is already closed, including within the same day', () => {
  const before = deadlineInfo(value, deadline - 1)
  assert.equal(before.timestamp, deadline)
  assert.equal(before.overdue, false)
  assert.match(before.label, /今天.*1 分钟/)
  for (const now of [deadline, deadline + 10 * minute, deadline + day]) {
    const info = deadlineInfo(value, now)
    assert.deepEqual(info, { label: '已截止', summary: value + ' 已截止', tone: 'late', dueSoon: false, overdue: true, timestamp: deadline })
  }
})

test('calendar labels change at Beijing midnight, independently of the browser timezone', () => {
  const midnight = Date.parse('2026-12-31T16:00:00Z')
  assert.equal(deadlineInfo(value, midnight - 1).label, '明天')
  assert.equal(deadlineInfo(value, midnight).label, '今天')
  assert.equal(deadlineInfo('2027-01-01T09:30', midnight).timestamp, deadline)
  assert.equal(deadlineInfo('2027年1月1日9时30分', midnight).timestamp, deadline)
  assert.equal(deadlineInfo('2028-02-29 00:00', deadline).timestamp, Date.parse('2028-02-28T16:00Z'))
})

test('urgent and soon use elapsed time, including exactly 24 and 168 hours', () => {
  assert.equal(deadlineInfo(value, deadline - day).tone, 'urgent')
  assert.equal(deadlineInfo(value, deadline - day - 1).tone, 'soon')
  assert.equal(deadlineInfo(value, deadline - 7 * day).dueSoon, true)
  assert.equal(deadlineInfo(value, deadline - 7 * day - 1).dueSoon, false)
  assert.equal(deadlineInfo(value, deadline - 7 * day - 1).tone, 'normal')
})

test('incomplete times and impossible dates never turn into a fabricated deadline', () => {
  for (const raw of ['', '同投标截止时间', '2027-01-01', '2027年1月1日', '2027-02-29 11:00',
    '2027-04-31 09:30', '2027-13-01 10:30', '2027-01-01 24:00', '2027-01-01 09:60']) {
    assert.deepEqual(deadlineInfo(raw, deadline), {
      label: '待核对', summary: raw ? raw + ' · 时间待核对' : '截止时间待核对',
      tone: 'unknown', timestamp: null, overdue: false, dueSoon: false,
    })
  }
})

test('schedule keeps inferred notes, orders known instants and preserves tied opening time', () => {
  const clarify = '2026-12-30 09:30（2.2.1 倒推，需核对）'
  const events = bidSchedule({
    deadline: value, open_time: value, deadline_manual: false,
    key_terms: {
      response_deadline: '2026-12-30 17:00', clarify_deadline: clarify,
      registration_deadline: '2026-12-31 09:30', bid_open_note: '同投标截止时间',
    },
  })
  assert.deepEqual(events.map(x => x.title), ['澄清截止', '平台确认响应', '递交登记', '投标截止', '开标'])
  assert.equal(events[0].raw, clarify)
  assert.equal(events[0].timestamp, deadline - 2 * day)
  assert.equal(events[0].derived, true)
  assert.equal(events[2].derived, true)
  assert.equal(events[4].note, '同投标截止时间')
})

test('manual clearing overrides extracted times and keeps original wording for review', () => {
  const events = bidSchedule({
    deadline: '', open_time: '', deadline_manual: true,
    key_terms: {
      bid_deadline: value, bid_open_time: value, bid_open_note: '同投标截止时间',
      clarify_deadline: '见澄清公告', registration_deadline: '2026-12-31',
    },
  })
  assert.ok(events.every(event => event.timestamp === null))
  assert.equal(events[0].display, '2026-12-31')
  assert.equal(events.find(x => x.title === '澄清截止').display, '见澄清公告')
  assert.equal(events.find(x => x.title === '投标截止').display, '待核对')
  assert.equal(events.find(x => x.title === '开标').note, '同投标截止时间')
})

test('a relative opening note alone is shown without inventing a clock time', () => {
  const events = bidSchedule({
    deadline: value, open_time: '', deadline_manual: false, key_terms: { bid_open_note: '另行通知' },
  })
  const opening = events.find(event => event.title === '开标')
  assert.equal(opening.display, '另行通知')
  assert.equal(opening.timestamp, null)
})

test('the Beijing clock and countdown switch at midnight and at the deadline minute', () => {
  const project = { deadline: value, open_time: value, deadline_manual: false, key_terms: {} }
  const clock = now => scheduleTimeline(project, now)
  const midnight = Date.parse('2026-12-31T16:00:00Z')
  const before = clock(midnight - minute)
  assert.equal(before.today, '2026-12-31 23:59')
  assert.equal(before.events[0].hint, '明天 · 剩 9 小时 31 分')
  assert.equal(clock(midnight).events[0].hint, '今天 · 剩 9 小时 30 分')
  assert.equal(clock(deadline - day).events[0].hint, '明天 · 剩 24 小时')
  assert.equal(clock(deadline - day - 1).events[0].hint, '明天')
  const tied = clock(deadline - 1).events.filter(event => event.state === 'next')
  assert.deepEqual(tied.map(e => e.title), ['投标截止', '开标'])
  assert.equal(tied[0].hint, '今天 · 剩 1 分钟')
  const due = clock(deadline).events
  assert.ok(due.every(event => event.state !== 'next'))
  assert.deepEqual(due.slice(0, 2).map(e => e.hint), ['今天 · 已截止', '今天 · 时间已到'])
})

test('derived dates cannot replace the next known time or trigger an expiry', () => {
  const project = {
    deadline: value, open_time: '', deadline_manual: false,
    key_terms: {
      clarify_deadline: '2026-12-30 09:30（2.2.1 倒推，需核对）',
      registration_deadline: '2026-12-31 09:30', response_deadline: '2026-12-31 10:00',
    },
  }
  const now = deadline - day - 30 * minute
  const { events } = scheduleTimeline(project, now)
  assert.deepEqual(events.map(e => e.state), ['derived', 'derived', 'next', 'future', 'unknown'])
  assert.deepEqual(events.map(e => e.hint), ['昨天', '今天', '今天 · 剩 1 小时', '明天', ''])
  assert.equal(scheduleTimeline(project, now + 60 * minute).events[3].state, 'next')
})

test('date-only, missing and manually cleared times never get countdowns', () => {
  const { events } = scheduleTimeline({
    deadline: '', open_time: '', deadline_manual: true,
    key_terms: {
      bid_deadline: value, bid_open_time: value, response_deadline: '2026-12-31',
      registration_deadline: '2027-01-01', clarify_deadline: '请以补充公告为准',
    },
  }, deadline - minute)
  assert.ok(events.every(e => e.state !== 'past' && e.state !== 'next' && e.state !== 'future'))
  assert.equal(events[0].hint, '昨天 · 时点待核对')
  assert.equal(events[1].hint, '今天 · 时点待核对')
  assert.equal(events[1].state, 'derived')
  assert.equal(events[2].hint, '请核对原文')
  assert.equal(events[3].display, '待核对')
  assert.equal(events[3].note, value)
})

test('首页优先事项按北京时间显示中文时刻，保留日期不明和已截止提示', () => {
  const display = (text, now) => deadlineInfo(text, now).summary
  assert.equal(display('2027年1月1日9时30分', deadline - day), '明天 09:30 截止')
  assert.equal(display('2027年1月1日', deadline), '2027年1月1日 · 时间待核对')
  assert.equal(display('', deadline), '截止时间待核对')
  assert.equal(display(value, deadline), value + ' 已截止')
  assert.equal(display(value, deadline - minute), '今天 09:30 截止 · 剩 1 分钟')
})
