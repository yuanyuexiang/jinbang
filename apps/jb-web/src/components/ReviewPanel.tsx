import { useRef, useState } from 'react'
import { Alert, Button, Grid, Input, Space, Table, Tag, Typography } from 'antd'
import { FileWordOutlined, SearchOutlined } from '@ant-design/icons'
import { api, fmtUtc, Finding, GenResult, ReviewResult, WorkflowAction, WorkflowState } from '../api'
import { reviewLevelLabel } from '../uiLabels'
import { reviewAction, type workbenchControls } from '../projectNavigation'

const LEVEL: Record<string, string> = { 否决: 'red', 扣分: 'orange', 建议: 'blue', 需人工: 'purple' }
const REASON: Record<string, string> = {
  technical_conflict: '技术偏差与声明冲突',
  layout_issue: '排版需核对', preparation_incomplete: '资料待确认', plans_unconfirmed: '拟实施响应待确认',
  review_blocked: '有否决风险', placeholders: '有待补充标记', rules_changed: '检查规则已变化',
  inputs_changed: '资料已变化', team_incomplete: '团队安排待完善', confirmation_stale: '确认已失效',
  file_changed: '文件已变化', file_unreadable: '文件读取失败',
}
const ACTION_TITLE: Record<WorkflowAction, string> = {
  wait: '请等待项目任务完成',
  confirm_trm: '请先核对采购信息',
  prepare: '请补齐本包资料，再更新标书',
  regenerate: '本版已失效，请更新标书后重新检查',
  review: '请检查本版投标文件',
  confirm_plans: '请投标负责人逐条审阅并确认拟实施响应',
  resolve: '仍有问题需要处理，暂不能正式导出',
  export: '本版已满足正式导出条件',
}

function ReviewFindings({ review, historical, inspect }: {
  review: ReviewResult; historical: boolean; inspect: (finding: Finding) => void
}) {
  const compact = !Grid.useBreakpoint().md
  const [level, setLevel] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const rows = review.findings.map((finding, key) => ({ ...finding, key }))
  const counts = new Map<string, number>()
  for (const finding of rows) counts.set(finding.level, (counts.get(finding.level) ?? 0) + 1)
  const filtered = rows.filter(row => (!level || row.level === level) &&
    [row.title, row.message, row.rule_id, row.location, row.source].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  return <div className="review-findings">
    <div className="review-filter">
      <strong>{historical ? '上次文件问题（历史参考）' : '需要核对的问题'}</strong>
      <Space size={6} wrap>
        {['', ...counts.keys()].map(key => <Button size="small" aria-pressed={key === level} type={key === level ? 'primary' : 'default'}
          key={key} onClick={() => { setLevel(key); setPage(1) }}>
          {key ? reviewLevelLabel(key) : '全部'} {key ? counts.get(key) : rows.length}
        </Button>)}
      </Space>
      <Input allowClear prefix={<SearchOutlined />} aria-label="搜索检查问题" placeholder="搜索问题、位置或规则"
        value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} />
    </div>
    <Table size="small" showHeader={!compact} scroll={compact ? undefined : { x: 760 }} pagination={{ current: page, pageSize: 10, showSizeChanger: false,
      hideOnSinglePage: true, onChange: setPage, showTotal: n => `共 ${n} 条` }} dataSource={filtered}
      locale={{ emptyText: '没有匹配的问题，请调整筛选条件' }}
      columns={compact ? [{ key: 'issue', render: (_, row) => <div className="review-issue">
        <div><Tag color={LEVEL[row.level]}>{reviewLevelLabel(row.level)}</Tag><strong>{row.title}</strong></div>
        <div>{row.message}</div>
        <Typography.Text type="secondary">{row.rule_id} · {row.location || '未提供具体位置'}</Typography.Text>
        <Button onClick={() => inspect(row)}>对照文件</Button>
      </div> }] : [
        { title: '级别', dataIndex: 'level', width: 106, render: value => <Tag color={LEVEL[value]}>{reviewLevelLabel(value)}</Tag> },
        { title: '问题与说明', render: (_, row) => <><strong>{row.title}</strong> <Typography.Text type="secondary">{row.rule_id}</Typography.Text><div>{row.message}</div></> },
        { title: '位置', dataIndex: 'location', width: '23%', render: location => location || '未提供具体位置' },
        { title: '核查', width: 100, fixed: 'right', render: (_, row) => <Button size="small" onClick={() => inspect(row)}>对照文件</Button> },
      ]} />
  </div>
}

export function versionLabel(gen: GenResult) {
  return [gen.version && `第 ${gen.version} 版`, gen.generated_at && fmtUtc(gen.generated_at),
    gen.generation_mode === 'incomplete_draft' && '待完善草稿'].filter(Boolean).join(' · ')
}

export function focusSection(element: HTMLElement | null) {
  element?.focus({ preventScroll: true })
  element?.scrollIntoView({ block: 'start' })
}

interface ReviewProps {
  id: string
  flow: WorkflowState
  gen: GenResult
  controls: ReturnType<typeof workbenchControls>
  busy: boolean
  onCheck: () => void
  onTodos: () => void
  onConfirm: () => void
  onPrepare: () => void
  onProcurement: () => void
  onExport: (file: string) => void
  onPreview: (preview: { filename?: string; finding?: Finding }) => void
}

