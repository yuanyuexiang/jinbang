import { useEffect, useState } from 'react'

// 与整分钟对齐。页面从后台恢复时也立即重算，避免缓存的项目数据冻结倒计时。
export function useMinuteClock(enabled = true) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!enabled) return
    let timer: number
    const refresh = () => {
      window.clearTimeout(timer)
      const current = Date.now()
      setNow(current)
      timer = window.setTimeout(refresh, 60_000 - current % 60_000)
    }
    refresh()
    document.addEventListener('visibilitychange', refresh)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [enabled])
  return now
}
