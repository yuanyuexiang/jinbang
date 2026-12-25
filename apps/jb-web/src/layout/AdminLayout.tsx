import { errorMessage } from '../uiLabels'
import { type ReactNode, useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { Alert, Breadcrumb, Button, Drawer, Dropdown, Form, Grid, Input, Layout, Modal, Tag, Tooltip, message } from 'antd'
import { CheckOutlined, CloseOutlined, DashboardOutlined, DatabaseOutlined, DownOutlined, MenuFoldOutlined, MenuUnfoldOutlined, FileSearchOutlined, SettingOutlined, TeamOutlined } from '@ant-design/icons'
import { api } from '../api'
import { useAuth } from '../auth'
import './AdminLayout.css'
import { COMPANY_NAME, COPYRIGHT_NOTICE } from '../branding'
import SidebarHelp from '../components/SidebarHelp'
import UserAvatar from '../components/UserAvatar'
import ProfileModal from '../components/ProfileModal'
import { DashboardProvider, DashboardTools } from '../dashboard/DashboardTools'
import { DashboardHistory } from '../dashboard/DashboardHistory'
import { preferredHome, saveHome, type HomePage } from '../dashboard/home'

const { Sider, Header, Content } = Layout

const homePages = [
  { path: '/dashboard', title: '投标总览', icon: DashboardOutlined },
  { path: '/projects', title: '投标项目', icon: FileSearchOutlined },
] as const
const navigation = [
  { label: '工作空间', links: [
    ...homePages,
    { path: '/kb', title: '企业资料', icon: DatabaseOutlined },
  ] },
  { label: '系统管理', links: [
    { path: '/users', title: '用户与权限', icon: TeamOutlined },
    { path: '/settings', title: '系统设置', icon: SettingOutlined },
  ] },
]
const sections = navigation.flatMap(group => group.links)

function Navigation({ selected, isAdmin, collapsed, close }: {
  selected: string; isAdmin: boolean; collapsed: boolean; close?: () => void
}) {
  return <div className={`admin-sidebar-panel${collapsed ? ' is-compact' : ''}`}>
    <div className="admin-brand">
      <Link to="/" className="admin-logo" aria-label="金榜首页" onClick={close}>
        <img className="admin-logo-icon" src="/logo.svg" alt="" />
        <span className="admin-logo-name">金榜<small>JINBANG</small></span>
      </Link>
      {close && <button type="button" aria-label="关闭侧栏" onClick={close}><CloseOutlined /></button>}
    </div>
    <nav className="admin-navigation" aria-label="主导航">
      <div className="admin-nav-track">
        {navigation.map(group => <div role="group" aria-label={group.label} key={group.label}>
          <div className="admin-nav-label" aria-hidden="true">{group.label}</div>
          {group.links.map(({ path, title, icon: Icon }) => {
            if (path === '/users' && !isAdmin) return null
            const active = path === selected
            return <Tooltip key={path} placement="right" title={collapsed ? title : null} trigger={['hover', 'focus']}>
              <Link className="admin-nav-link" to={path}
                aria-current={active ? 'page' : undefined} aria-label={title} onClick={close}>
                <Icon aria-hidden="true" /><span className="admin-nav-title">{title}</span>
              </Link>
            </Tooltip>
          })}
        </div>)}
      </div>
    </nav>
    <footer className="admin-sidebar-footer">
      {!collapsed && <div className="admin-sidebar-signature">
        <span className="admin-signature-accent" /><strong>金榜 · 投标准备助手</strong><p>专业准备，从容投标</p>
      </div>}
      <SidebarHelp collapsed={collapsed} />
    </footer>
  </div>
}

/** 改密弹窗：初始密码/管理员重置后 must_change_password 为真时自动弹出。 */
function PasswordModal({ open, onClose, forced }: { open: boolean; onClose: () => void; forced: boolean }) {
  const [form] = Form.useForm()
  const refresh = useAuth((s) => s.refresh)
  const submit = async () => {
    const v = await form.validateFields()
    try { await api.changePassword(v.old_password, v.new_password); message.success('密码已修改'); await refresh(); form.resetFields(); onClose() } catch (e) { message.error(errorMessage(e)) }
  }
  return (
    <Modal okText="保存" className="jb-dialog" centered cancelText="取消" open={open} title="修改密码" onOk={submit} onCancel={forced ? undefined : onClose} closable={!forced} maskClosable={false}
      cancelButtonProps={{ style: forced ? { display: 'none' } : undefined }} destroyOnClose>
      {forced && <Alert type="warning" showIcon message="当前是初始密码，请先修改后再使用系统" style={{ marginBottom: 12 }} />}
      <Form form={form} layout="vertical">
        <Form.Item name="old_password" label="原密码" rules={[{ required: true }]}><Input.Password /></Form.Item>
        <Form.Item name="new_password" label="新密码（8～128 个字符）" rules={[{ required: true, min: 8, max: 128, message: '请输入 8～128 位密码' }]}><Input.Password /></Form.Item>
        <Form.Item name="confirm" label="确认新密码" dependencies={['new_password']} rules={[{ required: true }, ({ getFieldValue }) => ({ validator: (_, v) => v === getFieldValue('new_password') ? Promise.resolve() : Promise.reject(new Error('两次输入不一致')) })]}><Input.Password /></Form.Item>
      </Form>
    </Modal>
  )
}

/** 登录后各页共用的主导航与账号菜单。 */
export default function AdminLayout({ children }: { children: ReactNode }) {
  const { pathname: rawPath, search } = useLocation()
  const pathname = rawPath.toLowerCase().replace(/\/+$/, '') || '/'
  const nav = useNavigate()
  const { user, devSecret, logout } = useAuth()
  const screens = Grid.useBreakpoint()
  const mobile = screens.md === false
  const compact = screens.lg === false
  const [smallOpen, setSmallOpen] = useState(false)
  const [desktopCollapsed, setDesktopCollapsed] = useState(() => {
    try { return localStorage.getItem('jinbang.sidebar.collapsed') === 'true' }
    catch { return false }
  })
  const collapsed = compact ? !smallOpen : desktopCollapsed
  useEffect(() => setSmallOpen(false), [mobile, compact])
  const toggleSidebar = () => {
    if (compact) return setSmallOpen(!smallOpen)
    const next = !desktopCollapsed
    setDesktopCollapsed(next)
    try { localStorage.setItem('jinbang.sidebar.collapsed', String(next)) }
    catch { /* Storage may be unavailable; keep the current session usable. */ }
  }
  const [pwOpen, setPwOpen] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)
  const [home, setHome] = useState(() => preferredHome(user?.id ?? ''))
  const chooseHome = (path: HomePage, title: string) => {
    if (!user || !saveHome(user.id, path)) {
      message.warning('浏览器未能保存首页偏好，请检查本地存储设置')
      return
    }
    setHome(path)
    message.success(`本机默认首页已设为「${title}」`)
  }
  const { path: selected, title: section } = sections.find(({ path }) =>
    pathname === path || pathname.startsWith(`${path}/`)) ?? sections[0]
  const isAdmin = user?.role === 'admin'
  const page = pathname.endsWith('/workbench') ? new URLSearchParams(search).get('view') === 'review'
    ? { title: '检查并导出', description: '检查当前版本，处理问题，并导出正式投标文件。' }
    : { title: '准备投标文件', description: '准备本包资料与安排，生成商务和技术文件。' }
    : pathname.endsWith('/qualify') ? { title: '检查投标资格', description: '对照招标要求，逐项核查企业资格与证明材料。' }
    : pathname.endsWith('/trm') ? { title: '核对采购信息', description: '对照采购原件，核对项目、包号、关键条款和人员、业绩要求。' }
    : pathname.startsWith('/projects/') ? { title: '项目概览', description: '掌握项目进度、关键日期和生成的文件。' }
    : pathname.startsWith('/kb/') ? { title: '企业档案', description: '填写和更新企业信息，并上传投标所需的证明材料。' }
    : selected === '/kb' ? { title: section, description: '集中管理企业信息、证照、人员、业绩与产品资料。' }
    : selected === '/settings' ? { title: section, description: '管理评分标准、文件检查规则和 AI 服务。' }
    : selected === '/users' ? { title: section, description: '管理团队账号、角色与价格数据访问权限。' }
    : { title: section, description: '从导入招标文件开始，有序推进每一个投标项目。' }

  return (
    <DashboardProvider key={user?.id}>
      <DashboardHistory>
        <Layout className="admin-shell">
          {mobile ? <Drawer placement="left" width="min(280px, 86vw)" closable={false} destroyOnHidden
            rootClassName="admin-mobile-nav" aria-label="导航菜单" styles={{ body: { padding: 0 } }}
            open={smallOpen} onClose={() => setSmallOpen(false)}>
            <Navigation selected={selected} isAdmin={isAdmin} collapsed={false} close={() => setSmallOpen(false)} />
          </Drawer> : <Sider className="admin-sidebar" collapsed={collapsed} collapsedWidth={72} width={224}>
            <Navigation selected={selected} isAdmin={isAdmin} collapsed={collapsed} />
          </Sider>}
          <Layout className="admin-main">
            <Header className="admin-header">
              <Button type="text" className="admin-menu-toggle" aria-label={collapsed ? '展开导航' : '收起导航'}
                aria-expanded={!collapsed} icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />} onClick={toggleSidebar} />
              <Breadcrumb items={page.title === section ? [{ title: section }] : [{ title: <Link to={selected}>{section}</Link> }, { title: page.title }]} />
              <div className="admin-header-spacer" />
              {user && !user.must_change_password && <DashboardTools />}
              {user && (
                <Dropdown trigger={['click']} autoFocus
                  onOpenChange={open => { if (open) setHome(preferredHome(user.id)) }}
                  menu={{ selectable: true, selectedKeys: [home], items: [
                  { key: 'profile', label: '个人资料', disabled: user.must_change_password, onClick: () => setProfileOpen(true) },
                  { key: 'pw', label: '修改密码', onClick: () => setPwOpen(true) },
                  { type: 'divider' },
                  { type: 'group', label: '默认首页（本机）', children: homePages.map(({ path, title }) => ({
                    key: path, label: title, role: 'menuitemradio', 'aria-checked': home === path,
                    extra: home === path ? <CheckOutlined aria-hidden="true" /> : undefined,
                    disabled: user.must_change_password, onClick: () => chooseHome(path, title),
                  })) },
                  { type: 'divider' },
                  { key: 'logout', label: '退出登录', onClick: () => { logout(); nav('/login') } },
                ] }}>
                  <button type="button" className="admin-user-menu" aria-haspopup="menu"
                    aria-label={`用户菜单，${user.display_name || user.username}，${user.role_cn}${user.can_view_price ? '，可见价格' : ''}`}>
                    <UserAvatar user={user} size={30} />
                    <span className="admin-user-name">{user.display_name || user.username}</span>
                    <Tag color={isAdmin ? 'gold' : 'blue'} style={{ marginInlineEnd: 0 }}>{user.role_cn}</Tag>
                    {user.can_view_price && <Tag color="green" style={{ marginInlineEnd: 0 }}>可见价格</Tag>}
                    <DownOutlined style={{ fontSize: 10 }} />
                  </button>
                </Dropdown>
              )}
            </Header>
            <Content className="admin-content">
              {selected !== '/dashboard' && selected !== '/projects' && <div className="admin-page-heading"><div><h1>{page.title}</h1><p>{page.description}</p></div><span className="admin-workspace-label">{COMPANY_NAME}</span></div>}
              {isAdmin && devSecret && <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="系统正在使用默认安全密钥，存在账号冒用风险。请联系系统维护人员设置专用安全密钥（JB_SECRET_KEY）。" />}
              {user?.must_change_password ? <Alert type="info" message="请先完成初始密码修改，再使用系统。" /> : children}
            </Content>
            <footer className="admin-copyright">{COPYRIGHT_NOTICE}</footer>
          </Layout>
          {profileOpen && <ProfileModal onClose={() => setProfileOpen(false)} />}
          <PasswordModal open={pwOpen || !!user?.must_change_password} forced={!!user?.must_change_password} onClose={() => setPwOpen(false)} />
        </Layout>
      </DashboardHistory>
    </DashboardProvider>
  )
}
