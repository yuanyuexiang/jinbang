import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Collapse, Empty, Modal, Progress, Select, Space, Spin, Switch, Table, Tabs, Tag, Typography, message } from 'antd'
import { api, fmtUtc, Finding, ItemScore, WorkflowAction } from '../api'
import { errorMessage, purchaseWarningLabel, reviewLevelLabel, scoreKindLabel, scoreMethodLabel, taskMessageLabel } from '../uiLabels'
import { projectView, ProjectView, taskFinished, workbenchControls } from '../projectNavigation'
import { useTask } from '../useTask'
import MaterialPicker from '../components/MaterialPicker'
import PreparationPanel from '../components/PreparationPanel'
import { useProjectWorkspace } from '../components/ProjectWorkspace'
import RequirementsPanel from '../components/RequirementsPanel'
import QualificationPanel from '../components/QualificationPanel'
import OutputPreview from '../components/OutputPreview'

const LEVEL: Record<string, string> = { 否决: 'red', 扣分: 'orange', 建议: 'blue', 需人工: 'purple' }
const VERDICT: Record<string, string> = { satisfied: 'green', deviation: 'red', unknown: 'orange', missing: 'default' }
const VERDICT_CN: Record<string, string> = { satisfied: '满足', deviation: '偏差', unknown: '待确认', missing: '待补充' }

const ACTION_TITLE: Record<WorkflowAction, string> = {
  wait: '请等待项目任务完成',
  confirm_trm: '请先核对采购信息',
  prepare: '请先核对本包投标准备',
  regenerate: '请更新标书后重新检查',
  review: '请检查本版投标文件',
  confirm_plans: '请投标负责人审阅并确认本版拟实施响应',
  resolve: '请处理以下问题后再导出',
  export: '检查已完成，可以导出正式文件',
}

