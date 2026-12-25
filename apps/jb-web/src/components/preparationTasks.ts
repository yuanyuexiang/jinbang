import type { KbItem, MaterialSelection, PreparationState, PreparationTask } from '../api'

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
