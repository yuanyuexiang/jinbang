import type { BidMember, KbItem, MaterialSelection, Person, PreparationState, PreparationTask, TeamTier } from '../api'

export function memberTier(member: Pick<BidMember, 'tier' | 'role'>): TeamTier {
  return member.tier ?? (['项目负责人', '项目经理'].includes(member.role) ? '项目负责人' : '其他主要人员')
}

export function personLabel(person: Person, candidates: Person[]) {
  const label = [person.name, person.department, person.position || person.title, person.major].filter(Boolean).join(' · ')
  return candidates.some(x => x.id !== person.id && x.name === person.name) ? `${label} · ${person.id.slice(-6)}` : label
}

// 三个角色共用当前企业的已审核档案。签署与团队任命相互独立，不能按姓名关联或排除候选。
export function bidPersonnel(state?: PreparationState) {
  const candidates = state?.profile.personnel.filter(p => p.status === 'approved' && p.id && p.name.trim()) ?? []
  const { authorization, team } = state?.facts ?? {}
  const signed = !authorization?.stale ? authorization?.confirmation?.data : undefined
  const agent = signed?.mode === 'agent' ? candidates.find(p => p.id === signed.person_id) : undefined
  const members = !team?.stale ? team?.confirmation?.data.members ?? [] : []
  const tiers = new Map(members.map(m => [m.person_id, memberTier(m)]))
  const byName = new Map<string, Person[]>()
  for (const p of candidates) {
    if (!byName.has(p.name)) byName.set(p.name, [])
    byName.get(p.name)!.push(p)
  }
  const names = new Map<string, string>()
  const options = candidates.map(p => {
    const namesakes = byName.get(p.name)!
    const short = namesakes.length > 1 ? `${p.name} · ${p.id.slice(-6)}` : p.name
    names.set(p.id, short)
    return { value: p.id, label: personLabel(p, namesakes), short }
  })
  const agentOptions = options.map(o => tiers.has(o.value) ? { ...o, label: `${o.label}（${tiers.get(o.value)}）` } : o)
  const teamOptions = options.map(o => o.value === agent?.id ? { ...o, label: `${o.label}（授权委托人）` } : o)
  return { candidates, names, agent, tiers, agentOptions, teamOptions }
}

export type BidPersonnel = ReturnType<typeof bidPersonnel>

// 复用尚未选人的岗位；不能从签署职务推断拟任岗位、可投入情况或到岗承诺。
export function assignAgentAsOther(members: Partial<BidMember>[], agent?: Person): Partial<BidMember>[] | undefined {
  if (!agent || members.some(m => m.person_id === agent.id)) return
  const vacant = members.findIndex(m => m.tier === '其他主要人员' && !m.person_id)
  if (vacant < 0) return [...members, { tier: '其他主要人员', person_id: agent.id }]
  return members.map((m, i) => i === vacant ? { ...m, person_id: agent.id, available: undefined } : m)
}

// required 也可能来自采购格式或上次生成的文件。只有 readiness 能说明哪些项目需要在生成前确认。
export function preparationTasks(state: Pick<PreparationState, 'tasks' | 'readiness'>) {
  const history = state.tasks.filter(t => t.id === 'system' || t.id === 'other')
  const editable = state.tasks.filter(t => !history.includes(t))
  const priorities = new Set(state.readiness.confirmations.map(c => c.task))
  const confirmations = [...priorities].flatMap(id => editable.filter(t => t.id === id))
  const rest = editable.filter(t => !priorities.has(t.id))
  const review = rest.filter(t => t.required && !t.complete)
  const optional = rest.filter(t => !t.required && !t.complete)
  const completed = rest.filter(t => t.complete)
  const pending = [...confirmations, ...review]
  return { confirmations, review, optional, completed, history, pending }
}

export function nextPreparationTask(pending: PreparationTask[], current: string) {
  return pending.find(t => t.id !== current)
}

// 与 workflow.selected_profile 保持一致，仅用于预览，不把自动结果写成手动选择。
export function automaticFinancialIds(items: KbItem[], years: number[]) {
  const reports = items.filter(x => x.status === 'approved' && x.report_kind === 'independent')
  const required = new Set(years.map(String))
  const chosen = required.size
    ? reports.filter(x => required.has(String(x.year).replace(/年+$/, '')))
    : reports.sort((a, b) => String(b.year).localeCompare(String(a.year))).slice(0, 3)
  return chosen.map(x => x.id)
}

// 自动选择可由 null 或缺省表示，空数组则是明确不使用该类材料。保留选择顺序。
export function sameMaterials(left: MaterialSelection, right: MaterialSelection) {
  const kinds = Object.keys({ ...left, ...right }) as (keyof MaterialSelection)[]
  return kinds.every(kind => {
    const a = left[kind]
    const b = right[kind]
    if (a == null || b == null) return a == null && b == null
    return a.length === b.length && a.every((id, i) => id === b[i])
  })
}
