import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Button, Progress, Space } from 'antd'
import { fmtUtc, type DocumentTask } from '../api'
import { documentTaskElapsed, documentTaskPercent, documentTaskUrl } from '../documentTasks'
import type { ProjectView } from '../projectNavigation'
import { taskMessageLabel } from '../uiLabels'

function Elapsed({ task }: { task: DocumentTask }) {
  const [, tick] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => tick(n => n + 1), 1000)
    return () => window.clearInterval(timer)
  }, [])
  return <span>已用时 {documentTaskElapsed(task)}</span>
}

interface Props {
  task: DocumentTask
  step: ProjectView
  sameSelection: boolean
  onPrepare: () => void
  onReview: () => void
  onRetry?: () => void
  retryWarning?: string
  onDismiss?: () => void
}

export default function GenerationProgress({ task, step, sameSelection, onPrepare, onReview, onRetry, retryWarning, onDismiss }: Props) {
  const selection = [task.profile, task.package_label, task.version && '第 ' + task.version + ' 版'].filter(Boolean).join(' · ')
  if (task.status === 'failed') return <Alert type="error" showIcon closable={!!onDismiss} onClose={onDismiss}
    message="投标文件生成失败" description={<Space direction="vertical" style={{ overflowWrap: 'anywhere' }}>
      <div>{selection} · {fmtUtc(task.updated_at)}</div>
      <div>{taskMessageLabel(task.message) || '请核对采购文件和企业资料后重试'}</div>
      {retryWarning && <div>{retryWarning}</div>}
      {onRetry && <div>沿用原设置：{task.with_draft ? '开启' : '关闭'} AI 起草技术方案</div>}
      <Space wrap>
        {step !== 'prepare' && <Button onClick={onPrepare}>返回准备资料</Button>}
        {onRetry && <Button type="primary" onClick={onRetry}>重新生成</Button>}
      </Space>
    </Space>} />
  if (task.status === 'done') return <section className="bid-next bid-decision" data-tone="success">
    <div><h2>投标文件草稿已生成</h2>{selection} · {fmtUtc(task.updated_at)}</div>
    <Button type="primary" onClick={onReview}>查看草稿</Button>
  </section>
  return <section className="bid-next" aria-label="投标文件生成进度">
    <div className="bid-decision">
      <div><h2>{task.status === 'queued' ? '草稿生成任务排队中' : '正在生成投标文件草稿'}</h2>{selection}</div>
      <Elapsed task={task} />
    </div>
    <Progress percent={documentTaskPercent(task)} status="active" aria-label="草稿生成进度" />
    <div role="status">{taskMessageLabel(task.message) || '等待开始生成'}</div>
    <div className="bid-decision">
      <div className="bid-version">{task.mine ? '可以切换页面，系统会在后台继续生成，完成后会通知您。' : '其他用户正在生成本项目文件，完成后可继续操作。'}</div>
      {step === 'generate' && sameSelection ? <Button onClick={onPrepare}>返回准备资料</Button>
        : <Link to={documentTaskUrl(task)}>查看详情</Link>}
    </div>
  </section>
}
