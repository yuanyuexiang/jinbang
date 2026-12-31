import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Collapse, Form, Input, InputNumber, Modal, Popconfirm, Popover, Select, Space, Table, Tag, Tooltip, Typography, Upload, message } from 'antd'
import { PlusOutlined, UploadOutlined } from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import { api, Attachment, EvidenceOrigin, KbItem } from '../../api'
import AttachmentLink from '../../components/AttachmentLink'
import { FieldSpec, KindSpec } from './fields'
import { errorMessage, attachmentKindLabel, kbOptionLabel } from '../../uiLabels'
import { EvidenceLink } from './CompanyEnrichment'

const DATE_RULE = { pattern: /^\d{4}(-\d{2}(-\d{2})?)?$/, message: '请按“年-月-日”填写，例如 2026-11-04；也可只填到月' }
const BOOL3 = [{ value: true, label: '是' }, { value: false, label: '否' }]

/** 键值对 ↔ "k=v" 多行文本（产品参数表） */
const kvToText = (o: Record<string, string> | undefined) => Object.entries(o ?? {}).map(([k, v]) => `${k}=${v}`).join('\n')
const textToKv = (t: string | undefined) => Object.fromEntries(
  (t ?? '').split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const i = l.indexOf('=')
    return i < 0 ? [l, ''] : [l.slice(0, i).trim(), l.slice(i + 1).trim()]
  }))

function renderCell(f: FieldSpec, v: unknown) {
  switch (f.type) {
    case 'bool3':
      return v === true ? <Tag color="green">是</Tag> : v === false ? <Tag>否</Tag> : <Tag color="orange">未录入</Tag>
    case 'tags': {
      const values = (v as string[] | undefined) ?? []
      if (!values.length) return <Typography.Text type="secondary">—</Typography.Text>
      return <div className="kb-cell-tags">
        {values.slice(0, 2).map((x) => <Tooltip key={x} title={x}><Tag>{x}</Tag></Tooltip>)}
        {values.length > 2 && <Popover trigger="click" title={f.label} content={
          <div className="kb-tags-detail">{values.map((x) => <Tag key={x}>{x}</Tag>)}</div>
        }><Button type="link" size="small">查看全部（{values.length}）</Button></Popover>}
      </div>
    }
    case 'kv': {
      const o = (v ?? {}) as Record<string, string>
      const n = Object.keys(o).length
      return <Tooltip title={<pre style={{ margin: 0 }}>{kvToText(o)}</pre>}>{n} 项</Tooltip>
    }
    case 'textarea':
      return <Typography.Paragraph ellipsis={{ rows: 2, tooltip: String(v ?? '') }} style={{ margin: 0 }}>{String(v ?? '')}</Typography.Paragraph>
    case 'select':
      if (f.key === 'validity_kind' || f.key === 'report_kind') return kbOptionLabel(String(v ?? '未录入'))
      if (f.key === 'status') return v === 'draft' ? <Tag color="orange">待审核</Tag> : <Tag color="green">已审核</Tag>
      return String(v ?? '')
    default:
      return v === null || v === undefined || v === '' ? <Typography.Text type="secondary">—</Typography.Text> : String(v)
  }
}

function fieldInput(f: FieldSpec) {
  switch (f.type) {
    case 'textarea': return <Input.TextArea rows={f.key === 'text' ? 8 : 4} />
    case 'number': return <InputNumber style={{ width: '100%' }} />
    case 'date': return <Input placeholder="例如 2026-11-04" />
    case 'bool3': return <Select allowClear placeholder="未录入" options={BOOL3} />
    case 'tags': return <Select mode="tags" tokenSeparators={[',', '，', ' ']} options={f.options?.map((o) => ({ value: o }))} />
    case 'kv': return <Input.TextArea rows={6} placeholder={f.key === 'summary_fields'
      ? '专业工种=电气试验\n特种作业证/准操项目=高压电工作业' : '参数名=值\n例：CPU=2*32Core@2.6GHz'} />
    case 'select': return <Select allowClear={f.key !== 'status'} options={f.options?.map((o) => ({ value: o, label: kbOptionLabel(o) }))} />
    default: return <Input />
  }
}

