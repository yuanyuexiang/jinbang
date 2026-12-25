import { errorMessage, purchaseWarningLabel } from '../uiLabels'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useBeforeUnload, useBlocker, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useProjectWorkspace } from '../components/ProjectWorkspace'
import {
  Alert, Button, Card, Checkbox, Collapse, Drawer, Descriptions, Form, Input, InputNumber, Modal, Select, Space, Spin, Table, Tabs, Tag, Typography, message,
} from 'antd'
import { api, KeyTerms, PackageTRM, TRM } from '../api'
import SourceDocument from '../components/DocumentReader'

const { Text } = Typography

function QuoteSpecReview({ pkg, index, onChange }: {
  pkg: PackageTRM; index: number; onChange: (pkg: PackageTRM) => void
}) {
  const source = pkg.quote_spec
  if (!source) return null
  const file = (path: string) => path.split(/[\\/]/).pop()
  return <Alert showIcon type={pkg.use_quote_spec ? 'info' : 'warning'}
    message="已识别技术规范附件，正文指向采购文件"
    description={<Space direction="vertical" style={{ width: '100%' }}>
      <div>{file(source.reference)} 写明“{source.reference_text}”
        {!!source.other_projects.length && <Text strong> 附件标注的项目“{source.other_projects.join('、')}”与本包不同，请核对。</Text>}
      </div>
      <Collapse size="small" items={[{
        key: 'materials', label: `核对本包 ${pkg.quote_rows} 行物资 · ${file(source.source)} / ${source.sheet}`,
        children: <Table size="small" rowKey="seq" pagination={{ pageSize: 8, showSizeChanger: false }}
          dataSource={pkg.materials.map((m, i) => ({ ...m, seq: i + 1, line: source.rows[i] }))}
          columns={[
            { title: '序号', dataIndex: 'seq', width: 65 }, { title: '原表行号', dataIndex: 'line', width: 85 },
            { title: '物资名称及规格要求（原文）', dataIndex: 'desc' },
            { title: '数量', dataIndex: 'qty', width: 70 }, { title: '单位', dataIndex: 'unit', width: 60 },
          ]} />,
      }]} />
      <Checkbox id={`purchase-${index}-use_quote_spec`} checked={pkg.use_quote_spec}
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
  return (
    <Form layout="vertical" className="key-terms-form">
      <Space wrap>
        {kt.response_deadline && <Tag color="orange">平台确认响应 · {kt.response_deadline} 前</Tag>}
        {kt.registration_deadline && <Tag color="orange">邮件登记 · {kt.registration_deadline} 前（倒推）</Tag>}
        {kt.bid_deadline && <Tag color="blue">截止 · {kt.bid_deadline}</Tag>}
      </Space>
      {kt.sign_note && <Alert message={kt.sign_note} type="info" showIcon />}
      {kt.submission_notes?.map(note => <Alert key={note} message={note} type="warning" showIcon />)}
      <Form.Item label={<>投标有效期（日）{llm('validity_days')}<Text type="secondary"> 条款 {kt.validity_clause}</Text></>}>
        <InputNumber value={kt.validity_days ?? undefined} onChange={(v) => set('validity_days', v ?? null)} min={1} />
        {kt.validity_days === null && <Tag color="orange" style={{ marginLeft: 8 }}>未识别</Tag>}
      </Form.Item>
      <Form.Item label={<>保证金要求 {llm('deposit_mode')}<Text type="secondary"> 条款 {kt.deposit_clause}</Text></>}>
        <Select value={kt.deposit_mode ?? undefined} onChange={(v) => set('deposit_mode', v)} allowClear style={{ width: 240 }}
          options={['none', '诚信担保', '年度保证金', '按包保证金'].map((v) => ({ value: v, label: v === 'none' ? '不要求保证金' : v }))} />
      </Form.Item>
      <Space size="large" wrap className="key-terms-switches">
        {([['sign_whole_doc', '整份文件统一电子签章'], ['paperless', '仅提交电子文件（不接收纸质文件）'], ['electronic', '通过电子平台投标']] as const).map(([key, label]) =>
          <Form.Item key={key} label={label}><Select style={{ width: 170 }} value={kt[key] === null ? 'unknown' : String(kt[key])}
            onChange={value => set(key, value === 'unknown' ? null : value === 'true')}
            options={[{ value: 'unknown', label: '未识别，请核对' }, { value: 'true', label: '是' }, { value: 'false', label: '否' }]} /></Form.Item>)}
      </Space>
      <Form.Item label="采购问题澄清截止时间"><Input value={kt.clarify_deadline ?? ''} onChange={(e) => set('clarify_deadline', e.target.value || null)} /></Form.Item>
      <Form.Item label={`最高限价说明（条款 ${kt.max_price_clause || '-'}）`}><Input.TextArea value={kt.max_price_note} onChange={(e) => set('max_price_note', e.target.value)} autoSize /></Form.Item>
      <Form.Item label="增值税要求"><Input.TextArea value={kt.vat_note} onChange={(e) => set('vat_note', e.target.value)} autoSize /></Form.Item>
    </Form>
  )
}

function PackagePanel({ pkg, index, onChange }: { pkg: PackageTRM; index: number; onChange: (p: PackageTRM) => void }) {
  const sr = pkg.scoring_ref
  return (
    <Space className="workspace-page" direction="vertical" style={{ width: '100%' }} size="middle">
      <Form layout="vertical" component="div" style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(min(100%,230px),1fr))',gap:'0 16px'}}>
        {([['sub_no','分标编号'],['sub_name','分标名称'],['pkg_no','包号'],['pkg_name','包名称'],['project_name','项目名称'],['project_unit','项目单位'],['max_price','最高限价及单位'],['price_mode','报价方式']] as const).map(([key,label]) =>
          <Form.Item key={key} label={label} required={key === 'pkg_no' || key === 'sub_name'}>
            <Input id={'purchase-'+index+'-'+key} aria-label={label} value={pkg[key] ?? ''} placeholder="未识别，可对照原件补录" onChange={e => onChange({...pkg,[key]:e.target.value})} />
          </Form.Item>)}
        <Form.Item label="预算（元）"><InputNumber style={{width:'100%'}} min={0} value={pkg.budget_yuan} placeholder="未知留空" onChange={v=>onChange({...pkg,budget_yuan:v})}/></Form.Item>
        <Form.Item label="工期（日）" extra={pkg.duration_text && '原文 · '+pkg.duration_text}><InputNumber style={{width:'100%'}} min={0} precision={0} value={pkg.duration_days} placeholder="未知留空" onChange={v=>onChange({...pkg,duration_days:v})}/></Form.Item>
        <Form.Item label="接受联合体"><Select value={pkg.allow_consortium === null ? 'unknown' : String(pkg.allow_consortium)} options={[{value:'unknown',label:'未识别'},{value:'true',label:'允许'},{value:'false',label:'不允许'}]} onChange={v=>onChange({...pkg,allow_consortium:v==='unknown'?null:v==='true'})}/></Form.Item>
      </Form>
      {pkg.identity_source && <Text type="secondary">识别依据 · {pkg.identity_source}</Text>}
      {!!pkg.sources && <Collapse size="small" items={[{key:'paths',label:'原件路径与副本',children:Object.values(pkg.sources).flat().map(path=><div key={path}>{path}</div>)}]} />}
      <Descriptions size="small" bordered column={3}>
        {pkg.deposit_yuan != null && <Descriptions.Item label="本包保证金">{pkg.deposit_yuan} 元（形式以条款为准）</Descriptions.Item>}
        {!!pkg.quote_rows && <Descriptions.Item label="报价明细">{pkg.quote_rows} 行 · 请逐项核对</Descriptions.Item>}
        <Descriptions.Item label="评审办法" span={3}>
          {sr.price_method || '-'}{sr.weight_price === 100 ? ' · 价格 100%' : <>（价格计算系数：{sr.benchmark_c ?? '未识别'}）｜商务 {sr.biz_template || '-'} {sr.weight_biz ?? '?'}%｜技术 {sr.tech_template || '-'} {sr.weight_tech ?? '?'}%｜价格 {sr.weight_price ?? '?'}%</>}
        </Descriptions.Item>
      </Descriptions>
      <Collapse items={[
        { key: 'q', label: `资格要求（${pkg.qualification.length}）`, children: (
          <Table size="small" rowKey={(_, i) => String(i)} pagination={false} dataSource={pkg.qualification}
            columns={[
              { title: '业绩要求', dataIndex: 'performance_req', render: (v, r) => <>{v || <Missing v="" />}{r.llm_extracted && <Tag color="purple" style={{ marginLeft: 6 }}>AI 提取</Tag>}</> },
              { title: '年限', dataIndex: 'perf_years', width: 70, render: (v) => <Missing v={v} /> },
              { title: '范围', dataIndex: 'perf_scope' },
              { title: '试验报告要求', dataIndex: 'test_report_req' },
              { title: '其他', dataIndex: 'other_reqs', render: (o: Record<string, string>) => Object.entries(o).map(([k, v]) => <div key={k}><Text type="secondary">{k}：</Text>{v}</div>) },
            ]} />
        ) },
        { key: 'm', label: `货物清单（${pkg.materials.length} 行）`, children: (
          <Table size="small" rowKey={(_, i) => String(i)} pagination={{ pageSize: 10 }} dataSource={pkg.materials}
            columns={[
              { title: '项目', dataIndex: 'project' }, { title: '物资描述', dataIndex: 'desc' },
              { title: '数量', dataIndex: 'qty', width: 70 }, { title: '单位', dataIndex: 'unit', width: 60 },
              { title: '交货', dataIndex: 'deliver_date', width: 110 }, { title: '规范书编号', dataIndex: 'spec_id', width: 190 },
            ]} />
        ) },
        ...pkg.spec_docs.map((sd, si) => ({
          key: `s${si}`,
          label: <>技术规范书 {sd.spec_id || sd.title} {sd.reference_only ? <Tag color="orange">转引采购文件</Tag> : <>（参数 {sd.param_rows.length} 行，重点要求 {sd.param_rows.filter((r) => r.star).length} 项）{!sd.structured && <Tag style={{ marginLeft: 8 }}>按附件逐项响应</Tag>}</>}</>,
          children: sd.reference_only ? <Text style={{ overflowWrap: 'anywhere' }}>{pkg.quote_spec?.reference_text} {sd.source}</Text> : (
            <Table size="small" rowKey="row" pagination={{ pageSize: 20 }} dataSource={sd.param_rows}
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

/** 采购信息核对页：逐项核对解析结果，保存后用于后续投标准备。 */
export default function TrmConfirmPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const { href, pkgIndex, setPkgIndex } = useProjectWorkspace()
  const [sourceOpen, setSourceOpen] = useState(false)
  const [source, setSource] = useState('main')
  useEffect(() => { setSource('main') }, [pkgIndex])
  const [tab, setTab] = useState('kt')
  const revision = useRef('')
  const { data, isLoading, error } = useQuery({ queryKey: ['trm', id], queryFn: () => api.purchaseReview(id), refetchOnWindowFocus: false })
  const [trm, setTrm] = useState<TRM | null>(null)
  const [saving, setSaving] = useState(false)
  const saved = useRef('')
  const dirty = !!trm && JSON.stringify(trm) !== saved.current
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && !saving && currentLocation.pathname !== nextLocation.pathname)
  useBeforeUnload(useCallback((event: BeforeUnloadEvent) => {
    if (dirty) { event.preventDefault(); event.returnValue = '' }
  }, [dirty]))
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    const dialog = Modal.confirm({ title: '采购信息尚未保存', content: '离开后将丢弃本次修改。请先保存，或确认放弃修改。',
      okText: '放弃修改并离开', cancelText: '继续核对', onOk: () => blocker.proceed(), onCancel: () => blocker.reset() })
    return () => dialog.destroy()
  }, [blocker])
  useEffect(() => {
    if (data && !dirty) {
      saved.current = JSON.stringify(data.value)
      revision.current = data.revision
      setTrm(data.value)
    }
  }, [data, dirty])
  const first = data?.issues[pkgIndex]?.find(i => i.blocking)?.field
  useEffect(() => {
    if (!first) return
    const batch = ['batch_no', 'batch_name'].includes(first)
    setTab(batch ? 'kt' : 'pk')
    const frame = requestAnimationFrame(() => document.getElementById(
      batch ? 'purchase-' + first : 'purchase-' + pkgIndex + '-' + first
    )?.focus())
    return () => cancelAnimationFrame(frame)
  }, [first, pkgIndex])

  if (error) return <Alert type="error" message={errorMessage(error)} />
  if (isLoading || !trm || !data) return <Spin />

  const pkg = trm.packages[pkgIndex]
  const pending = data.issues[pkgIndex]?.filter(i => i.blocking && i.code !== 'missing_field' && i.field !== 'use_quote_spec') ?? []
  const needsBasis = !!pkg?.quote_spec && !pkg.use_quote_spec
  const missing = [['批次名称',trm.batch_name],['采购编号',trm.batch_no],['分标名称',pkg?.sub_name],['包号',pkg?.pkg_no]].filter(([,v])=>!v?.trim())
  const save = async (continueToQualification = false) => {
    setSaving(true)
    try {
      const result = await api.confirmTrm(id, trm, revision.current, !continueToQualification)
      revision.current = result.revision
      saved.current = JSON.stringify(trm)
      await qc.invalidateQueries({queryKey:['trm',id]})
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['project-detail', id] }),
        qc.invalidateQueries({ queryKey: ['projects'] }),
        qc.invalidateQueries({ queryKey: ['qualification', id] }),
        qc.invalidateQueries({ queryKey: ['workflow', id] }),
        qc.invalidateQueries({ queryKey: ['preparation', id] }),
        qc.invalidateQueries({ queryKey: ['requirements', id] }),
      ])
      message.success(continueToQualification ? '采购信息已确认' : '草稿已暂存，尚未替换确认版')
      if (continueToQualification) nav(href('workbench', pkgIndex, 'prepare'))
    } catch (e) { message.error(errorMessage(e)) } finally { setSaving(false) }
  }
  const setPkg = (i: number, p: PackageTRM) => setTrm({ ...trm, packages: trm.packages.map((x, k) => k === i ? p : x) })

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="middle">
      <Space wrap style={{ justifyContent: 'space-between', width: '100%' }}><Text type="secondary">系统已从原件提取，核对即可，有误再修改。未知留空，原件写明无限价时填“无”。</Text><Space wrap><Button onClick={() => setSourceOpen(true)}>查看采购原文</Button><Button href={api.sourceArchiveUrl(id)}>下载原包核对附件</Button></Space></Space>
      {trm.warnings.length > 0 && <Collapse items={[{ key: 'warnings', label: `有 ${trm.warnings.length} 条提取提醒，展开核对`, children: <ul>{trm.warnings.map((warning, i) => <li key={i}>{purchaseWarningLabel(warning)}</li>)}</ul> }]} />}
      {data.draft && <Alert message="正在编辑暂存草稿，生成仍使用已确认版本" type="info" showIcon />}
      {pkg?.quote_spec && <QuoteSpecReview pkg={pkg} index={pkgIndex} onChange={next => setPkg(pkgIndex, next)} />}
      {missing.length > 0 && <Alert type="error" showIcon message={'还需补录 · '+missing.map(r=>r[0]).join('、')} action={<Button onClick={()=>setTab(!trm.batch_name.trim()||!trm.batch_no.trim()?'kt':'pk')}>定位字段</Button>}/>}
      {pending.map(i=><Alert key={i.message} showIcon type="error" message={i.message} description={i.action+'。上传将新建项目，保留原记录。'} action={<Button onClick={()=>nav('/projects?new=1')}>补交完整包</Button>}/>)}
      <div><Tabs activeKey={tab} onChange={setTab} items={[
        { key: 'kt', label: '关键投标要求', children: <>
          <Form layout="vertical" component="div">
            {([['batch_name','批次名称'],['batch_no','采购编号'],['purchaser','采购人']] as const).map(([key,label])=><Form.Item key={key} label={label} required={key!=='purchaser'}>
              <Input id={'purchase-'+key} value={trm[key]} onChange={e=>setTrm({...trm,[key]:e.target.value})} placeholder="请对照原件填写" />
            </Form.Item>)}
          </Form>
          <KeyTermsForm kt={trm.key_terms} onChange={(k) => setTrm({ ...trm, key_terms: k })} />
        </> },
        { key: 'pk', label: `采购包（${trm.packages.length}）`, children: (
          <Tabs className="package-tabs" tabPosition="top" activeKey={String(pkgIndex)} onChange={key => setPkgIndex(Number(key))} items={trm.packages.map((p, i) => ({
            key: String(i), label: `${p.sub_no} ${p.sub_name} ${p.pkg_no}`.trim() || `第 ${i + 1} 条（包号待核对）`,
            children: <PackagePanel index={i} pkg={p} onChange={(np) => setPkg(i, np)} />,
          }))} />
        ) },
        { key: 'rj', label: `可能导致投标无效的情形（${trm.rejection_rules.length}）`, children: (
          <Table size="small" rowKey={(_, i) => String(i)} pagination={{ pageSize: 15 }} dataSource={trm.rejection_rules}
            columns={[{ title: '类别', dataIndex: 'category', width: 110 }, { title: '方面', dataIndex: 'aspect', width: 110 }, { title: '具体情形', dataIndex: 'text' }]} />
        ) },
        { key: 'sb', label: `投标文件怎么提交（${trm.submission_table.length}）`, children: (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Text type="secondary">查看需要提交哪些材料、通过什么渠道提交，以及在投标工具中的上传位置。</Text>
            <Table size="small" rowKey={(_, i) => String(i)} pagination={false} dataSource={trm.submission_table}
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
            <Table size="small" rowKey={(_, i) => String(i)} pagination={{ pageSize: 20 }} dataSource={trm.prenotice}
              columns={[{ title: '条款编号', dataIndex: 'clause_no', width: 100 }, { title: '事项', dataIndex: 'name', width: 200 }, { title: '具体要求', dataIndex: 'content' }]} />
          </Space>
        ) },
      ]} /></div><Drawer title="采购原文" width="min(900px, 96vw)" open={sourceOpen} onClose={() => setSourceOpen(false)}>
        <Select aria-label="选择采购原件" style={{ width: '100%', marginBottom: 16 }} value={source} onChange={setSource}
          options={[{ value: 'main', label: '采购主文件' }, ...(trm.packages[pkgIndex]?.spec_docs ?? []).map((spec, index) => ({ value: `spec:${index}`, label: spec.title || spec.spec_id || spec.source }))]} />
        <SourceDocument id={id} pkgIndex={pkgIndex} source={source} />
      </Drawer>
      <Card size="small" className="confirmation-actions workflow-footer">
        <Space wrap>
          <Input aria-label="修正依据" placeholder="修正依据（原件、页码或澄清记录）" value={trm.review_basis} onChange={e=>setTrm({...trm,review_basis:e.target.value})}/>
          <Button type="primary" disabled={!!missing.length || !!pending.length || needsBasis} loading={saving} onClick={() => save(true)}>确认并准备投标文件</Button>
          <Button disabled={saving} onClick={() => save()}>暂存草稿</Button>
          <Text type="secondary">确认后用于资格检查、标书生成和审查。更换包身份需重新选择材料。</Text>
        </Space>
      </Card>
    </Space>
  )
}
