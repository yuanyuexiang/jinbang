import type { DashboardRow, Metric } from './model'

export type Period = 7 | 30
export type Group = { key: string; label: string; rows: DashboardRow[] }

const day = 86_400_000
const beijingDay = (utc: number) => Math.floor((utc + 8 * 3_600_000) / day)

// 服务端 created_at 为 UTC，历史记录可能不带 Z。
function createdDay(row: DashboardRow) {
  const iso = row.project.created_at
  if (!iso) return NaN
  return beijingDay(Date.parse(/(Z|[+-]\d\d:\d\d)$/i.test(iso) ? iso : iso + 'Z'))
}

/** 包含北京时间今天。 */
export function dailyProjects(rows: DashboardRow[], period: Period, now = Date.now()): Group[] {
  const start = beijingDay(now) - period + 1
  const groups: Group[] = Array.from({ length: period }, (_, index) => {
    const date = new Date((start + index) * day).toISOString().slice(0, 10)
    return { key: date, label: date.slice(5).replace('-', '/'), rows: [] }
  })
  for (const row of rows) groups[createdDay(row) - start]?.rows.push(row)
  return groups
}

/** 按账号 ID 归组，同名成员各算各的。已递交项目仍在跟进，但不计入制标准备负载。 */
export function workload(rows: DashboardRow[]): Group[] {
  const owners = new Map<string, Group>()
  const unassigned: Group = { key: 'unassigned', label: '未分配', rows: [] }
  for (const row of rows) {
    if (row.project.outcome) continue
    const owner = row.project.assignee
    if (!owner) {
      unassigned.rows.push(row)
      continue
    }
    if (!owners.has(owner.id)) owners.set(owner.id, { key: 'owner-' + owner.id, label: owner.name, rows: [] })
    owners.get(owner.id)!.rows.push(row)
  }
  return [...owners.values()].sort((a, b) => b.rows.length - a.rows.length).concat(unassigned)
}

export type AnalysisSelection = { period: Period; filter?: Pick<Group, 'key' | 'label'> }

// 待办可能已被处理。原分组消失时仍展示空结果，避免返回后误把全部项目当成该组。
export function analysisDetail(rows: DashboardRow[], groups: Group[], filter?: AnalysisSelection['filter']) {
  if (!filter) return { label: '全部', rows }
  return groups.find(group => group.key === filter.key) ?? { ...filter, rows: [] }
}

// 只传筛选条件。项目、包和成员名称均从当前账号可见的数据中重新读取。
export function projectListUrl({ mine, metric, group }: { mine: boolean; metric?: Metric; group?: string }) {
  const params = new URLSearchParams()
  if (mine) params.set('owner', 'me')
  if (metric && metric !== 'total') params.set('filter', metric)
  if (group && group !== 'total') params.set('group', group)
  return '/projects' + (params.size ? '?' + params.toString() : '')
}

export function overviewGroup(rows: DashboardRow[], key: string | null, stages: readonly string[],
  now = Date.now()): Group | undefined {
  if (!key || key === 'total') return
  if (stages.includes(key)) return { key, label: key, rows: rows.filter(r => r.lane === key) }
  if (key === 'unassigned' || key.startsWith('owner-')) {
    const group = workload(rows).find(g => g.key === key)
    return { key, label: key === 'unassigned' ? '未分配的待办' : group ? `${group.label}的待办` : '所选成员的待办', rows: group?.rows ?? [] }
  }
  if (key === 'recent-7' || key === 'recent-30') {
    const period = key === 'recent-7' ? 7 : 30
    const today = beijingDay(now)
    return { key, label: `近 ${period} 天新增`, rows: rows.filter(row => {
      const age = today - createdDay(row)
      return age >= 0 && age < period
    }) }
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(key)) {
    const date = new Date(key + 'T00:00:00Z')
    if (Number.isFinite(date.getTime()) && date.toISOString().startsWith(key)) {
      return { key, label: key + ' 新增', rows: rows.filter(r => createdDay(r) === beijingDay(date.getTime())) }
    }
  }
  return { key, label: '分组已失效', rows: [] }
}
