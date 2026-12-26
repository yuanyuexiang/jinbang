import { errorMessage, purchaseWarningLabel } from '../uiLabels'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useBeforeUnload, useBlocker, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useProjectWorkspace } from '../components/ProjectWorkspace'
import {
  Alert, Button, Checkbox, Collapse, ConfigProvider, Drawer, Descriptions, Form, Input, InputNumber, Modal, Select, Space, Spin, Table, Tabs, Tag, Typography, message,
} from 'antd'
import { api, KeyTerms, PackageTRM, TRM } from '../api'
import { ArrowRightOutlined, CheckCircleOutlined, DownOutlined, DownloadOutlined, FileSearchOutlined,
  InfoCircleOutlined, UpOutlined, WarningOutlined } from '@ant-design/icons'
import SourceDocument from '../components/DocumentReader'
import {
  distinctLabels, packageLabel, preferredSpecSource, reviewIssues, reviewTarget, scoringSummary,
  specContent, specLabels, type ReviewIssue,
} from './trmReview'
import './TrmConfirmPage.css'

const { Text } = Typography

function QuoteSpecReview({ pkg, index, onChange }: {
  pkg: PackageTRM; index: number; onChange: (pkg: PackageTRM) => void
}) {
  const source = pkg.quote_spec
  if (!source) return null
  const file = (path: string) => path.split(/[\\/]/).pop()
  return <Alert className="trm-quote" showIcon type={pkg.use_quote_spec ? 'info' : 'warning'}
    message="已识别技术规范附件，正文指向采购文件"
    description={<Space direction="vertical" style={{ width: '100%' }}>
      <div>{file(source.reference)} 写明“{source.reference_text}”
        {!!source.other_projects.length && <Text strong> 附件标注的项目“{source.other_projects.join('、')}”与本包不同，请核对。</Text>}
      </div>
      <Collapse size="small" items={[{
        key: 'materials', label: `核对本包 ${pkg.quote_rows} 行物资 · ${file(source.source)} / ${source.sheet}`,
        children: <Table size="small" scroll={{ x: 530 }} rowKey="seq" pagination={{ pageSize: 8, showSizeChanger: false }}
          dataSource={pkg.materials.map((m, i) => ({ ...m, seq: i + 1, line: source.rows[i] }))}
          columns={[
            { title: '序号', dataIndex: 'seq', width: 65 }, { title: '原表行号', dataIndex: 'line', width: 85 },
            { title: '物资名称及规格要求（原文）', dataIndex: 'desc' },
            { title: '数量', dataIndex: 'qty', width: 70 }, { title: '单位', dataIndex: 'unit', width: 60 },
          ]} />,
      }]} />
      <Checkbox className="trm-quote-check" id={`purchase-${index}-use_quote_spec`} checked={pkg.use_quote_spec}
        onChange={e => onChange({ ...pkg, use_quote_spec: e.target.checked })}>
        按本包报价明细整理技术响应草稿
      </Checkbox>
      <Text type="secondary">在下一步“本包声明与证明”中核实依据并逐项填写我方响应。若另有单独成册的规范，请补齐后上传完整包。</Text>
    </Space>} />
}

/** 未识别（None）的字段高亮，提醒人工补录；LLM 填充的字段打标。 */
function Missing({ v }: { v: unknown }) {
  return v === null || v === undefined || v === '' ? <Tag color="orange">未识别，请核对</Tag> : <>{String(v)}</>
}

