import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Alert, Button, Drawer, Dropdown, Modal, Select, Tag, message } from 'antd'
import { MoreOutlined, UserOutlined } from '@ant-design/icons'
import { api, type Project } from '../api'
import { useAuth } from '../auth'
import { projectReady, projectUrl, taskActive } from '../projectNavigation'
import { errorMessage } from '../uiLabels'
import { packageStep, type DashboardRow } from './model'

function AssignProject({ project, close }: { project: Project; close: () => void }) {
  const user = useAuth(s => s.user)!
  const admin = user.role === 'admin'
  const [owner] = useState(project.assignee)
  const [id, setId] = useState<string | null>(admin ? owner?.id ?? null : owner ? null : user.id)
  const [search, setSearch] = useState('')
  const qc = useQueryClient()
  const people = useQuery({
    queryKey: ['assignees', user.id, search], enabled: admin, gcTime: 0,
    queryFn: async () => (await api.users({ active: 'enabled', q: search, page_size: 50 })).rows
      .map(u => ({ value: u.id, label: u.display_name === u.username ? u.username : `${u.display_name}（${u.username}）` })),
  })
  const assign = useMutation({
    mutationFn: () => api.assign(project.id, id, owner?.id ?? null),
    onSuccess: () => { message.success('已更新内部经办人'); close() },
    onError: e => message.error(errorMessage(e)),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['projects', 'index'] })
      void qc.invalidateQueries({ queryKey: ['project-detail', project.id] })
    },
  })
  const changed = (owner?.id ?? null) !== (project.assignee?.id ?? null)
  const options = people.data ?? []
  return <Modal open title={admin ? '设置内部经办人' : owner ? '取消认领' : '认领项目'}
    onCancel={close} confirmLoading={assign.isPending} onOk={() => assign.mutate()} okText="确认" cancelText="取消"
    okButtonProps={{ disabled: changed || id === (owner?.id ?? null) }}>
    <p>{project.batch_name || project.filename}</p>
    <p>内部经办人只负责系统待办，不写入标书。请在{projectReady(project) && project.confirmed
      ? <Link to={projectUrl(project.id, 'workbench', {}, 'prepare')} onClick={close}>准备投标文件</Link>
      : '“准备投标文件”'}中从企业人员库选择项目负责人、授权委托人和其他主要人员。</p>
    {changed ? <Alert type="warning" message="内部经办人已变化，请关闭后重新核对" /> : admin ?
      <Select aria-label="内部经办人" style={{ width: '100%' }} showSearch allowClear filterOption={false}
        disabled={assign.isPending} placeholder="未分配，输入姓名或账号搜索" value={id}
        onSearch={setSearch} onChange={v => setId(v ?? null)} loading={people.isLoading}
        notFoundContent={people.isError ? '暂时无法读取成员' : '未找到启用的成员'}
        options={owner && !options.some(o => o.value === owner.id) ? [{ label: owner.name, value: owner.id }, ...options] : options} />
      : <p>{owner ? '取消后项目将恢复未分配状态。' : '认领后，这个项目将计入你的待办项目。'}</p>}
  </Modal>
}

export function PackageList({ row, close }: { row: DashboardRow; close: () => void }) {
  const task = row.documentTask && taskActive(row.documentTask.status) ? row.documentTask : undefined
  return <Drawer open title="各采购包下一步" onClose={close} width="min(540px, 100vw)">
    <div className="jb-task-list">
      <strong>{row.title}</strong>
      <p>按各包最新生成版本显示，进入后将重新核对企业、采购包和文件。</p>
      {row.packages.map(p => {
        const step = packageStep(row.project.id, p, task)
        return <Link key={p.result_key} to={step.url} onClick={close}>
          <strong>{p.label} · {p.profile || '尚无生成版本'}</strong>
          <span>{task ? step.reason : p.issues.map(i => i.message).join('；') || step.reason}</span>
          <div><Tag color={p.can_export ? 'green' : 'blue'}>{step.lane}</Tag>{step.action} →</div>
        </Link>
      })}
    </div>
  </Drawer>
}

export function Assignee({ project }: { project: Project }) {
  const [open, setOpen] = useState(false)
  const user = useAuth(s => s.user)!
  const admin = user.role === 'admin'
  const editable = !project.outcome && (admin || !project.assignee || project.assignee.id === user.id)
  const label = project.assignee?.name || (editable && !admin ? '认领项目' : '未分配')
  return <>{editable ? <button className="jb-assignee" onClick={() => setOpen(true)} title={admin ? '调整内部经办人' : '管理我的认领'}>
    <UserOutlined /> {label}</button> : <span className="jb-muted">{label}</span>}
    {open && <AssignProject project={project} close={() => setOpen(false)} />}</>
}

export function ProjectActions({ row }: { row: DashboardRow }) {
  const [confirm, setConfirm] = useState(false)
  const [packages, setPackages] = useState(false)
  const p = row.project
  const qc = useQueryClient()
  const remove = useMutation({
    mutationFn: () => api.deleteProject(p.id),
    onSuccess: () => {
      setConfirm(false)
      message.success('项目已删除')
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['document-tasks'] })
    },
    onError: e => message.error(errorMessage(e)),
  })
  const ready = projectReady(p)
  return <div className="jb-actions">
    <Link className="jb-next" to={row.url}>{row.action}</Link>
    <Dropdown trigger={['click']} menu={{ items: [
      ...(row.packages.length ? [{ key: 'packages', label: '各包下一步', onClick: () => setPackages(true) }] : []),
      { key: 'project', label: <Link to={projectUrl(p.id)}>进入项目</Link> },
      { key: 'trm', disabled: !ready, label: ready ? <Link to={projectUrl(p.id, 'trm')}>查看采购信息</Link> : '查看采购信息' },
      { key: 'prepare', disabled: !ready, label: ready ? <Link to={projectUrl(p.id, 'workbench', {}, 'prepare')}>准备投标文件</Link> : '准备投标文件' },
      { type: 'divider' },
      { key: 'delete', label: '删除项目', danger: true, onClick: () => setConfirm(true) },
    ] }}><Button size="small" type="text" aria-label="更多项目操作" icon={<MoreOutlined />} /></Dropdown>
    {packages && <PackageList row={row} close={() => setPackages(false)} />}
    <Modal open={confirm} title="删除项目及其生成的文件？" onOk={() => remove.mutate()} okText="删除" cancelText="取消"
      confirmLoading={remove.isPending} okButtonProps={{ danger: true }} onCancel={() => setConfirm(false)}>
      将永久删除「{row.title}」和关联文件，无法撤销。
    </Modal>
  </div>
}
