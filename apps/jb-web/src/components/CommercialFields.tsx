import { Alert, Checkbox, Collapse, Form, FormInstance, Input, Radio, Select, Table, Typography } from 'antd'
import { useState } from 'react'
import type { PreparationState } from '../api'

const taxTypes: Record<string, string> = {
  general: '一般纳税人证明', small: '小规模纳税人证明', preference: '税率优惠证明',
}

function QuoteResponses({ items, value = {}, onChange }: {
  items: NonNullable<PreparationState['quote_items']>
  value?: Record<string, string>; onChange?: (answers: Record<string, string>) => void
}) {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const matches = items.filter(x => x.desc.includes(search) || String(x.seq) === search)
  const missing = items.filter(x => !value[x.key]?.trim())
  return <>
    <Typography.Paragraph>共 {items.length} 项，待填 {missing.length} 项。采购原文仅供对照，请按拟供产品填写。</Typography.Paragraph>
    <Input placeholder="查找序号、物资名称或型号" allowClear value={search}
      onChange={e => { setSearch(e.target.value.trim()); setPage(1) }} />
    <Table size="small" dataSource={matches} rowKey="key" scroll={{ x: 580 }}
      pagination={{ current: page, onChange: setPage, pageSize: 6, showSizeChanger: false }}
      columns={[
        { title: '序号', dataIndex: 'seq', width: 60 },
        { title: '采购原文', render: (_, x) => <>{x.desc}<br />
          <Typography.Text type="secondary">{x.qty}{x.unit} · 原表第 {x.line} 行</Typography.Text></> },
        { title: '我方技术响应', width: '42%', render: (_, x) => <Input.TextArea
          aria-label={`第${x.seq}项技术响应`} autoSize={{ minRows: 2, maxRows: 8 }}
          placeholder="规格、型号及技术参数" value={value[x.key] ?? ''}
          onChange={e => onChange?.({ ...value, [x.key]: e.target.value })} /> },
      ]} />
  </>
}

export default function CommercialFields({ snapshot, form }: { snapshot: PreparationState; form: FormInstance }) {
  const tax = Form.useWatch('tax', form)
  const support = Form.useWatch('support', form) ?? {}
  const options = (kind: string) => snapshot.profile.certificates
    .filter(x => x.cert_type === kind && x.status === 'approved' && x.attachments?.length &&
      (!snapshot.selected_certificates || snapshot.selected_certificates.includes(x.id)))
    .map(x => ({ value: x.id, label: [x.name, x.valid_from, x.number].filter(Boolean).join(' · ') }))
  const proof = (name: string, kind: string) =>
    <Form.Item name={name} label={kind}><Select allowClear options={options(kind)} placeholder="从本包已选用、已审核且有附件的证照中选择" /></Form.Item>
  return <>
    <Alert type="info" showIcon message="只填写已核实的内容，未知可留空暂存。变更采购要求、企业资料或本包选材后需重新核对。" />
    <Form.Item name="source" label="核对依据（采购条款、凭证或确认记录）" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} /></Form.Item>
    <Form.Item name="business_deviation" label="商务偏差"><Input.TextArea placeholder="逐条说明偏差，确认无偏差后方可填写“无偏差”" /></Form.Item>
    <Form.Item name="technical_deviation" label="技术偏差"><Input.TextArea placeholder="填写核对结论。系统识别的参数偏差会保留" /></Form.Item>
    {!!snapshot.quote_items?.length && <>
      <Form.Item name="quote_basis_confirmed" valuePropName="checked">
        <Checkbox>已核实本包报价明细适用于技术响应，且没有遗漏另册规范或其他技术要求</Checkbox>
      </Form.Item>
      <Form.Item name="quote_responses" label="物资清单逐项响应">
        <QuoteResponses items={snapshot.quote_items} />
      </Form.Item>
    </>}
    <Form.Item name="signed_on" label="已确认的签署日期"><Input type="date" /></Form.Item>
    <Form.Item name="tripartite" label="三方约定（核对招标代理服务费支付条款）"><Radio.Group options={[{ label: '适用', value: true }, { label: '不适用', value: false }, { label: '待核对', value: null }]} /></Form.Item>
    <Form.Item name="same_bid" label="股东及自然人控股企业同标同包参投情况"><Input.TextArea placeholder="填写名称，每行一项。确认均未参投后填写“无”" /></Form.Item>
    <Typography.Paragraph type="secondary">截图请选时点材料，在生效日期录入查询日，核对股东名称及比例可见。</Typography.Paragraph>
    {proof('registry_proof', '股权公示截图')}
    {proof('other_proof', '股权第三方截图')}
    <Form.Item name="name_change" label="企业历史名称和证明抬头"><Input.TextArea placeholder="名称未变更且证明抬头一致时填写“无”，否则填写变更说明并关联证明" /></Form.Item>
    {proof('change_proof', '更名证明')}
    <Form.Item name="tax" label="本包税务身份"><Select allowClear onChange={() => form.setFieldValue('tax_proof', undefined)} options={Object.entries(taxTypes).map(([value, label]) => ({ value, label: label.replace('证明', '') }))} /></Form.Item>
    {tax && proof('tax_proof', taxTypes[tax])}
    <Form.Item name="reuse_cover" valuePropName="checked"><Checkbox>已核对原件，允许将共用开标封面用于商务、技术两册</Checkbox></Form.Item>
    <Form.Item name="omit_relation_table" valuePropName="checked"><Checkbox>已核对格式允许，确认不存在人员关系时省略空表和配套说明</Checkbox></Form.Item>
    {!!snapshot.business_items.length && <>
      <Typography.Title level={5}>逐项核对商务评分</Typography.Title>
      <Typography.Paragraph>{snapshot.business_items[0].source}</Typography.Paragraph>
      <Collapse items={snapshot.business_items.map(x => ({ key: x.key, forceRender: true, label: x.group + ' · ' + x.element,
        children: <><Typography.Paragraph style={{whiteSpace:'pre-wrap'}}>{x.content}</Typography.Paragraph>
          <Form.Item name={['support', x.key]} label="本项证明"><Select mode="multiple" options={options('商务评分证明')} onChange={ids => {
            if (ids.length) form.setFieldValue('checked', (form.getFieldValue('checked') ?? []).filter((v: string) => v !== x.key))
          }} /></Form.Item></> }))} />
      <Form.Item name="checked" label="已逐条检查，无需另附证明的项目"><Checkbox.Group options={snapshot.business_items.map(x => ({ value: x.key, label: x.element, disabled: !!support[x.key]?.length }))} /></Form.Item>
    </>}
  </>
}