/** 准备投标文件：起草/生成 → 参数表/待补充 → 检查投标文件 → 预估评分 → 查看提交要求 → 导出。 */
export default function WorkbenchPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const { profile, pkgIndex, href, selectionLocked, setSelectionLocked } = useProjectWorkspace()
  const [searchParams, setSearchParams] = useSearchParams()
  const qc = useQueryClient()
  const [withDraft, setWithDraft] = useState(true)
  const [taskId, setTaskId] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [requirementsOpen, setRequirementsOpen] = useState(false)
  const [preview, setPreview] = useState<{ filename?: string; finding?: Finding }>()
  const { data: flow, refetch: refreshFlow, error: flowError, isPending: loadingFlow } = useQuery({
    queryKey: ['workflow', id, profile, pkgIndex],
    queryFn: () => api.workflow(id, profile ?? '', pkgIndex), refetchInterval: 5000,
  })
  const effectiveTaskId = flow?.active_task_id ?? taskId
  const { data: task, error: taskError } = useTask(effectiveTaskId)
  const step = projectView(searchParams.get('view'))
  const setStep = (value: ProjectView) => setSearchParams(current => {
    const next = new URLSearchParams(current)
    next.set('view', value)
    return next
  }, { replace: true })
  const preparationAnchor = useRef<HTMLDivElement>(null)
  const requirementsAnchor = useRef<HTMLDivElement>(null)
  useEffect(() => { if (requirementsOpen) requirementsAnchor.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }, [requirementsOpen])
  const { data: preparation, error: preparationError, isFetching: preparationLoading } = useQuery({
    queryKey: ['preparation', id, profile, pkgIndex],
    queryFn: () => api.preparation(id, profile!, pkgIndex), enabled: !!profile,
  })
  const readiness = preparation?.readiness
  const running = busy || (!!effectiveTaskId && !taskFinished(task?.status))
  const { generation: gen, review, otherCompany, canReview, canExport } =
    workbenchControls(flow, profile, running || !!flowError)
  const historicalReview = flow?.review_stale || flow?.stale
  const generationLabel = gen ? '更新标书' : '生成标书'
  const goToGeneration = () => {
    setStep('prepare')
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  const [issueCategory, setIssueCategory] = useState<string>()
  const [score, setScore] = useState<{ items: ItemScore[]; tech_total: number | null; tech_max: number; biz_total: number | null; biz_max: number; weighted: number | null } | null>(null)
  const matrixQuery = useQuery({
    queryKey: ['submission-matrix', id, profile, pkgIndex, flow?.generation_id],
    queryFn: () => api.submissionMatrix(id, pkgIndex, profile), enabled: false,
  })
  const matrix = matrixQuery.data?.rows ?? []
  useEffect(() => { setTaskId(undefined); setScore(null); setIssueCategory(undefined); setPreview(undefined); setRequirementsOpen(false) }, [id, profile, pkgIndex])
  useEffect(() => { setSelectionLocked(running); return () => setSelectionLocked(false) }, [running, setSelectionLocked])
  useEffect(() => {
    if (!task || !taskFinished(task.status)) return
    void refreshFlow()
    for (const key of ['trm', 'relationship', 'preparation', 'requirements', 'project-detail', 'qualification']) {
      void qc.invalidateQueries({ queryKey: [key, id] })
    }
    void qc.invalidateQueries({ queryKey: ['projects'] })
    // 其他包或其他浏览器发起的任务只刷新状态，不改变当前用户所在的页面。
    if (task.id === taskId && task.status === 'done') {
      setTaskId(undefined)
      if (task.kind === 'generate') setStep('review')
      if (task.kind === 'parse') nav(href('trm'), { replace: true })
    }
  }, [task?.id, task?.status, refreshFlow, qc, id])

  const run = async (allowIncomplete = false, draftEnabled = withDraft) => {
    if (selectionLocked || running) return
    if (!profile) return message.warning('请选择企业档案')
    setBusy(true)
    setScore(null)
    try {
      const { task_id } = await api.generate(id, profile, pkgIndex, draftEnabled, allowIncomplete)
      setTaskId(task_id)
      setStep('generate')
      await refreshFlow()
    } catch (e) { message.error(errorMessage(e)) } finally { setBusy(false) }
  }
  const draft = () => Modal.confirm({
    title: '生成待完善草稿',
    content: <><p>以下事项尚未完成，生成稿会保留待补充内容提示，不能直接正式导出。</p>
      <ul>{readiness?.confirmations.map(x => <li key={x.task}>{x.title}：{taskMessageLabel(x.message)}</li>)}
      {readiness?.warnings.map((x, i) => <li key={i}>{x}</li>)}</ul></>,
    okText: '仍生成草稿', cancelText: '继续准备', onOk: () => run(true),
  })
  const repair = () => {
    if (running || !readiness || preparationLoading || preparationError) return message.info('请等待准备状态刷新后重试')
    if (readiness.blockers.length) { setStep('prepare'); return message.warning(`请先核对采购信息：${readiness.blockers.join('；')}`) }
    Modal.confirm({ title: 'AI 更新标书并检查', okText: readiness.ready ? '开始更新' : '生成待完善草稿', cancelText: '继续准备',
      content: <><p>系统将重新检索已选资料、起草并检查本包商务和技术文件，旧版本保留。</p>{!readiness.ready && <><p>以下安排未完成，新版仍为待完善草稿：</p><ul>{readiness.confirmations.map(x => <li key={x.task}>{taskMessageLabel(x.message)}</li>)}</ul></>}<p>完成后进入审阅步骤；正式导出仍需通过检查。</p></>,
      onOk: () => { setWithDraft(true); return run(!readiness.ready, true) },
    })
  }
  const doReview = async () => {
    if (!profile || !canReview) return
    setBusy(true)
    try {
      await api.review(id, profile, pkgIndex)
      await refreshFlow()
      void qc.invalidateQueries({ queryKey: ['requirements', id] })
    } catch (e) { message.error(errorMessage(e)) } finally { setBusy(false) }
  }
  const doScore = async () => {
    if (!profile) return
    try { setScore((await api.score(id, profile, pkgIndex, withDraft, flow?.generation_id ?? undefined)).report) }
    catch (e) { message.error(errorMessage(e)) }
  }
  const doMatrix = async () => {
    const { error } = await matrixQuery.refetch()
    if (error) message.error(errorMessage(error))
  }
  const confirmPlans = () => {
    const plans = flow?.plans
    if (!canReview || !profile || !flow?.generation_id || !plans?.count || plans.confirmed) return
    const generationId = flow.generation_id
    Modal.confirm({
      title: `确认 ${plans.count} 条 AI 拟实施响应`,
      okText: '已逐条审阅，确认', cancelText: '暂不确认',
      content: <>
        <p>技术文件中以“拟实施响应（供投标负责人确认）”开头的段落由 AI 起草，属于对外承诺。</p>
        <p>请先下载草稿逐条审阅方法、交付物与承诺是否可行。确认后系统记录确认人和时间，正式导出时去除该前缀。重新生成后需重新确认。</p>
      </>,
      onOk: async () => {
        setBusy(true)
        try {
          await api.confirmPlans(id, profile, pkgIndex, generationId)
          message.success('已确认，正式导出时将去除前缀')
          void qc.invalidateQueries({ queryKey: ['project-detail', id] })
          void qc.invalidateQueries({ queryKey: ['requirements', id] })
        } catch (e) {
          message.error(errorMessage(e))
        } finally {
          await refreshFlow()
          setBusy(false)
        }
      },
    })
  }
  const doExport = async (fn: string) => {
    if (!canExport) return
    setBusy(true)
    try {
      const r = await api.exportFile(id, fn)
      if (r.ok) message.success(r.pdf ? '正式 Word 和 PDF 已生成，请使用下方链接下载' : `正式 Word 已生成；${r.notes.join('；')}`)
      else message.error(`暂时无法导出：${r.blocked_by.join('；')}`)
      await refreshFlow()
    } catch (e) { message.error(errorMessage(e)) } finally { setBusy(false) }
  }

  return (
    <Space className="workspace-page" direction="vertical" style={{ width: '100%' }} size="middle">
      {flowError && <Alert type="error" message="无法读取当前审查状态" description={errorMessage(flowError)} />}
      {taskError && <Alert type="warning" showIcon message="暂时无法读取任务进度，正在重试" description={errorMessage(taskError)} />}
      {task && step !== 'generate' && !taskFinished(task.status) && <Alert type="info" showIcon
        message={task.kind === 'parse' ? '正在重新读取采购文件' : '本项目正在生成标书'}
        description={taskMessageLabel(task.message)} />}
      {task?.status === 'failed' && task.id === taskId && step !== 'generate' && <Alert type="error" showIcon message={taskMessageLabel(task.message)} />}
      {preparationError && <Alert type="error" message="无法读取准备状态，请刷新重试" description={errorMessage(preparationError)} />}
      {otherCompany && <Alert type="info" showIcon message="本包最新标书属于其他企业"
        description="如需查看该版本，请切换投标企业。也可以为当前企业准备并生成新的标书。" />}
      {step === 'prepare' && <>
      {!profile && <Alert type="info" showIcon message="请先选择本次投标企业" />}
      <Card size="small" title={<Space wrap><span>本包投标文件</span>{gen?.version && <Typography.Text type="secondary" style={{ fontSize: 13 }}>第 {gen.version} 版 · {fmtUtc(gen.generated_at)}</Typography.Text>}</Space>} extra={<Space wrap>
        {gen && <Button disabled={running} onClick={() => setStep('review')}>查看已有文件</Button>}
        <Button type="primary" loading={running} disabled={selectionLocked || running || !profile || !readiness || !!preparationError || preparationLoading}
          onClick={() => readiness?.ready ? void run() : readiness?.blockers.length ? nav(href('trm')) : preparationAnchor.current?.scrollIntoView({ behavior: 'smooth' })}>
          {!profile ? '请先选择企业' : readiness?.ready ? generationLabel : readiness?.blockers.length ? '核对采购信息' : '补充资料'}
        </Button></Space>}>
        <div className="bid-file-grid">{['商务文件', '技术文件'].map((name, i) => <div className="bid-file-summary" key={name}>
          <Typography.Text strong>{name}</Typography.Text>
          <Typography.Paragraph type="secondary">{i === 0 ? '企业信息、授权与证明材料' : '技术响应、实施方案与人员安排'}</Typography.Paragraph>
          <Tag>{gen?.files.some(f => f.includes(i === 0 ? '商务' : '技术')) ? '已有生成文件' : '待生成'}</Tag>
        </div>)}</div>
        {!!readiness?.blockers.length && <Alert style={{ marginTop: 12 }} type="error" message="请先核对采购信息" description={<ul>{readiness.blockers.map((x, i) => <li key={i}>{x}</li>)}</ul>} />}
        {!!readiness?.confirmations.length && <Typography.Paragraph style={{ marginTop: 12 }}>待确认：{readiness.confirmations.map(x => x.title).join('、')}。</Typography.Paragraph>}
        {!readiness?.ready && <Button type="link" disabled={running || !profile || !readiness || !!readiness.blockers.length || !!preparationError || preparationLoading} onClick={draft}>先生成待完善草稿</Button>}
      </Card>
      {profile && <QualificationPanel key={`qualification:${id}:${profile}:${pkgIndex}`} disabled={running} />}
      {!!flow?.preflight?.length && <Alert showIcon type={flow.preflight.some(x => x.blocking) ? 'error' : 'warning'} message="采购文件有事项需要核对"
        action={<Button onClick={() => nav(href('trm'))}>前往核对</Button>} description={<Collapse ghost size="small" defaultActiveKey={['details']} items={[{ key: 'details', label: '查看原因', children: <ul>{flow.preflight.map((x, i) => <li key={i}>{purchaseWarningLabel(x.message)} · {x.action}</li>)}</ul> }]} />} />}
      {gen && flow?.stale && !running && <Alert showIcon type="warning" message="本版标书已失效"
        description="请核对本包资料后更新标书。可在“检查并导出”中查看具体原因。" />}
      <div ref={preparationAnchor}>
      {profile && <PreparationPanel key={`preparation:${id}:${profile}:${pkgIndex}`} id={id} profile={profile} pkgIndex={pkgIndex} disabled={running} onRepair={repair} onCheck={() => setRequirementsOpen(true)} onSaved={() => { setScore(null); void refreshFlow() }} />}
      </div>
      {profile && <Collapse items={[{ key: 'materials', label: '选择本包使用的证明材料', children: <MaterialPicker key={`${id}:${profile}:${pkgIndex}`} id={id} profile={profile} pkgIndex={pkgIndex} disabled={running} onSaved={() => { setScore(null); void refreshFlow(); void qc.invalidateQueries({ queryKey: ['preparation', id] }); void qc.invalidateQueries({ queryKey: ['qualification', id] }); void qc.invalidateQueries({ queryKey: ['requirements', id] }) }} /> }]} />}

      <Collapse items={[{ key: 'options', label: '生成设置与详细依据', children: <Space direction="vertical" style={{ width: '100%' }}>
        <Space>AI 起草技术方案<Switch aria-label="技术方案起草" disabled={running} checked={withDraft} onChange={setWithDraft} /></Space>
        {!!readiness?.warnings.length && <ul>{readiness.warnings.map((x, i) => <li key={i}>{x}</li>)}</ul>}
        <Button onClick={() => setRequirementsOpen(true)}>查看采购要求与证据</Button>
        <Button disabled={running} onClick={async () => {
          setBusy(true)
          try {
            const preview = await api.reparsePreview(id)
            Modal.confirm({ title:'核对重新解析的变化', width:680, okText:'归档并重解析', cancelText:'保留现状',
              content:<><p>重新解析会归档现有确认版和草稿，完成后须重新核对。原人工修正不会自动覆盖新原件。</p>
                <div style={{maxHeight:340,overflow:'auto'}}>{preview.changes.length ? preview.changes.map((c,i)=><p key={i}><strong>{c.label}</strong> {c.before} → {c.after}</p>) : '主要字段未发现差异'}</div></>,
              onOk: async () => {
                try { const result = await api.reparse(id,preview.revision); setTaskId(result.task_id); await refreshFlow() }
                catch(e){message.error(errorMessage(e))}
              } })
          } catch (e) { message.error(errorMessage(e)) } finally { setBusy(false) }
        }}>预览并重新解析原文件</Button>
      </Space> }]} />
      </>}
      {step === 'generate' && <Card title="生成标书">
        <Typography.Paragraph>使用本包已保存的资料生成商务、技术文件。已有版本会保留，生成后进入审阅。</Typography.Paragraph>
        {task && task.status !== 'done' && <><Progress percent={Math.round(task.progress * 100)} status={task.status === 'failed' ? 'exception' : 'active'} /><Typography.Paragraph>{taskMessageLabel(task.message)}</Typography.Paragraph></>}
        {!running && !readiness?.ready && <Alert type="warning" message="准备状态已变化，请返回准备资料核对，或明确生成待完善草稿。" />}
        <Space>
          <Button disabled={running} onClick={() => setStep('prepare')}>返回准备资料</Button>
          <Button type="primary" onClick={() => void run()} disabled={running || !profile || !readiness?.ready || !!preparationError || preparationLoading}>{generationLabel}</Button>
          {gen && <Button disabled={running} onClick={() => setStep('review')}>审阅已有版本</Button>}
        </Space>
      </Card>}
      <div hidden={step !== 'review'}>
      {loadingFlow && <Spin />}
      {!gen && !loadingFlow && !flowError && !running && <Empty description={!profile ? '请先选择本次投标企业' : '当前企业尚未生成本包标书'}>
        {flow?.next_action === 'confirm_trm'
          ? <Button type="primary" onClick={() => nav(href('trm'))}>核对采购信息</Button>
          : <Button type="primary" onClick={goToGeneration}>前往准备资料</Button>}
      </Empty>}
      {gen && <>
        <Card size="small" title={<Space wrap><span>本包投标文件</span>{gen?.version && <Typography.Text type="secondary" style={{ fontSize: 13 }}>第 {gen.version} 版 · {fmtUtc(gen.generated_at)}</Typography.Text>}</Space>} extra={<Button disabled={running} onClick={() => setStep('prepare')}>修改资料并更新</Button>}>
          <div className="bid-file-grid">{gen.files.map((f) => <div className="bid-file-summary" key={f}>
            <Typography.Text strong>{/商务/.test(f) ? '商务文件' : /技术/.test(f) ? '技术文件' : f}</Typography.Text>
            <Typography.Paragraph type="secondary" ellipsis={{ tooltip: f }}>{f}</Typography.Paragraph>
            {(gen.summary.layout_issues?.[f] ?? []).map(issue =>
              <Typography.Paragraph key={issue} type="danger">{issue}</Typography.Paragraph>)}
            <Space wrap><Button onClick={() => setPreview({ filename: f })}>查看文件</Button><a href={api.fileUrl(id, f)}>下载草稿</a>
              <Button disabled={!canExport} onClick={() => doExport(f)}>导出正式文件</Button></Space>
          </div>)}</div>
          <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
            排版复核请下载草稿，用 WPS 更新整个目录，再核对分页、跨页表格和签章页。
          </Typography.Paragraph>
          {!!flow?.exports.length && <Space direction="vertical" style={{ marginTop: 16 }}>{flow.exports.map(item => <Space wrap key={item.docx}><a href={api.fileUrl(id, item.docx)}>下载正式 Word：{item.docx}</a>{item.pdf && <a href={api.fileUrl(id, item.pdf)}>下载正式 PDF</a>}</Space>)}</Space>}
        </Card>
        <Card size="small" style={{ marginTop: 16 }} title="文件检查" extra={
          <Button type={canExport ? 'default' : 'primary'} onClick={doReview} disabled={!canReview}>{review ? '重新检查文件' : '检查文件'}</Button>}>
          {flow && !flowError && <Alert className="workflow-decision" showIcon type={canExport ? 'success' : flow.stale || review ? 'warning' : 'info'}
            message={flow.next_action ? ACTION_TITLE[flow.next_action] : canExport ? ACTION_TITLE.export : '请核对本版标书'}
            description={flow.blockers.length > 0 && <ul>{flow.blockers.map((reason, i) => <li key={i}>{reason}</li>)}</ul>}
            action={flow.next_action === 'confirm_trm'
              ? <Button onClick={() => nav(href('trm'))}>核对采购信息</Button>
              : !running && (flow.stale || flow.next_action === 'prepare' || flow.next_action === 'resolve')
                ? <Button onClick={goToGeneration}>返回准备资料</Button> : undefined}
          />}
          {!flowError && !flow?.stale && !!flow?.plans?.count && (flow.plans.confirmed
            ? <Alert style={{ marginTop: 12 }} type="info" showIcon message={`${flow.plans.count} 条 AI 拟实施响应已由 ${flow.plans.confirmed.actor || '未知用户'} 于 ${fmtUtc(flow.plans.confirmed.at)} 确认`} description="正式导出时去除“拟实施响应（供投标负责人确认）”前缀。草稿保持原样。" />
            : <Button style={{ marginTop: 12 }} type="primary" disabled={!canReview} onClick={confirmPlans}>
                审阅后确认 {flow.plans.count} 条拟实施响应
              </Button>)}
          {gen.generation_mode === 'incomplete_draft' && <Typography.Paragraph type="secondary">本版本为待完善草稿，补齐资料后请更新。</Typography.Paragraph>}
        </Card>
      </>}
      <Collapse style={{ marginTop: 16 }} items={[{ key: 'details', label: '详细核对、评分与提交要求', children: <>
      <Space wrap style={{ marginBottom: 16 }}><Button onClick={() => setRequirementsOpen(true)}>采购要求与证据</Button><Button onClick={doScore} disabled={!profile || running || !!flowError || (!!flow?.generation_id && !canReview)}>预估评分</Button><Button onClick={doMatrix} loading={matrixQuery.isFetching}>查看提交要求</Button></Space>
      {gen?.llm_connection && <Typography.Text type="secondary">本次使用的 AI 服务：{gen.llm_connection.name} · 模型：{gen.llm_connection.model}</Typography.Text>}
      {gen && (
        <Tabs items={[
          ...(gen.confirmations?.length ? [{ key: 'c', label: `${flow?.stale ? '历史版本核对' : '待核对事项'}（${gen.confirmations.length}）`, children: (
            <Space direction="vertical" style={{ width: '100%' }}>
              <Alert type="info" showIcon message={flow?.stale ? '历史文件问题，仅供查看历史记录；当前待办请返回“准备资料”步骤' : '请核对企业资料，系统会协助修复引用和起草问题'}
                description="系统先处理引用和起草错误；请核对团队资料。完成这些事项后，仍需检查整份投标文件。" />
              <Select allowClear placeholder="全部问题类型" style={{ minWidth: 220 }} value={issueCategory} onChange={setIssueCategory}
                options={[...new Set(gen.confirmations.map(x => x.category))].map(category => ({ value: category, label: `${category}（${gen.confirmations!.filter(x => x.category === category).length}）` }))} />
              <Table size="small" rowKey={(_, i) => String(i)} dataSource={gen.confirmations.filter(x => !issueCategory || x.category === issueCategory)} pagination={{ pageSize: 15 }}
                columns={[
                  { title: '类型', dataIndex: 'category', width: 160 },
                  { title: '章节 / 文件', dataIndex: 'location', width: 220 },
                  { title: '核对事项', dataIndex: 'message' },
                  { title: '出现次数', dataIndex: 'occurrences', width: 85, render: (v) => v ?? 1 },
                  { title: '处理方式', dataIndex: 'action' },
                ]} />
            </Space>
          ) }] : []),
          { key: 'f', label: '文件与问题位置', children: (
            <Space direction="vertical" style={{ width: '100%' }}>
              <Alert type={gen.summary.export_blocked ? 'warning' : 'success'}
                message={gen.summary.todo_count ? `文件共 ${gen.summary.todo_count} 处待补充标记，重复问题已在“待核对事项”中合并` : gen.summary.export_blocked ? '请先处理本版排版问题' : '无待补充项，请检查当前版本'} />
              {gen.summary.mode && (
                <Typography.Text type="secondary">
                  版式：{Object.values(gen.summary.mode).every((m) => m === 'master') ? '采购文件规定格式（原版式）' : Object.values(gen.summary.mode).every((m) => m === 'plain') ? '系统默认格式（未识别到采购文件规定的格式）' : `商务 ${gen.summary.mode.commercial === 'master' ? '采购规定格式' : '系统默认格式'} / 技术 ${gen.summary.mode.technical === 'master' ? '采购规定格式' : '系统默认格式'}`}
                  {(gen.summary.notes ?? []).length > 0 && <>；{gen.summary.notes!.join('；')}</>}
                </Typography.Text>
              )}
              {gen.files.map((f) => (
                <Space key={f}>
                  <a href={api.fileUrl(id, f)} target="_blank" rel="noreferrer">下载草稿：{f}</a>
                  <Button size="small" onClick={() => setPreview({ filename: f })}>预览内容</Button>
                  <Button size="small" disabled={!canExport} onClick={() => doExport(f)}>正式导出（Word / PDF）</Button>
                  <Typography.Text type="secondary">待补充 {(gen.todos[f] ?? []).length} 处</Typography.Text>
                </Space>
              ))}
              {Object.entries(gen.todos).map(([f, list]) => list.length > 0 && (
                <Card key={f} size="small" title={`${f} 待补充清单`}>
                  <ul style={{ margin: 0, paddingLeft: 20, columns: 2 }}>{[...new Set(list)].map((t, i) => <li key={i}>{t}{list.filter(x => x === t).length > 1 ? `（${list.filter(x => x === t).length}处）` : ""}</li>)}</ul>
                  {list.length > 60 && <Typography.Text type="secondary">…共 {list.length} 处</Typography.Text>}
                </Card>
              ))}
            </Space>
          ) },
          { key: 'p', label: '技术参数是否符合要求', children: (
            <Tabs items={gen.tech_params.map((tp) => ({
              key: tp.spec_id, label: `${tp.spec_id}（${tp.responses.length} 行）`,
              children: (
                <Table size="small" rowKey="row" pagination={{ pageSize: 20 }} dataSource={tp.responses}
                  columns={[
                    { title: '序号', dataIndex: 'row', width: 50 },
                    { title: '采购方要求的参数', dataIndex: 'required', render: (v: string, r) => <>{r.star && <Tag color="red">★</Tag>}{v}</> },
                    { title: '我方提供的参数', dataIndex: 'response', width: 320 },
                    { title: '判定', dataIndex: 'verdict', width: 90, render: (v: string) => <Tag color={VERDICT[v]}>{VERDICT_CN[v] ?? v}</Tag> },
                    { title: '说明', dataIndex: 'reason', width: 260 },
                  ]} />
              ),
            }))} />
          ) },
          ...(Object.keys(gen.draft_sources ?? {}).length ? [{ key: 's', label: '方案采用的资料', children: (
            <Space direction="vertical" style={{ width: '100%' }}>
            {!!gen.evidence_coverage?.length && <Collapse items={[{ key: 'coverage', label: '已识别的附件及尚未核实的内容', children: <ul>{gen.evidence_coverage.map((value, i) => <li key={i}>{value}</li>)}</ul> }]} />}
            <Table size="small" rowKey="id" pagination={{ pageSize: 10 }}
              dataSource={Object.entries(gen.draft_sources ?? {}).map(([id, text]) => ({ id, text }))}
              columns={[{ title: '引用编号', dataIndex: 'id', width: 200 }, { title: '资料 / 招标要求原文', dataIndex: 'text' }]} />
            </Space>
          ) }] : []),
          ...(gen.draft_markdown ? [{ key: 'd', label: '方案草稿（附资料来源）', children: <pre style={{ whiteSpace: 'pre-wrap', fontFamily: 'inherit' }}>{gen.draft_markdown}</pre> }] : []),
        ]} />
      )}

      {score && (
        <Card size="small" title={`预估评分：技术 ${score.tech_total ?? '?'}/${score.tech_max}　商务 ${score.biz_total ?? '?'}/${score.biz_max}　按权重折算（不含价格分）${score.weighted ?? '?'}`}>
          <Table<ItemScore> size="small" rowKey="element" pagination={false} dataSource={score.items}
            columns={[
              { title: '评分项目', dataIndex: 'element', width: 260 }, { title: '类别', dataIndex: 'kind', width: 70, render: scoreKindLabel },
              { title: '预估得分', dataIndex: 'predicted', width: 70, render: (v) => v ?? '—' },
              { title: '评分范围', width: 90, render: (_, r) => `${r.score_min}~${r.score_max}` },
              { title: '估分方式', dataIndex: 'method', width: 150, render: scoreMethodLabel }, { title: '依据', dataIndex: 'basis' },
              { title: '提高评分需补充的材料', dataIndex: 'missing', render: (m: string[]) => m.map((x, i) => <div key={i}>{x}</div>) },
            ]} />
        </Card>
      )}

      {matrix.length > 0 && (
        <Card size="small" title="本包投标文件怎么提交">
          <Table size="small" rowKey={(_, i) => String(i)} pagination={false} dataSource={matrix}
            columns={[
              { title: '文件类别', dataIndex: 'section', width: 150 }, { title: '序号', dataIndex: 'seq', width: 60 }, { title: '提交材料', dataIndex: 'item' },
              { title: '提交渠道', dataIndex: 'channels', width: 180, render: (c: string[]) => c.map((x) => <Tag key={x}>{x}</Tag>) },
              { title: '办理位置与要求', dataIndex: 'port', width: 220 },
              { title: '状态', dataIndex: 'status', width: 150, render: (s: string) => <Tag color={s.startsWith('系统') ? 'blue' : s.startsWith('工具') ? 'blue' : 'orange'}>{s}</Tag> },
            ]} />
        </Card>
      )}
      </> }]} />
      {review && review.findings.length > 0 && (
        <Card size="small" title={<Space><span>{historicalReview ? '上次文件问题（历史参考）' : '需要核对的问题'}</span>{!historicalReview && <Tag color={review.blocked ? 'red' : 'green'}>{review.blocked ? '有投标无效风险' : '未发现投标无效风险'}</Tag>}{Object.entries(review.counts).map(([k, v]) => <Tag key={k} color={LEVEL[k]}>{reviewLevelLabel(k)} {v}</Tag>)}</Space>}>
          <Table<Finding> size="small" scroll={{ x: 880 }} rowKey={(_, i) => String(i)} pagination={{ pageSize: 15 }} dataSource={review.findings}
            columns={[
              { title: '级别', dataIndex: 'level', width: 110, render: (v: string) => <Tag color={LEVEL[v]}>{reviewLevelLabel(v)}</Tag> },
              { title: '问题', dataIndex: 'title', width: 220 },
              { title: '说明', dataIndex: 'message' }, { title: '位置', dataIndex: 'location', width: 160 },
              { title: '核查', width: 100, render: (_, finding) => <Button size="small" onClick={() => setPreview({ finding, filename: gen?.files.find(file => finding.location.includes(file)) })}>对照文件</Button> },
            ]} />
        </Card>
      )}

      </div>
      {(requirementsOpen || searchParams.has('requirement')) && <div ref={requirementsAnchor}>
        <Button style={{ marginBottom: 8 }} onClick={() => { setRequirementsOpen(false); setSearchParams(current => { const next = new URLSearchParams(current); next.delete('requirement'); return next }, { replace: true }) }}>收起详细要求</Button>
        <RequirementsPanel key={`requirements:${id}:${profile}:${pkgIndex}`} />
      </div>}

      {preview && profile && gen && <OutputPreview key={`${flow?.generation_id}:${preview.filename}:${preview.finding?.rule_id}`} id={id} profile={profile} pkgIndex={pkgIndex} files={gen.files} filename={preview.filename} finding={preview.finding} onClose={() => setPreview(undefined)} />}
    </Space>
  )
}
