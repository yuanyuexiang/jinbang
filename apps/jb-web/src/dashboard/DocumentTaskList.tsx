import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Badge, Button, Empty, Progress, Spin, Tooltip } from 'antd'
import { ArrowRightOutlined, CheckCircleFilled, CloseCircleFilled, CloudSyncOutlined, HistoryOutlined, SyncOutlined, WarningOutlined } from '@ant-design/icons'
import { type DocumentTask, fmtUtc } from '../api'
import { useDocumentTasks, documentTaskElapsed, documentTaskPercent, documentTaskUrl } from '../documentTasks'
import { documentTaskAction } from '../documentTaskModel'
import { taskActive } from '../projectNavigation'
import { taskMessageLabel } from '../uiLabels'
import './DocumentTaskList.css'

export function DocumentTaskButton({ onOpen }: { onOpen: () => void }) {
  const { tasks, unread, error } = useDocumentTasks()
  const active = tasks.filter(t => t.mine && taskActive(t.status))
  const failed = unread.some(t => t.status === 'failed')
  const tone = error ? 'warning' : active.length ? 'running' : failed ? 'failed' : unread.length ? 'done' : 'idle'
  const label = error ? '正在重连' : active.length > 1 ? active.length + ' 个任务进行中'
    : active.length ? active[0].status === 'queued' ? '排队中' : '生成中 ' + documentTaskPercent(active[0]) + '%'
      : failed ? '生成失败' : unread.length ? '草稿已生成' : ''
  const icon = error ? <WarningOutlined /> : active.length ? <SyncOutlined spin />
    : failed ? <CloseCircleFilled /> : unread.length ? <CheckCircleFilled /> : <HistoryOutlined />
  const title = ['后台任务', label, unread.length ? unread.length + ' 条未读' : ''].filter(Boolean).join(' · ')
  return <Tooltip title={title}>
    <button className="jb-doc-trigger" data-tone={tone} type="button" onClick={onOpen} aria-label={title} aria-haspopup="dialog">
      <Badge dot={!!unread.length} color={failed ? '#cf3b39' : '#00846b'}>{icon}</Badge>
      {label && <span className="jb-doc-label">{label}</span>}
    </button>
  </Tooltip>
}

function TaskCard({ task, unread, onClick }: { task: DocumentTask; unread: boolean; onClick: () => void }) {
  const active = taskActive(task.status)
  const failed = task.status === 'failed'
  const status = { queued: '排队中', running: '生成中', done: '已生成', failed: '生成失败' }[task.status]
  const context = [task.profile, task.package_label, task.version && 'V' + String(task.version).padStart(3, '0')].filter(Boolean).join(' · ')
  return <Link className="jb-doc-card" data-status={task.status} to={documentTaskUrl(task)} onClick={onClick}>
    <div className="jb-doc-heading">
      <strong>{unread && <i aria-label="未读" />}{task.project_name}</strong>
      <span>{status}</span>
    </div>
    {context && <div>{context}</div>}
    {active && <Progress percent={documentTaskPercent(task)} status="active" size="small" />}
    {(active || failed) && <div className="jb-doc-stage">{taskMessageLabel(task.message) || (failed ? '请进入项目核对生成条件' : '等待开始生成')}</div>}
    <div className="jb-doc-footer">
      <span>{active ? '已用时 ' + documentTaskElapsed(task) : fmtUtc(task.updated_at)}</span>
      <span>{documentTaskAction(task)} <ArrowRightOutlined /></span>
    </div>
  </Link>
}

export function DocumentTaskList({ close }: { close: () => void }) {
  const { tasks, unread, markRead, error, loading, refreshTasks } = useDocumentTasks()
  const mine = tasks.filter(t => t.mine)
  const running = mine.filter(t => taskActive(t.status))
  const recent = mine.filter(t => !taskActive(t.status))
  const [, tick] = useState(0)
  useEffect(() => {
    if (!running.length) return
    const timer = window.setInterval(() => tick(n => n + 1), 1000)
    return () => window.clearInterval(timer)
  }, [running.length])
  const renderTask = (task: DocumentTask) => <TaskCard key={task.id} task={task} unread={unread.includes(task)}
    onClick={() => { if (!taskActive(task.status)) markRead([task.id]); close() }} />
  return <section className="jb-doc-list" aria-label="我发起的生成任务">
    {error && <Alert type="warning" showIcon message="暂时无法更新进度，正在重试" description="已保留上次查询的状态。"
      action={<Button onClick={refreshTasks} size="small">重试</Button>} />}
    {loading && <Spin />}
    {!mine.length && !loading && !error && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无草稿生成任务" />}
    {!!running.length && <>
      <h3><CloudSyncOutlined /> 进行中 ({running.length})</h3>
      <p>您可以切换页面，草稿生成后会收到提醒。</p>
      {running.map(renderTask)}
    </>}
    {!!recent.length && <>
      <h3>最近结果 {!!unread.length && <Button size="small" type="link" onClick={() => markRead(unread.map(t => t.id))}>全部标为已读</Button>}</h3>
      {recent.map(renderTask)}
    </>}
  </section>
}
