import { createContext, useContext, useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import { CalendarOutlined, DownOutlined, UpOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Drawer, Select, Space, Spin, Typography } from 'antd'
import { api, PreparationState, ProjectDetail, WorkflowState } from '../api'
import ProjectDetailPage from '../pages/ProjectDetailPage'
import { packageOptions } from '../pages/trmReview'
import { useAuth } from '../auth'
import { errorMessage } from '../uiLabels'
import { nextProjectAction, packageIndex, projectReady, ProjectSelection, ProjectView, projectSteps, projectUrl } from '../projectNavigation'
import BidSchedule, { DeadlineBadge } from './BidSchedule'
import { useDashboardReturn } from '../dashboard/DashboardHistory'
import './ProjectWorkspace.css'

interface Workspace {
  project: ProjectDetail
  profile?: string
  profilesLoading: boolean
  hasProfiles: boolean
  workflow: UseQueryResult<WorkflowState, Error>
  preparationQuery: UseQueryResult<PreparationState, Error>
  pkgIndex: number
  setProfile: (value: string) => void
  setPkgIndex: (value: number) => void
  href: (route?: string, index?: number, view?: ProjectView) => string
  selectionLocked: boolean
  setSelectionLocked: (value: boolean) => void
}
const Context = createContext<Workspace | null>(null)
export function useProjectWorkspace() {
  const value = useContext(Context)
  if (!value) throw new Error('ProjectWorkspace is required')
  return value
}

export default function ProjectWorkspace() {
  const { id = '' } = useParams()
  return <WorkspaceContent key={id} id={id} />
}

function WorkspaceContent({ id }: { id: string }) {
  const username = useAuth(s => s.user?.username)
  const storageKey = `jinbang.project.${username}.${id}`
  const [saved] = useState<ProjectSelection>(() => {
    try {
      const value = JSON.parse(sessionStorage.getItem(storageKey) || '{}')
      return value && typeof value === 'object' ? value : {}
    } catch { return {} }
  })
  const [params, setParams] = useSearchParams()
  const { pathname } = useLocation()
  const nav = useNavigate()
  const dashboard = useDashboardReturn()
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [scheduleOpen, setScheduleOpen] = useState(false)
  const [selectionLocked, setSelectionLocked] = useState(false)
  const { data: project, error, isLoading, refetch } = useQuery({
    queryKey: ['project-detail', id], queryFn: () => api.projectDetail(id), refetchInterval: 5000,
  })
  const { data: profiles = [], error: profileError, isSuccess: profilesLoaded, isPending: profilesLoading } = useQuery({ queryKey: ['profiles'], queryFn: api.profiles })
  const pkgIndex = packageIndex(params.get('pkg') ?? saved.pkgIndex, project?.package_list.length ?? 0)
  const selectedKey = project?.package_list[pkgIndex]?.result_key
  const requestedProfile = params.get('profile') ?? saved.profile ?? project?.results.generate?.[selectedKey ?? '']?.profile ?? project?.results.qualify?.profile
  const profile = profiles.some(p => p.name === requestedProfile) ? requestedProfile
    : requestedProfile ? undefined : profiles.length === 1 ? profiles[0].name : undefined
  const href = (route = '', index = pkgIndex, view?: ProjectView) => projectUrl(id, route, { profile, pkgIndex: index }, view)
  const select = (selection: ProjectSelection) => {
    setParams(current => {
      const next = new URLSearchParams(current)
      if (selection.profile !== undefined) next.set('profile', selection.profile)
      if (selection.pkgIndex !== undefined) next.set('pkg', String(selection.pkgIndex))
      next.delete('view') // 新企业或新包从资料准备开始，避免沿用其他包的审阅位置。
      next.delete('requirement')
      next.delete('task')
      next.delete('genTask')
      return next
    }, { replace: true })
  }
  useEffect(() => {
    if (!project || !profilesLoaded) return
    try { sessionStorage.setItem(storageKey, JSON.stringify({ profile, pkgIndex })) } catch { /* URL still preserves the selection. */ }
  }, [storageKey, project, profile, pkgIndex, profilesLoaded])
  // 入口和旧资格链接由 Navigate 一次性带上选择。这里再次写 URL 会覆盖子路由跳转。
  const redirecting = pathname.replace(/\/$/, '') === `/projects/${id}` || pathname.endsWith('/qualify')
  useEffect(() => {
    if (redirecting || !project || !profilesLoaded || (!profile && !project.package_list.length)) return
    if ((profile && params.get('profile') !== profile) || params.get('pkg') !== String(pkgIndex)) {
      setParams(current => {
        const next = new URLSearchParams(current)
        if (profile) next.set('profile', profile)
        next.set('pkg', String(pkgIndex))
        return next
      }, { replace: true })
    }
  }, [redirecting, project, profile, pkgIndex, params, setParams, profilesLoaded])
  const route = pathname.replace(/\/$/, '').split('/').pop()
  const inWorkbench = route === 'workbench'
  const active = route === 'trm' ? 'trm' : inWorkbench ? params.get('view') === 'review' ? 'review' : 'prepare' : 'overview'
  // 仅订阅核对页已读取的工作副本，切换步骤不额外触发原包解析。
  const { data: reviewed } = useQuery({
    queryKey: ['trm', id], queryFn: () => api.purchaseReview(id), enabled: false,
    select: data => data.value.packages,
  })
  // 文件检查会读取版本与文件内容，仅在办理文件时轮询，核对页使用项目已有记录。
  const workflow = useQuery({
    queryKey: ['workflow', id, profile, pkgIndex],
    queryFn: async () => {
      const result = await api.workflow(id, profile ?? '', pkgIndex)
      if ((result.requested_profile != null && result.requested_profile !== profile)
        || (result.pkg_index != null && result.pkg_index !== pkgIndex)
        || (selectedKey && result.result_key && result.result_key !== selectedKey)) {
        throw new Error('投标企业或采购包已变化，请重新选择后重试')
      }
      return result
    },
    enabled: inWorkbench && !!project && !profilesLoading,
    refetchInterval: inWorkbench ? 5000 : false,
  })
  const preparationQuery = useQuery({
    queryKey: ['preparation', id, profile, pkgIndex],
    queryFn: () => api.preparation(id, profile!, pkgIndex),
    enabled: inWorkbench && !!project && !!profile,
  })
  if (!project && error) return <Alert type="error" showIcon message="无法读取项目" description={errorMessage(error)}
    action={<Button onClick={() => void refetch()}>重试</Button>} />
  if (isLoading || !project) return <Spin />
  const ready = projectReady(project)
  const steps = projectSteps(project, { resultKey: selectedKey ?? '', profile },
    inWorkbench ? workflow.data : undefined, inWorkbench && workflow.isError,
    inWorkbench && !preparationQuery.error ? preparationQuery.data : undefined)
  const value = { project, profile, profilesLoading, hasProfiles: !!profiles.length || !!profileError, workflow, preparationQuery, pkgIndex, setProfile: (v: string) => select({ profile: v }),
    setPkgIndex: (v: number) => select({ pkgIndex: v }), href, selectionLocked, setSelectionLocked }
  return <Context.Provider value={value}>
    <Card size="small" className="project-workspace">
      <div className="project-workspace-heading">
        <Space size={[8, 4]} wrap>
          <Typography.Text type="secondary">{project.batch_no && `${project.batch_no} · `}投标截止 {project.deadline}</Typography.Text>
          <DeadlineBadge value={project.deadline} />
        </Space>
        <Space wrap className="project-workspace-buttons">
          {active !== 'overview' && <Button icon={<CalendarOutlined />} aria-expanded={scheduleOpen}
            aria-controls="project-bid-schedule" onClick={() => setScheduleOpen(open => !open)}>
            投标日程 {scheduleOpen ? <UpOutlined /> : <DownOutlined />}
          </Button>}
          <Button onClick={dashboard.go}>{dashboard.label}</Button>
          <Button onClick={() => setDetailsOpen(true)}>项目信息</Button></Space>
      </div>
      <Typography.Title level={1}>{project.batch_name || project.filename}</Typography.Title>
      <div className="project-workspace-selection">
        <div><label htmlFor="project-company">本次投标企业</label><Select id="project-company" placeholder="选择企业档案" value={profile}
          disabled={selectionLocked} onChange={value.setProfile} options={profiles.map(p => ({ value: p.name, label: p.name }))} /></div>
        <div><label htmlFor="project-package">当前采购包</label><Select id="project-package" value={project.package_list.length ? pkgIndex : undefined}
          disabled={selectionLocked || !ready} onChange={value.setPkgIndex} placeholder="采购包尚未读取"
          options={packageOptions(project.package_list, active === 'trm' ? reviewed : undefined)} /></div>
      </div>
      {active !== 'overview' && <div id="project-bid-schedule" hidden={!scheduleOpen}>
        {scheduleOpen && <BidSchedule project={project} />}
      </div>}
      {error && <Alert type="warning" showIcon message="项目状态暂未刷新，已保留当前页面" description={errorMessage(error)}
        action={<Button onClick={() => void refetch()}>重试</Button>} />}
      {profileError && <Alert type="error" message="无法读取企业档案" description={errorMessage(profileError)} />}
      {!profileError && requestedProfile && !profile && profiles.length > 0 && <Alert type="warning" message="原选择的企业已不可用，请重新选择" />}
    </Card>
    <section className="project-workspace-panel">
      <nav className="project-workspace-nav" aria-label="投标办理步骤">
        {steps.map(({ key, title, status }, index) => (
          <button type="button" key={key} disabled={!ready || selectionLocked}
            aria-current={active === key ? 'step' : undefined}
            onClick={() => { if (key !== active) nav(key === 'trm' ? href('trm') : href('workbench', pkgIndex, key)) }}>
            <span className="workspace-step-number">{index + 1}</span>
            <span className="workspace-step-label">{title}<small>{status}</small></span>
          </button>
        ))}
      </nav>
      <div className="project-workspace-content"><Outlet /></div>
    </section>
    <Drawer title="项目信息" width="min(1100px, 96vw)" open={detailsOpen} onClose={() => setDetailsOpen(false)} destroyOnClose><ProjectDetailPage onNavigate={() => setDetailsOpen(false)} /></Drawer>
  </Context.Provider>
}

export function ProjectEntry() {
  const { project, href, pkgIndex, profile, profilesLoading } = useProjectWorkspace()
  if (profilesLoading && project.confirmed) return <Spin />
  const resultKey = project.package_list[pkgIndex]?.result_key ?? ''
  const next = nextProjectAction(project, { resultKey, profile })
  if (project.outcome === 'submitted' || !next.route) return <ProjectDetailPage />
  return <Navigate replace to={href(next.route, pkgIndex, next.view)} />
}

export function QualificationRedirect() {
  const { href, pkgIndex } = useProjectWorkspace()
  return <Navigate replace to={href('workbench', pkgIndex, 'prepare')} />
}