function fieldItem(f: FieldSpec) {
  const wide = ['textarea', 'kv', 'tags'].includes(f.type ?? '')
  return <Form.Item key={f.key} name={f.key} label={f.label} extra={f.hint} style={wide ? { gridColumn: '1 / -1' } : undefined}
    rules={[...(f.required ? [{ required: true, whitespace: f.type === undefined, message: `请填写${f.label}` }] : []),
      ...(f.type === 'date' ? [DATE_RULE] : []), ...(f.key === 'summary_fields' ? [{
        validator: async (_: unknown, text: string) => {
          const keys = new Set<string>()
          for (const line of (text || '').split('\n').filter(line => line.trim())) {
            const i = line.indexOf('=')
            const key = line.slice(0, i).normalize('NFKC').replace(/\s/g, '')
            if (i <= 0 || !key || !line.slice(i + 1).trim()) throw new Error('每行请填写“原表头=值”')
            if (keys.has(key)) throw new Error(`表头“${key}”重复，请用上级表头区分`)
            keys.add(key)
          }
        },
      }] : [])]}>
    {fieldInput(f)}
  </Form.Item>
}

function PersonProjects() {
  return <Form.List name="project_experiences">{(fields, { add, remove }) => <>
    {fields.map(({ key, name }) => <div key={key}>
      <Space><strong>个人项目 {name + 1}</strong><Button type="link" danger onClick={() => remove(name)}>移除</Button></Space>
      <div className="kb-item-form-grid">
        {Object.entries({ project: '项目名称', scale: '规模', period: '起止时间', role: '在该项目担任的职务', awards: '获奖情况', source: '出处（内部核对）' }).map(([key, label]) =>
          <Form.Item key={key} name={[name, key]} label={label} rules={[{ required: key === 'project', whitespace: true, message: '请填写项目名称' }]}><Input /></Form.Item>)}
      </div>
    </div>)}
    <Button type="dashed" onClick={() => add({})}>＋ 添加个人项目经历</Button>
  </>}</Form.List>
}

