import { useEffect } from 'react'
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { Spin } from 'antd'
import AdminLayout from './layout/AdminLayout'
import { useAuth } from './auth'
import { DocumentTaskProvider } from './documentTasks'
import LoginPage from './pages/LoginPage'
import DashboardPage from './pages/DashboardPage'
import { homeTarget } from './dashboard/home'
import ProjectsPage from './pages/ProjectsPage'
import ProjectDetailPage from './pages/ProjectDetailPage'
import TrmConfirmPage from './pages/TrmConfirmPage'
import WorkbenchPage from './pages/WorkbenchPage'
import KbListPage from './pages/kb/KbListPage'
import KbCompanyPage from './pages/kb/KbCompanyPage'
import SettingsPage from './pages/settings/SettingsPage'
import UsersPage from './pages/UsersPage'
import ProjectWorkspace, { ProjectEntry, QualificationRedirect } from './components/ProjectWorkspace'

/** 旧链接 /profiles/:name → 知识库企业页。 */
function ProfileRedirect() {
  const { name = '' } = useParams()
  return <Navigate to={`/kb/${encodeURIComponent(name)}`} replace />
}

function HomeRedirect() {
  const { search } = useLocation()
  return <Navigate to={homeTarget(search)} replace />
}

/** 未登录 → 登录页（带回跳）；管理员专属路由对成员重定向首页。 */
function Guard({ admin, children }: { admin?: boolean; children: JSX.Element }) {
  const { user, loaded, signedOut } = useAuth()
  const loc = useLocation()
  if (!loaded) return <Spin style={{ display: 'block', margin: '20vh auto' }} />
  // 主动退出不携带上一账号的页面地址。访客打开的直达链接保留原目标。
  if (!user && signedOut) return <Navigate to="/login" replace />
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />
  if (admin && user.role !== 'admin') return <Navigate to="/" replace />
  return children
}

export default function App() {
  const load = useAuth((s) => s.load)
  const userId = useAuth(s => s.user?.id)
  useEffect(() => { load() }, [load])
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/*" element={
        <Guard>
          <DocumentTaskProvider key={userId}>
            <AdminLayout>
              <Routes>
                <Route path="/" element={<HomeRedirect />} />
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/projects" element={<ProjectsPage />} />
                <Route path="/projects/:id" element={<ProjectWorkspace />}>
                  <Route index element={<ProjectEntry />} />
                  <Route path="files" element={<ProjectDetailPage />} />
                  <Route path="trm" element={<TrmConfirmPage />} />
                  <Route path="qualify" element={<QualificationRedirect />} />
                  <Route path="workbench" element={<WorkbenchPage />} />
                </Route>
                <Route path="/kb" element={<KbListPage />} />
                <Route path="/kb/:name" element={<KbCompanyPage />} />
                <Route path="/profiles/:name" element={<ProfileRedirect />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="/users" element={<Guard admin><UsersPage /></Guard>} />
              </Routes>
            </AdminLayout>
          </DocumentTaskProvider>
        </Guard>
      } />
    </Routes>
  )
}
