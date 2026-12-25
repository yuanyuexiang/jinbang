// 旧版根路径承载项目列表，带项目筛选、看板或上传参数的收藏链接继续直达列表。
export function homeTarget(search: string): string {
  const params = new URLSearchParams(search)
  const projectLink = ['scope', 'filter', 'view', 'owner', 'new', 'group'].some(key => params.has(key))
  return (projectLink ? '/projects' : '/dashboard') + search
}

export function isWorkspaceIndex(pathname: string): boolean {
  return /^\/(dashboard|projects)\/*$/i.test(pathname)
}

export function overviewMine(owner: string | null, role: string | undefined): boolean {
  if (owner === 'me') return true
  if (owner === 'all') return false
  return role === 'member'
}