export default function ReviewPanel({ id, flow, gen, controls, busy, onCheck, onTodos, onConfirm,
  onPrepare, onProcurement, onExport, onPreview }: ReviewProps) {
  const { review, canReview, canExport } = controls
  const findings = useRef<HTMLDivElement>(null)
  const historical = !!(flow.stale || flow.review_stale)
  const plans = flow.plans
  const confirmPending = !!plans?.count && !plans.confirmed && !flow.stale
  const action = reviewAction(flow, controls)
  const returnToPrepare = ['prepare', 'regenerate'].includes(action) || (action === 'resolve' && !review?.findings.length)
  const check = <Button type={action === 'review' ? 'primary' : 'default'} onClick={onCheck} disabled={busy || !canReview}>
    {review ? '重新检查文件' : '检查文件'}
  </Button>
  const confirm = confirmPending && <Button type={action === 'confirm_plans' ? 'primary' : 'default'}
    disabled={busy || !canReview} onClick={onConfirm}>审阅后确认 {plans.count} 条拟实施响应</Button>
  const reasons = [...new Set(flow.blockers)]
  const hints = [...new Set(flow.issues?.map(issue => REASON[issue.code]).filter(Boolean))]
  const hasTodos = Object.values(gen.todos).some(items => items.length > 0)
  return <>
    <div className="bid-next" data-tone={canExport ? 'success' : action === 'review' || action === 'wait' ? 'info' : 'warning'}>
      <div className="bid-decision">
        <div>
          <div className="bid-version">{versionLabel(gen)}</div>
          <h2 aria-live="polite">{ACTION_TITLE[action]}</h2>
        </div>
        <Space wrap>
          {action === 'confirm_trm' && <Button type="primary" onClick={onProcurement}>核对采购信息</Button>}
          {action === 'resolve' && !!review?.findings.length && <Button type="primary" onClick={() => focusSection(findings.current)}>查看检查问题</Button>}
          {action === 'confirm_plans' && confirm}
          {action !== 'wait' && <Button type={returnToPrepare ? 'primary' : 'default'} disabled={busy} onClick={onPrepare}>
            {returnToPrepare ? '返回准备资料' : '修改资料并更新'}
          </Button>}
          {action !== 'wait' && check}
        </Space>
      </div>
      {!!reasons.length && <div className="bid-reasons">
        {reasons.length === 1 ? reasons[0] : <details>
          <summary>{hints.length > 0 && <>{hints.join('、')} · </>}查看暂不能导出的 {reasons.length} 条原因</summary>
          <ul>{reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
        </details>}
      </div>}
      {canExport && <div>请分别导出下方文件，下载后按采购要求签章和提交。
        {!!review?.findings.length && <Button size="small" type="link" onClick={() => focusSection(findings.current)}>
          仍有 {review.findings.length} 条检查提示，前往核对
        </Button>}
      </div>}
      {confirmPending && action !== 'confirm_plans' && <div className="bid-plans">{confirm}</div>}
      {!flow.stale && !!plans?.count && plans.confirmed && <div>
        {plans.count} 条拟实施响应已由 {plans.confirmed.actor || '未知用户'} 于 {fmtUtc(plans.confirmed.at)} 确认。正式导出时去除拟实施响应前缀，草稿保持原样。
      </div>}
    </div>
    <div className="bid-file-grid">
      {gen.files.map(f => <section key={f} className="bid-file-summary">
        <div className="bid-file-title">
          <FileWordOutlined />
          <strong>{/商务/.test(f) ? '商务文件' : /技术/.test(f) ? '技术文件' : '投标文件'}</strong>
          {!!gen.todos[f]?.length && <Tag color="orange">待补充 {gen.todos[f].length} 处</Tag>}
        </div>
        <Typography.Paragraph type="secondary" ellipsis={{ tooltip: f }}>{f}</Typography.Paragraph>
        {(gen.summary.layout_issues?.[f] ?? []).map(issue => <Typography.Paragraph key={issue} type="danger">{issue}</Typography.Paragraph>)}
        <Space wrap size={12}>
          <Button onClick={() => onPreview({ filename: f })}>查看文件</Button>
          <a href={api.fileUrl(id, f)}>下载草稿</a>
          <Button type={canExport ? 'primary' : 'default'} disabled={busy || !canExport} onClick={() => onExport(f)}>导出正式文件</Button>
        </Space>
      </section>)}
    </div>
    {canExport && !!flow.exports.length && <Alert showIcon type="success" message="本版正式文件" description={
      flow.exports.map(item => <div key={item.docx}>
        <a href={api.fileUrl(id, item.docx)}>下载正式 Word · {item.docx}</a>
        {item.pdf && <>　<a href={api.fileUrl(id, item.pdf)}>下载正式 PDF</a></>}
      </div>) } />}
    <Space wrap>
      {hasTodos && <Button size="small" onClick={onTodos}>查看待补充清单</Button>}
      <Typography.Text type="secondary">排版复核请下载草稿，用 WPS 更新整个目录，再核对分页、跨页表格和签章页。</Typography.Text>
    </Space>
    {!!review?.findings.length && <div ref={findings} tabIndex={-1} className="bid-anchor">
      <ReviewFindings key={JSON.stringify(review.counts)} review={review} historical={historical}
        inspect={finding => onPreview({ finding, filename: gen.files.find(file => finding.location?.includes(file)) })} />
    </div>}
  </>
}