function KeyTermsForm({ kt, onChange }: { kt: KeyTerms; onChange: (k: KeyTerms) => void }) {
  const set = <K extends keyof KeyTerms>(k: K, v: KeyTerms[K]) => onChange({ ...kt, [k]: v })
  const llm = (k: string) => kt.llm_filled.includes(k) ? <Tag color="purple">AI 提取，请核对</Tag> : null
  const clause = (code: string) => code && <Text type="secondary">（条款 {code}）</Text>
  return (
    <Form layout="vertical" component="div" className="key-terms-form">
      {(kt.response_deadline || kt.registration_deadline || kt.bid_deadline) && <Space wrap className="trm-deadlines">
        {kt.response_deadline && <Tag color="orange">平台确认响应 · {kt.response_deadline} 前</Tag>}
        {kt.registration_deadline && <Tag color="orange">邮件登记 · {kt.registration_deadline} 前（倒推）</Tag>}
        {kt.bid_deadline && <Tag color="blue">截止 · {kt.bid_deadline}</Tag>}
      </Space>}
      {kt.sign_note && <Alert message={kt.sign_note} type="info" showIcon />}
      {kt.submission_notes?.map(note => <Alert key={note} message={note} type="warning" showIcon />)}
      <Form.Item label={<>投标有效期（日）{llm('validity_days')}{clause(kt.validity_clause)}</>}>
        <InputNumber value={kt.validity_days ?? undefined} onChange={(v) => set('validity_days', v ?? null)} min={1} />
        {kt.validity_days === null && <Tag color="orange" style={{ marginLeft: 8 }}>未识别</Tag>}
      </Form.Item>
      <Form.Item label={<>保证金要求 {llm('deposit_mode')}{clause(kt.deposit_clause)}</>}>
        <Select value={kt.deposit_mode ?? undefined} onChange={(v) => set('deposit_mode', v ?? null)} placeholder="未识别，请核对" allowClear style={{ width: 240 }}
          options={['none', '诚信担保', '年度保证金', '按包保证金'].map((v) => ({ value: v, label: v === 'none' ? '不要求保证金' : v }))} />
      </Form.Item>
      <Space size="large" wrap className="key-terms-switches">
        {([['sign_whole_doc', '整份文件统一电子签章'], ['paperless', '仅提交电子文件（不接收纸质文件）'], ['electronic', '通过电子平台投标']] as const).map(([key, label]) =>
          <Form.Item key={key} label={label}><Select style={{ width: 170 }} value={kt[key] === null ? 'unknown' : String(kt[key])}
            onChange={value => set(key, value === 'unknown' ? null : value === 'true')}
            options={[{ value: 'unknown', label: '未识别，请核对' }, { value: 'true', label: '是' }, { value: 'false', label: '否' }]} /></Form.Item>)}
      </Space>
      <Form.Item label="采购问题澄清截止时间"><Input value={kt.clarify_deadline ?? ''} onChange={(e) => set('clarify_deadline', e.target.value || null)} /></Form.Item>
      <Form.Item label={<>最高限价说明{clause(kt.max_price_clause)}</>}><Input.TextArea value={kt.max_price_note} onChange={(e) => set('max_price_note', e.target.value)} autoSize /></Form.Item>
      <Form.Item label="增值税要求"><Input.TextArea value={kt.vat_note} onChange={(e) => set('vat_note', e.target.value)} autoSize /></Form.Item>
    </Form>
  )
}

function SpecSummary({ doc }: { doc: PackageTRM['spec_docs'][number] }) {
  switch (specContent(doc)) {
    case 'reference': return <Tag color="orange">转引采购文件</Tag>
    case 'unreadable': return <Tag color="orange">未识别有效正文，请核对原文</Tag>
    case 'body': return <Tag>按附件逐项响应</Tag>
    case 'parameters': return <>
      （参数 {doc.param_rows.length} 行，重点要求 {doc.param_rows.filter(row => row.star).length} 项）
      {!doc.structured && <Tag>按附件逐项响应</Tag>}
    </>
  }
}

