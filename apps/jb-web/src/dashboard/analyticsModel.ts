import type { DashboardRow } from './model'

export type Period = 7 | 30
export type Group = { key: string; label: string; rows: DashboardRow[] }

const day = 86_400_000
const beijingDay = (utc: number) => Math.floor((utc + 8 * 3_600_000) / day)

/** 包含北京时间今天。服务端 created_at 为 UTC，历史记录可能不带 Z。 */
export function dailyProjects(rows: DashboardRow[], period: Period, now = Date.now()): Group[] {
  const start = beijingDay(now) - period + 1
  const groups: Group[] = Array.from({ length: period }, (_, index) => {
    const date = new Date((start + index) * day).toISOString().slice(0, 10)
    return { key: date, label: date.slice(5).replace('-', '/'), rows: [] }
  })
  for (const row of rows) {
    const iso = row.project.created_at
    if (!iso) continue
    const utc = Date.parse(/(Z|[+-]\d\d:\d\d)$/i.test(iso) ? iso : iso + 'Z')
    groups[beijingDay(utc) - start]?.rows.push(row)
  }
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
