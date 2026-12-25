import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/deadline.ts', import.meta.url), 'utf8')
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020,
} }).outputText
const { deadlineInfo, bidSchedule } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)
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
    assert.deepEqual(info, { label: '已截止', tone: 'late', dueSoon: false, overdue: true, timestamp: deadline })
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
      label: '待核对', tone: 'unknown', timestamp: null, overdue: false, dueSoon: false,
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