function PackagePanel({ pkg, index, onChange, onSource }: {
  pkg: PackageTRM; index: number; onChange: (p: PackageTRM) => void; onSource: (file: string) => void
}) {
  const paths = Object.values(pkg.sources ?? {}).flat()
  const docLabels = specLabels(pkg.spec_docs)
  return (
    <Space className="workspace-page" direction="vertical" style={{ width: '100%' }} size="middle">
      {pkg.quote_spec && <QuoteSpecReview pkg={pkg} index={index} onChange={onChange} />}
      <Form layout="vertical" component="div" className="trm-fields">
        {([['sub_no','分标编号'],['sub_name','分标名称'],['pkg_no','包号'],['pkg_name','包名称'],['project_name','项目名称'],['project_unit','项目单位'],['max_price','最高限价及单位'],['price_mode','报价方式']] as const).map(([key,label]) =>
          <ReviewField key={key} label={label} id={`purchase-${index}-${key}`} value={pkg[key]}
            required={key === 'pkg_no' || key === 'sub_name'} onChange={v => onChange({ ...pkg, [key]: v })} />)}
        <Form.Item label="预算（元）"><InputNumber style={{width:'100%'}} min={0} value={pkg.budget_yuan} placeholder="未知留空" onChange={v=>onChange({...pkg,budget_yuan:v})}/></Form.Item>
        <Form.Item label="工期（日）" extra={pkg.duration_text && '原文 · '+pkg.duration_text}><InputNumber style={{width:'100%'}} min={0} precision={0} value={pkg.duration_days} placeholder="未知留空" onChange={v=>onChange({...pkg,duration_days:v})}/></Form.Item>
        <Form.Item label="接受联合体"><Select value={pkg.allow_consortium === null ? 'unknown' : String(pkg.allow_consortium)} options={[{value:'unknown',label:'未识别'},{value:'true',label:'允许'},{value:'false',label:'不允许'}]} onChange={v=>onChange({...pkg,allow_consortium:v==='unknown'?null:v==='true'})}/></Form.Item>
      </Form>
      {pkg.identity_source && <Text type="secondary">识别依据 · {pkg.identity_source}</Text>}
      {!!paths.length && <Collapse size="small" items={[{key:'paths',label:'原件路径与副本',children:paths.map(path=><div key={path}>{path}</div>)}]} />}
      <Descriptions size="small" bordered column={{ xs: 1, sm: 3 }}>
        {pkg.deposit_yuan != null && <Descriptions.Item label="本包保证金">{pkg.deposit_yuan} 元（形式以条款为准）</Descriptions.Item>}
        {!!pkg.quote_rows && <Descriptions.Item label="报价明细">{pkg.quote_rows} 行 · 请逐项核对</Descriptions.Item>}
        <Descriptions.Item label="评审办法" span="filled">{scoringSummary(pkg.scoring_ref)}</Descriptions.Item>
      </Descriptions>
      <Collapse items={[
        { key: 'q', label: `资格要求（${pkg.qualification.length}）`, children: (
          <Table size="small" scroll={{ x: 760 }} rowKey={(_, i) => String(i)} pagination={false} dataSource={pkg.qualification}
            columns={[
              { title: '业绩要求', dataIndex: 'performance_req', render: (v, r) => <>{v || <Missing v="" />}{r.llm_extracted && <Tag color="purple" style={{ marginLeft: 6 }}>AI 提取</Tag>}</> },
              { title: '年限', dataIndex: 'perf_years', width: 70, render: (v) => <Missing v={v} /> },
              { title: '范围', dataIndex: 'perf_scope' },
              { title: '试验报告要求', dataIndex: 'test_report_req' },
              { title: '其他', dataIndex: 'other_reqs', render: (o: Record<string, string>) => Object.entries(o).map(([k, v]) => <div key={k}><Text type="secondary">{k}：</Text>{v}</div>) },
            ]} />
        ) },
        { key: 'm', label: `货物清单（${pkg.materials.length} 行）`, children: (
          <Table size="small" scroll={{ x: 780 }} rowKey={(_, i) => String(i)} pagination={{ pageSize: 10 }} dataSource={pkg.materials}
            columns={[
              { title: '项目', dataIndex: 'project' }, { title: '物资描述', dataIndex: 'desc' },
              { title: '数量', dataIndex: 'qty', width: 70 }, { title: '单位', dataIndex: 'unit', width: 60 },
              { title: '交货', dataIndex: 'deliver_date', width: 110 }, { title: '规范书编号', dataIndex: 'spec_id', width: 190 },
            ]} />
        ) },
        ...pkg.spec_docs.map((sd, si) => ({
          key: `s${si}`,
          extra: <Button size="small" type="link" onClick={e => {
            e.stopPropagation()
            onSource('spec:' + si)
          }}>查看规范原文</Button>,
          label: <>技术规范书 {docLabels[si]} <SpecSummary doc={sd} /></>,
          children: specContent(sd) !== 'parameters' ? (
            <Text style={{ overflowWrap: 'anywhere' }}>{sd.reference_only && pkg.quote_spec?.reference_text} {sd.source}</Text>
          ) : (
            <Table size="small" scroll={{ x: 660 }} rowKey="row" pagination={{ pageSize: 20 }} dataSource={sd.param_rows}
              columns={[
                { title: '序号', dataIndex: 'row', width: 50 },
                { title: '参数名称', dataIndex: 'name', width: 140 },
                { title: '采购方要求的参数', dataIndex: 'required', render: (v: string, r) => <>{r.star && <Tag color="red">★</Tag>}{v}</> },
                { title: '我方提供的参数（生成标书时填写）', dataIndex: 'response', width: 200, render: (v: string | null, r) => (
                  <Input size="small" value={v ?? ''} placeholder="待填" onChange={(e) => {
                    const rows = sd.param_rows.map((x) => x.row === r.row ? { ...x, response: e.target.value || null } : x)
                    const docs = pkg.spec_docs.map((d, i) => i === si ? { ...d, param_rows: rows } : d)
                    onChange({ ...pkg, spec_docs: docs })
                  }} />
                ) },
              ]} />
          ),
        })),
      ]} />
    </Space>
  )
}

