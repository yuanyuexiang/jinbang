import { errorMessage } from '../uiLabels'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Collapse, Input, Radio, Space, Typography } from 'antd'
import { api } from '../api'

type Relationship = Parameters<typeof api.saveRelationship>[3]

export default function RelationshipConfirmation({ id, profile, pkgIndex, disabled, saving, nextTitle, onSave, onCancel, onDirtyChange }: {
  id: string; profile: string; pkgIndex: number; disabled: boolean; saving: boolean; nextTitle?: string
  onSave: (value: Relationship, advance: boolean) => void; onCancel: () => void; onDirtyChange: (dirty: boolean) => void
}) {
  const { data, error, refetch } = useQuery({
    queryKey: ['relationship', id, profile, pkgIndex],
    queryFn: () => api.relationship(id, profile, pkgIndex),
  })
  const [draft, setDraft] = useState<Relationship & { confirmedAt?: string }>()
  const status = draft?.status ?? (data?.stale ? undefined : data?.confirmation?.status)
  const people = draft?.people ?? data?.confirmation?.people ?? []
  const conflict = !!draft && !saving && (draft.source !== data?.source || draft.confirmedAt !== data?.confirmation?.confirmed_at)
  const locked = disabled || saving || !data || conflict
  const edit = (choice: Relationship['status'] | undefined, rows: string[][]) => {
    if (locked || !choice) return
    setDraft({ status: choice, people: rows, source: data.source, confirmedAt: data.confirmation?.confirmed_at })
    onDirtyChange(true)
  }
  const save = (advance: boolean) => {
    if (locked || !status) return
    onSave({ source: draft?.source ?? data.source, status, people: status === 'none' ? [] : people }, advance)
  }
  return <Card size="small" title="核对本企业与国家电网人员的关系" loading={!data && !error}>
    <Space direction="vertical" style={{ width: '100%' }}>
      {error && <Alert type="error" message={errorMessage(error)} action={<Button onClick={() => void refetch()}>重试</Button>} />}
      {conflict && <Alert type="warning" showIcon message="原条款或确认记录已更新。请关闭后重新打开核对。当前填写内容仍保留在这里。" />}
      <Typography.Text>无需另行上传承诺书模板。请核实本企业法定代表人、出资人、高管等是否存在招标文件规定的关系，系统将按确认结果选用本次招标原条款并排版。</Typography.Text>
      {data?.stale && <Alert type="warning" showIcon message="招标要求已变化，原确认已失效，请重新核实并确认。" />}
      {!data?.confirmation && <Typography.Text type="secondary">尚未确认，请先核对招标原条款，再根据实际情况选择。</Typography.Text>}
      {data && <Collapse size="small" items={[{ key: 'source', label: '查看招标原条款', children: data.options.length
        ? data.options.map((text, i) => <Typography.Paragraph key={i}>{text}</Typography.Paragraph>)
        : <Alert type="warning" message="当前解析结果未提取到两项原条款。生成时会再次查找采购文件规定的格式；若格式无法识别，会保留待核对提示，无需另交模板。" /> }]} />}
      <Radio.Group value={status} disabled={locked} onChange={e => edit(e.target.value, people)}>
        <Radio value="none">不存在相关情形</Radio><Radio value="exists">存在相关情形</Radio>
      </Radio.Group>
      {status === 'exists' && <>
        <Typography.Text type="secondary">每行填写一组关系双方信息。缺项会在生成文件中标记待补充；非在职人员请填写离职或退休时间。</Typography.Text>
        {people.map((row, i) => <Card key={i} size="small" title={`关系 ${i + 1}`} extra={<Button disabled={locked} onClick={() => edit(status, people.filter((_, n) => n !== i))}>删除</Button>}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
            {data?.labels.map((label, j) => <label key={j}>{j < 6 ? '本企业 · ' : '国网人员 · '}{label}
              <Input value={row[j]} aria-label={`关系${i + 1}-${j}-${label}`} maxLength={300} disabled={locked}
                onChange={e => edit(status, people.map((r, n) => n === i ? r.map((v, k) => k === j ? e.target.value : v) : r))} />
            </label>)}
          </div>
        </Card>)}
        <Button disabled={locked || people.length >= 100} onClick={() => edit(status, [...people, Array(13).fill('')])}>添加关系人员</Button>
      </>}
      <Space wrap>
        <Button disabled={saving} onClick={onCancel}>取消</Button>
        <Button type={nextTitle ? 'default' : 'primary'} disabled={locked || !status} loading={saving} onClick={() => save(false)}>保存</Button>
        {nextTitle && <Button type="primary" disabled={locked || !status} onClick={() => save(true)}>保存并处理下一项</Button>}
        {nextTitle && <Typography.Text type="secondary">下一项 · {nextTitle}</Typography.Text>}
      </Space>
      {data?.confirmation && <Typography.Text type="secondary">上次确认：{data.confirmation.confirmed_by} · {new Date(data.confirmation.confirmed_at).toLocaleString()}。本确认仅适用于当前企业及采购包；更改后需重新生成，签章仍按招标要求办理。</Typography.Text>}
    </Space>
  </Card>
}