/** 某类知识库条目的通用管理页：表格 + 新增/编辑弹窗 + 删除 + 附件挂载。字段由 KindSpec 驱动。 */
export default function KbItemsTab({ company, spec }: { company: string; spec: KindSpec }) {
  const qc = useQueryClient()
  const key = ['kb', company, spec.kind]
  const { data: items = [], isLoading } = useQuery({ queryKey: key, queryFn: () => api.kbList<KbItem>(company, spec.kind) })
  const { data: attachments = [] } = useQuery({ queryKey: ['attachments', company], queryFn: () => api.attachments(company) })
  const [editing, setEditing] = useState<KbItem | null | 'new'>(null)
  const [attachmentItem, setAttachmentItem] = useState<KbItem | null>(null)
  const [form] = Form.useForm()
  const selectedFiles: string[] = Form.useWatch('attachments', form) ?? []
  const [expanded, setExpanded] = useState<string[]>([])
  const groups = [...new Set(spec.fields.flatMap(f => f.group ? [f.group] : []))]
  const invalidate = () => {
    for (const k of [key, ['profiles'], ['profile', company], ['expiry', company]]) qc.invalidateQueries({ queryKey: k })
    if (spec.kind === 'personnel') for (const key of ['preparation', 'materials', 'workflow', 'qualification']) {
      void qc.invalidateQueries({ queryKey: [key], predicate: q => q.queryKey.includes(company) })
    }
  }

  const save = useMutation({
    mutationFn: (payload: Partial<KbItem>) => editing && editing !== 'new'
      ? api.kbUpdate(company, spec.kind, editing.id, payload)
      : api.kbCreate(company, spec.kind, payload),
    onSuccess: () => { message.success('已保存'); setEditing(null); invalidate() },
    onError: (e) => message.error(errorMessage(e)),
  })
  const remove = useMutation({
    mutationFn: (id: string) => api.kbDelete(company, spec.kind, id),
    onSuccess: () => { message.success('已删除'); invalidate() },
    onError: (e) => message.error(errorMessage(e)),
  })

  const open = (item: KbItem | 'new') => {
    setEditing(item)
    setExpanded([])
    const init: Record<string, unknown> = item === 'new' ? { status: 'approved' } : { ...item }
    for (const f of spec.fields) if (f.type === 'kv') init[f.key] = kvToText(init[f.key] as Record<string, string>)
    form.resetFields()
    form.setFieldsValue(init)
  }
  const [params] = useSearchParams()
  const handledItem = useRef('')
  const requestedItem = params.get('item') ?? ''
  useEffect(() => {
    if (!requestedItem || handledItem.current === requestedItem || isLoading) return
    const item = items.find(x => x.id === requestedItem)
    if (requestedItem === 'new' || item) {
      handledItem.current = requestedItem
      open(item ?? 'new')
    }
  }, [requestedItem, items, isLoading])
  const submit = async () => {
    const v = await form.validateFields().catch(({ errorFields }) => {
      setExpanded(groups)
      const first = errorFields?.[0]
      if (first) requestAnimationFrame(() => form.scrollToField(first.name, { block: 'center', focus: true }))
    })
    if (!v) return
    for (const f of spec.fields) {
      if (f.type === 'kv') v[f.key] = textToKv(v[f.key])
      if (f.key === 'approved') v[f.key] = v[f.key] ?? false
    }
    save.mutate(v)
  }
  const uploadInForm = async (file: File) => {
    try {
      const a = await api.uploadAttachment(company, spec.attachmentKind, file)
      qc.invalidateQueries({ queryKey: ['attachments', company] })
      form.setFieldValue('attachments', Array.from(new Set([...(form.getFieldValue('attachments') ?? []), a.id])))
      message.success(`已上传 ${a.filename}`)
    } catch (e) { message.error(errorMessage(e)) }
    return false
  }
  const attName = (id: string) => attachments.find((a: Attachment) => a.id === id)
  const sourced = editing && editing !== 'new' ? editing : undefined
  const evidenceOrigin = sourced?.evidence_origin as EvidenceOrigin | undefined

  const columns: ColumnsType<KbItem> = [
    ...spec.fields.filter((f) => f.width).map((f, index) => ({
      fixed: index === 0 ? 'left' as const : undefined,
      title: f.label, dataIndex: f.key, width: f.width, ellipsis: f.type !== 'tags' && f.type !== 'textarea',
      render: (v: unknown) => renderCell(f, v),
    })),
    { title: '附件', dataIndex: 'attachments', width: 120, render: (ids: string[] = [], record) =>
      ids.length ? <Button type="link" size="small" onClick={() => setAttachmentItem(record)}>查看附件（{ids.length}）</Button>
        : <Typography.Text type="secondary">—</Typography.Text> },
    { title: '操作', fixed: 'right', width: 120, render: (_, r) => (
      <Space size="small">
        <Button size="small" type="link" onClick={() => open(r)}>编辑</Button>
        <Popconfirm title="确认删除？" onConfirm={() => remove.mutate(r.id)}><Button size="small" type="link" danger>删除</Button></Popconfirm>
      </Space>
    ) },
  ]

  return (
    <Space className="kb-items-tab" direction="vertical" style={{ width: '100%' }} size="middle">
      {spec.note && <Alert type="info" showIcon message={spec.note} />}
      <Space>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => open('new')}>新增{spec.title}</Button>
        <Typography.Text type="secondary">共 {items.length} 条</Typography.Text>
      </Space>
      <Table<KbItem> size="small" rowKey="id" loading={isLoading} dataSource={items} columns={columns} tableLayout="fixed"
        scroll={{ x: columns.reduce((n, c) => n + Number(c.width ?? 0), 0) }} pagination={items.length > 20 ? { pageSize: 20 } : false} />

      <Modal title={`${String(attachmentItem?.name ?? attachmentItem?.project ?? attachmentItem?.title ?? spec.title)} · 附件`}
        className="jb-dialog" centered open={attachmentItem !== null} onCancel={() => setAttachmentItem(null)}
        footer={<Button onClick={() => setAttachmentItem(null)}>关闭</Button>} width={720}>
        <div className="kb-attachment-list">
          {((attachmentItem?.attachments ?? []) as string[]).map((id) => {
            const attachment = attName(id)
            return <div key={id} className="kb-attachment-row">
              {attachment ? <AttachmentLink id={id} filename={attachment.filename} />
                : <Typography.Text type="secondary">附件不存在或已删除</Typography.Text>}
            </div>
          })}
        </div>
      </Modal>

      <Modal okText="保存" className="jb-dialog" centered cancelText="取消" open={editing !== null} title={editing === 'new' ? `新增${spec.title}` : `编辑${spec.title}`} width={720}
        onCancel={() => setEditing(null)} onOk={submit} confirmLoading={save.isPending} destroyOnClose>
        {evidenceOrigin && <Alert type="info" showIcon style={{ marginBottom: 14 }}
          message={<EvidenceLink origin={evidenceOrigin} />}
          description={evidenceOrigin.kind === 'online' ? '确认后请选择本企业的证明原件，再将此条设为已审核。' : evidenceOrigin.excerpt || undefined} />}
        {sourced && (sourced.award_date || sourced.award_project_no || sourced.award_amount_wan != null) && <Space wrap style={{ marginBottom: 12 }}>
          {sourced.award_date ? <Tag>中标公告日期 {String(sourced.award_date)}</Tag> : null}
          {sourced.award_project_no ? <Tag>公告项目编号 {String(sourced.award_project_no)}</Tag> : null}
          {sourced.award_amount_wan != null ? <Tag>中标金额 {String(sourced.award_amount_wan)} 万元</Tag> : null}
        </Space>}
        <Form form={form} layout="vertical" >
          <div className="kb-item-form-grid">
            {spec.fields.filter(f => !f.group).map(fieldItem)}
            {!!groups.length && <Collapse style={{ gridColumn: '1 / -1', marginBottom: 20 }}
              activeKey={expanded} onChange={keys => setExpanded(Array.isArray(keys) ? keys : [keys])}
              items={groups.map(group => ({ key: group, label: group, forceRender: true, children: <>
                <div className="kb-item-form-grid">{spec.fields.filter(f => f.group === group).map(fieldItem)}</div>
                {group === '工作年限与个人业绩' && <PersonProjects />}
              </> }))} />}
            <Form.Item name="attachments" label="扫描件附件" style={{ gridColumn: '1 / -1' }}
              extra="可从已上传附件中选择，或直接上传（自动归入本类）">
              <Select mode="multiple" placeholder="选择附件" optionFilterProp="label"
                options={attachments.map((a: Attachment) => ({ value: a.id, label: `${a.filename}（${attachmentKindLabel(a.kind)}）` }))} />
            </Form.Item>
            <Space wrap style={{ gridColumn: '1 / -1' }}>
              <Upload beforeUpload={uploadInForm} showUploadList={false} multiple>
                <Button icon={<UploadOutlined />}>上传新附件</Button>
              </Upload>
              {selectedFiles.map(id => {
                const attachment = attName(id)
                return attachment && <AttachmentLink key={id} id={id} filename={attachment.filename} />
              })}
            </Space>
          </div>
        </Form>
      </Modal>
    </Space>
  )
}