function ReviewField({ id, label, required, value, onChange }: {
  id: string; label: string; required: boolean; value?: string; onChange: (value: string) => void
}) {
  const missing = required && !value?.trim()
  return <Form.Item label={label} htmlFor={id} required={required}>
    <Input id={id} aria-label={label} aria-required={required} aria-invalid={missing}
      value={value ?? ''} status={missing ? 'warning' : undefined}
      placeholder={missing ? '请对照原件补录' : '未知留空'} onChange={e => onChange(e.target.value)} />
  </Form.Item>
}

function ReviewSummary({ trm, index, current, packages, locate, readSource }: {
  trm: TRM; index: number; current: ReviewIssue[]; packages: ReviewIssue[][]
  locate: (issue: ReviewIssue, pkgIndex: number) => void; readSource: (source: string) => void
}) {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const [expanded, setExpanded] = useState<'packages' | 'warnings'>()
  const other = packages.map((issues, i) => ({ issues, i })).filter(row => row.i !== index && row.issues.length)
  const sources = current.filter(i => i.kind === 'source')
  const specSource = preferredSpecSource(trm.packages[index]?.spec_docs)
  const specButton = specSource && <Button size={sources.length ? 'small' : 'middle'}
    onClick={() => readSource(specSource)}>查看规范附件</Button>
  const toggle = (name: 'packages' | 'warnings') => setExpanded(expanded === name ? undefined : name)
  const jump = (issue: ReviewIssue, i: number) => {
    setExpanded(undefined)
    locate(issue, i)
  }
  return <div className="trm-summary">
    <div className="trm-toolbar">
      <div className="trm-issues">
        <strong className={current.length ? 'has-issues' : ''} role="status">
          {current.length ? <><WarningOutlined /> 本包待处理 {current.length} 项</> : <><CheckCircleOutlined /> 本包可确认</>}
        </strong>
        {current.map(issue => issue.kind !== 'source' && (
          <Button key={issue.field} size="small" onClick={() => jump(issue, index)} title={`定位${issue.label}`}>
            {issue.kind === 'field' ? '补录' : ''}{issue.label}<ArrowRightOutlined />
          </Button>
        ))}
        {!!other.length && <Button type="link" size="small" aria-expanded={expanded === 'packages'} onClick={() => toggle('packages')}>
          其他 {other.length} 个包待处理 {expanded === 'packages' ? <UpOutlined /> : <DownOutlined />}
        </Button>}
        {!!trm.warnings.length && <Button type="text" size="small" aria-expanded={expanded === 'warnings'} onClick={() => toggle('warnings')}>
          提取提醒 {trm.warnings.length} {expanded === 'warnings' ? <UpOutlined /> : <DownOutlined />}
        </Button>}
      </div>
      <div className="trm-source-actions">
        <Button icon={<FileSearchOutlined />} onClick={() => readSource('main')}>查看采购原文</Button>
        {!sources.length && specButton}
        <Button icon={<DownloadOutlined />} href={api.sourceArchiveUrl(id)}>下载原包核对附件</Button>
      </div>
    </div>
    {expanded === 'packages' && !!other.length && <div className="trm-package-issues">
      {other.map(({ issues, i }) => <div key={i}>
        <strong>第 {i + 1} 个采购包 · {packageLabel(trm.packages[i], i)}</strong>
        {issues.map((issue, j) => <Button key={j} type="link" size="small" onClick={() => jump(issue, i)}>
          {issue.kind === 'field' ? '补录' : ''}{issue.label} <ArrowRightOutlined />
        </Button>)}
      </div>)}
    </div>}
    {expanded === 'warnings' && <ul className="trm-warnings">
      {trm.warnings.map((warning, i) => <li key={i}>{purchaseWarningLabel(warning)}</li>)}
    </ul>}
    {!!sources.length && <div className="trm-source-issues" id="purchase-source-issues" tabIndex={-1}>
      <InfoCircleOutlined />
      <div>
        {sources.map((item, i) => <div key={i}>
          <strong>{item.label}</strong>
          <span>{item.action.replace(/。?$/, '。')}{i === sources.length - 1 && '上传将新建项目，保留原记录。'}</span>
        </div>)}
      </div>
      <div className="trm-source-actions">
        {specButton}
        <Button size="small" onClick={() => nav('/projects?new=1')}>补交完整包</Button>
      </div>
    </div>}
  </div>
}

