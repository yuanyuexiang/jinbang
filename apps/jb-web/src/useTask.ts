import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { taskFinished } from './projectNavigation'

/** 只观察当前任务。更换 ID、离开页面或收到终态后停止对旧任务的轮询。 */
export function useTask(id?: string, interval = 2000) {
  return useQuery({
    queryKey: ['task', id],
    queryFn: () => api.task(id!),
    enabled: !!id,
    refetchInterval: q => taskFinished(q.state.data?.status) ? false : interval,
  })
}
