// 排序只覆盖当前可见位置。首次在筛选结果中排序时，用整列默认次序补全隐藏项目。
export function mergeLaneOrder(saved: string[], unfiltered: string[], visible: string[]) {
  const all = new Set([...saved, ...unfiltered, ...visible])
  const changed = new Set(visible)
  let i = 0
  return Array.from(all, id => changed.has(id) ? visible[i++] : id)
}

// 命中区域留在原位，只平移里面的卡片。高度包含卡片间距，长标题换行时也能准确让位。
export function previewOffsets(heights: number[], from: number, to: number) {
  const offsets = heights.map(() => 0)
  if (from === to || !heights[from] || !heights[to]) return offsets
  const direction = to > from ? 1 : -1
  for (let i = from + direction; i !== to + direction; i += direction) {
    offsets[from] += direction * heights[i]
    offsets[i] = -direction * heights[from]
  }
  return offsets
}
