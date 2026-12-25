export const projectPageSizes = [10, 20, 50]

export function projectPage<T>(rows: readonly T[], page: number, pageSize: number) {
  const current = Math.max(1, Math.min(page, Math.ceil(rows.length / pageSize)))
  const start = (current - 1) * pageSize
  return { current, items: rows.slice(start, start + pageSize) }
}
