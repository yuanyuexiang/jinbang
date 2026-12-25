export type HomePage = '/dashboard' | '/projects'

const storageKey = (userId: string) => `jinbang.home.${userId}`

export function preferredHome(userId: string): HomePage {
  try {
    if (userId && localStorage.getItem(storageKey(userId)) === '/projects') return '/projects'
  } catch { /* 浏览器禁用本地存储时仍能正常访问总览。 */ }
  return '/dashboard'
}

export function saveHome(userId: string, path: HomePage): boolean {
  if (!userId || (path !== '/dashboard' && path !== '/projects')) return false
  try {
    localStorage.setItem(storageKey(userId), path)
    return true
  } catch {
    return false
  }
}

// 旧版根路径承载项目列表。带筛选、看板和上传参数的收藏链接优先于首页偏好。
export function homeTarget(userId: string, search: string): string {
  const params = new URLSearchParams(search)
  const projectLink = ['scope', 'filter', 'view', 'owner', 'new', 'group'].some(key => params.has(key))
  const path = projectLink ? '/projects' : preferredHome(userId)
  return path + search
}

export function isWorkspaceIndex(pathname: string): boolean {
  return /^\/(dashboard|projects)\/*$/i.test(pathname)
}

export function overviewMine(owner: string | null, role: string | undefined): boolean {
  if (owner === 'me') return true
  if (owner === 'all') return false
  return role === 'member'
}