/** 采购信息核对页：整批保存，按所选采购包核对生成条件。 */
export default function TrmConfirmPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const { project, href, pkgIndex, setPkgIndex, setSelectionLocked } = useProjectWorkspace()
  const [source, setSource] = useState<string>()
  const [tab, setTab] = useState<string>()
  const [target, setTarget] = useState<{ id: string; tab: string; index: number }>()
  const previousIndex = useRef(pkgIndex)
  const revision = useRef('')
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['trm', id], queryFn: () => api.purchaseReview(id), refetchOnWindowFocus: false })
  const [trm, setTrm] = useState<TRM | null>(null)
  const [saving, setSaving] = useState<'draft' | 'confirm'>()
  const [saveError, setSaveError] = useState('')
  const saveInFlight = useRef(false)
  const saved = useRef('')
  const serialized = useMemo(() => trm ? JSON.stringify(trm) : '', [trm])
  const dirty = serialized !== saved.current
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    currentLocation.pathname !== nextLocation.pathname &&
      (saveInFlight.current || serialized !== saved.current))
  useBeforeUnload(useCallback((event: BeforeUnloadEvent) => {
    if (dirty || saving) { event.preventDefault(); event.returnValue = '' }
  }, [dirty, saving]))
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    if (saving) { blocker.reset(); message.info('正在保存采购信息，请稍候'); return }
    const dialog = Modal.confirm({ title: '采购信息尚未保存', content: '离开后将丢弃本次修改。请先保存，或确认放弃修改。',
      okText: '放弃修改并离开', cancelText: '继续核对', onOk: () => blocker.proceed(), onCancel: () => blocker.reset() })
    return () => dialog.destroy()
  }, [blocker, saving])
  useEffect(() => {
    if (!saving) return
    setSelectionLocked(true)
    return () => setSelectionLocked(false)
  }, [saving, setSelectionLocked])
  useEffect(() => {
    if (data && !dirty && !saving) {
      saved.current = JSON.stringify(data.value)
      revision.current = data.revision
      setTrm(data.value)
    }
  }, [data, dirty, saving])
  // 只在首次加载时选中待补录的页签，避免补齐最后一项时编辑框失焦。
  useEffect(() => {
    if (data && !tab) {
      const { batch, packages } = reviewIssues(data.value, data.issues)
      setTab(!batch.length && packages[pkgIndex]?.length ? 'pk' : 'kt')
    }
  }, [data, pkgIndex, tab])
  useEffect(() => {
    if (previousIndex.current !== pkgIndex) {
      previousIndex.current = pkgIndex
      setTab('pk')
      setSource(undefined)
    }
  }, [pkgIndex])
  useEffect(() => {
    if (!target || pkgIndex !== target.index || tab !== target.tab) return
    const frame = requestAnimationFrame(() => {
      const el = document.getElementById(target.id)
      el?.focus({ preventScroll: true })
      el?.scrollIntoView({ block: 'nearest' })
      setTarget(undefined)
    })
    return () => cancelAnimationFrame(frame)
  }, [target, tab, pkgIndex])

  if (!data && error) return <Alert type="error" message={errorMessage(error)} action={<Button onClick={() => void refetch()}>重试</Button>} />
  if (isLoading || !trm || !data) return <Spin />

  const pkg = trm.packages[pkgIndex]
  const labels = distinctLabels(trm.packages.map(packageLabel))
  const { batch, packages } = reviewIssues(trm, data.issues)
  const current = [...batch, ...(packages[pkgIndex] ?? [])]
  if (!pkg) current.push({ kind: 'source', label: '未识别到当前采购包', action: '请核对采购文件是否完整。' })
  const locate = (issue: ReviewIssue, index: number) => {
    const next = reviewTarget(issue, index)
    if (index !== pkgIndex) setPkgIndex(index)
    setTab(next.tab)
    setTarget({ ...next, index })
  }
  const save = async (confirm = false) => {
    if (saveInFlight.current || (confirm && current.length)) return
    saveInFlight.current = true
    const messageKey = 'trm-save-' + id
    message.destroy(messageKey)
    setSaveError('')
    setSaving(confirm ? 'confirm' : 'draft')
    try {
      const result = await api.confirmTrm(id, trm, revision.current, !confirm)
      revision.current = result.revision
      saved.current = serialized
      qc.setQueryData(['trm', id], { ...data, value: trm, revision: result.revision, draft: !confirm })
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['trm', id] }),
        qc.invalidateQueries({ queryKey: ['project-detail', id] }),
        qc.invalidateQueries({ queryKey: ['projects'] }),
        qc.invalidateQueries({ queryKey: ['qualification', id] }),
        qc.invalidateQueries({ queryKey: ['workflow', id] }),
        qc.invalidateQueries({ queryKey: ['preparation', id] }),
        qc.invalidateQueries({ queryKey: ['requirements', id] }),
      ])
      message.success({ key: messageKey, content: confirm ? '采购信息已确认，进入本包投标准备' : '草稿已暂存，尚未确认' })
    } catch (e) {
      setSaveError(errorMessage(e))
      return
    } finally {
      saveInFlight.current = false
      setSaving(undefined)
    }
    if (confirm) nav(href('workbench', pkgIndex, 'prepare'))
  }
  const setPkg = (i: number, p: PackageTRM) => setTrm({ ...trm, packages: trm.packages.map((x, k) => k === i ? p : x) })
  const packagePanel = (p: PackageTRM, i: number) => <PackagePanel index={i} pkg={p}
    onSource={setSource} onChange={next => setPkg(i, next)} />
  const stateLabel = saving ? '正在保存…' : dirty ? '有未保存的修改' : data.draft ? '草稿已暂存' : project.confirmed ? '采购信息已确认' : '待确认'
  const draftHint = project.confirmed ? '生成仍使用已确认版' : '确认后才能生成标书'

  return (
    <div className="trm-review" aria-busy={!!saving}>
      {error && <Alert type="warning" message={errorMessage(error)} action={<Button onClick={() => void refetch()}>重试</Button>} />}
      <ConfigProvider componentDisabled={!!saving}>
      <ReviewSummary trm={trm} index={pkgIndex} current={current} packages={packages} locate={locate} readSource={setSource} />
      <div className="trm-hint">对照原件核对，未知留空，原件写明无限价时填“无”。更改采购编号、分标编号、分标名称或包号后，需重新选择材料。</div>
      <Tabs className="trm-tabs" activeKey={tab} onChange={setTab} items={[
        { key: 'kt', label: '关键投标要求', children: <>
          <Form layout="vertical" className="trm-fields" component="div">
            {([['batch_name','批次名称'],['batch_no','采购编号'],['purchaser','采购人']] as const).map(([key,label]) =>
              <ReviewField key={key} label={label} id={'purchase-' + key} required={key !== 'purchaser'}
                value={trm[key]} onChange={v => setTrm({ ...trm, [key]: v })} />)}
          </Form>
          <KeyTermsForm kt={trm.key_terms} onChange={k => setTrm({ ...trm, key_terms: k })} />
        </> },
        { key: 'pk', label: `采购包（${trm.packages.length}）`, children: trm.packages.length > 1 ? (
          <Tabs className="package-tabs" tabPosition="top" activeKey={String(pkgIndex)} onChange={key => setPkgIndex(Number(key))} items={trm.packages.map((p, i) => ({
            key: String(i), disabled: !!saving, label: <>{labels[i]} {!!packages[i].length && <span className="trm-count">{packages[i].length} 项</span>}</>,
            children: packagePanel(p, i),
          }))} />
        ) : pkg ? packagePanel(pkg, pkgIndex) : null },
        { key: 'rj', label: `可能导致投标无效的情形（${trm.rejection_rules.length}）`, children: (
          <Table size="small" rowKey={(_, i) => String(i)} scroll={{ x: 540 }} pagination={{ pageSize: 15 }} dataSource={trm.rejection_rules}
            columns={[{ title: '类别', dataIndex: 'category', width: 110 }, { title: '方面', dataIndex: 'aspect', width: 110 }, { title: '具体情形', dataIndex: 'text' }]} />
        ) },
        { key: 'sb', label: `投标文件怎么提交（${trm.submission_table.length}）`, children: (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Text type="secondary">查看需要提交哪些材料、通过什么渠道提交，以及在投标工具中的上传位置。</Text>
            <Table size="small" rowKey={(_, i) => String(i)} scroll={{ x: 920 }} pagination={{ pageSize: 15 }} dataSource={trm.submission_table}
              locale={{ emptyText: '未识别到文件提交要求，请对照采购文件核对。' }}
            columns={[
              { title: '文件类别', dataIndex: 'section', width: 160 }, { title: '序号', dataIndex: 'seq', width: 70 },
              { title: '提交材料', dataIndex: 'item' },
              { title: '提交渠道', dataIndex: 'channels', width: 200, render: (c: string[]) => c.map((x) => <Tag key={x}>{x}</Tag>) },
              { title: '投标工具上传位置', dataIndex: 'port', width: 240 },
            ]} />
          </Space>
        ) },
        { key: 'pn', label: `采购重要事项（${trm.prenotice.length}）`, children: (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Text type="secondary">汇总采购文件中的重要事项，可按条款编号对照原文。</Text>
            <Table size="small" rowKey={(_, i) => String(i)} scroll={{ x: 600 }} pagination={{ pageSize: 20 }} dataSource={trm.prenotice}
              columns={[{ title: '条款编号', dataIndex: 'clause_no', width: 100 }, { title: '事项', dataIndex: 'name', width: 200 }, { title: '具体要求', dataIndex: 'content' }]} />
          </Space>
        ) },
      ]} />
      <Drawer title={`采购原文 · ${labels[pkgIndex] || '采购主文件'}`}
        width="min(900px, 96vw)" open={!!source} onClose={() => setSource(undefined)}>
        <Select aria-label="选择采购原件" style={{ width: '100%', marginBottom: 16 }} value={source} onChange={setSource}
          options={[{ value: 'main', label: '采购主文件' }, ...specLabels(pkg?.spec_docs ?? [], 'preview')
            .map((label, index) => ({ value: `spec:${index}`, label }))]} />
        {source && <SourceDocument key={source} id={id} pkgIndex={pkgIndex} source={source} />}
      </Drawer>
      </ConfigProvider>
      <footer className="trm-save">
        {saveError && <Alert type="error" showIcon closable onClose={() => setSaveError('')}
          message={<>上次保存失败，已保留本次输入。{saveError}</>} />}
        <div className="trm-save-info">
          <strong role="status">{stateLabel}</strong>
          <span>{trm.packages.length > 1 && '整批保存，'}{data.draft || dirty ? draftHint : '确认后准备本包文件'}</span>
        </div>
        <Input aria-label="修正依据" placeholder="修正依据（原件、页码或澄清记录）" disabled={!!saving}
          value={trm.review_basis ?? ''} onChange={e => setTrm({ ...trm, review_basis: e.target.value })} />
        <div className="trm-save-actions">
          {!!current.length && <Button type="link" disabled={!!saving} onClick={() => locate(current[0], pkgIndex)}>
            处理剩余 {current.length} 项
          </Button>}
          <Button disabled={!!saving} loading={saving === 'draft'} onClick={() => save()}>暂存草稿</Button>
          <Button type="primary" disabled={!!current.length || !!saving} loading={saving === 'confirm'} onClick={() => save(true)}>
            确认并准备投标文件
          </Button>
        </div>
      </footer>
    </div>
  )
}
