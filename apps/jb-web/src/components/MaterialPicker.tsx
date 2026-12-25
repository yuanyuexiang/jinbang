import { errorMessage } from '../uiLabels'
import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Select, Space, Tag, Typography, message } from 'antd'
import { api, KbItem, MaterialSelection } from '../api'
import { automaticFinancialIds, sameMaterials } from './preparationTasks'

const KINDS = [
  ['certificates', '本包证照与查询材料'],
  ['performances', '本包业绩'], ['financials', '财务报告年度'],
  ['products', '产品'], ['test_reports', '检测报告'],
] as const

export default function MaterialPicker({ id, profile, pkgIndex, disabled, onSaved, onDirtyChange, financialYears }: {
  id: string; profile: string; pkgIndex: number; disabled: boolean; onSaved: () => void
  onDirtyChange?: (dirty: boolean) => void
  financialYears?: number[]
}) {
  const qc = useQueryClient()
  const queryKey = ['materials', id, profile, pkgIndex]
  const { data, error, refetch } = useQuery({
    queryKey,
    queryFn: () => api.materials(id, profile, pkgIndex),
  })
  const [draft, setDraft] = useState<{ base: MaterialSelection; selection: MaterialSelection }>()
  const [saving, setSaving] = useState(false)
  const selection = draft?.selection ?? data?.selection ?? {}
  const dirty = !!draft && !!data && !sameMaterials(selection, data.selection)
  const conflict = dirty && !saving && !sameMaterials(draft.base, data.selection)
  const edit = (next: MaterialSelection) => {
    if (data) setDraft(sameMaterials(next, data.selection) ? undefined : { base: draft?.base ?? data.selection, selection: next })
  }
  useEffect(() => { if (draft && data && !dirty) setDraft(undefined) }, [draft, data, dirty])
  useEffect(() => { onDirtyChange?.(dirty || saving) }, [dirty, saving, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])
  const save = async () => {
    if (!dirty || conflict || disabled || saving) return
    setSaving(true)
    try {
      await api.saveMaterials(id, profile, pkgIndex, selection)
      // 已收到保存成功回执。即便随后读取失败，也不要把刚保存的选择误报为未保存。
      qc.setQueryData<typeof data>(queryKey, latest => latest && { ...latest, selection })
      setDraft(undefined)
      const result = await refetch()
      onSaved()
      if (result.isError) {
        message.warning('本包资料选择已保存，暂时无法刷新，请重试读取。')
        return
      }
      message.success('本包资料选择已保存，请更新标书并检查')
    } catch (e) { message.error(errorMessage(e)) } finally { setSaving(false) }
  }
  return <Card size="small" title={profile} loading={!data && !error}
    extra={data && <Tag role="status" color={dirty ? 'orange' : 'blue'}>{saving ? '正在保存' : dirty ? '未保存' : '当前生效'}</Tag>}>
    {error && <Alert type="error" message={errorMessage(error)} action={<Button onClick={() => void refetch()}>重新读取</Button>} />}
    {conflict && <Alert type="warning" showIcon message="本包的资料选择已在别处更新。已保留你的修改，请核对后载入最新选择。"
      action={<Button onClick={() => setDraft(undefined)}>载入最新选择</Button>} />}
    {data?.profile.is_demo === true && <Alert type="warning" showIcon message="演示档案：文件使用模拟数据并带演示标识，不可用于正式投标" style={{ marginBottom: 12 }} />}
    <Typography.Paragraph type="secondary">自动选用已审核资料。清空某一类表示本包不使用该类资料。人员和岗位在“本次项目团队”中填写。更改选材后需更新标书并检查。</Typography.Paragraph>
    <Space direction="vertical" style={{ width: '100%' }}>
      {data && KINDS.map(([kind, label]) => {
        const items = (data.profile[kind] as KbItem[]).filter(x => x.status === 'approved')
        const automatic = selection[kind] == null
        const defaultIds = kind === 'financials'
          ? financialYears ? automaticFinancialIds(items, financialYears) : []
          : items.map(x => x.id)
        return <div key={kind}>
          <Typography.Text>{label}{automatic ? '（自动选择）' : selection[kind]?.length ? '（手动选择）' : '（本包不使用）'}</Typography.Text>
          {!automatic && <Button type="link" size="small" disabled={disabled || saving || conflict} onClick={() => edit({ ...selection, [kind]: null })}>此类恢复自动</Button>}
          <Select mode="multiple" allowClear aria-label={label} style={{ width: '100%' }} disabled={disabled || saving || conflict}
            value={automatic ? defaultIds : selection[kind] ?? []}
            onChange={value => edit({ ...selection, [kind]: value })}
            options={items.map(x => ({ value: x.id, label: String(x.project ?? x.name ?? x.year ?? x.model ?? x.id) + (x.report_kind === 'comparative' ? '（比较列）' : '') }))} />
          {kind === 'financials' && <Typography.Text type="secondary">
            {!financialYears ? '暂未读取采购要求中的财务年度。' : financialYears.length
              ? `自动选择仅使用采购要求指定的独立审计报告（${financialYears.join('、')} 年）。`
              : '采购文件未指定年度时，自动选用最近三个已审核的独立审计年度。'}
          </Typography.Text>}
        </div>
      })}
      <Space wrap>
        <Button type="primary" onClick={save} disabled={disabled || !dirty || conflict} loading={saving}>保存资料选择</Button>
        <Button onClick={() => edit({ personnel: selection.personnel })} disabled={disabled || saving || conflict || !KINDS.some(([kind]) => selection[kind] != null)}>恢复自动选择</Button>
        {dirty && !conflict && <Button disabled={saving} onClick={() => setDraft(undefined)}>撤销修改</Button>}
      </Space>
    </Space>
  </Card>
}
