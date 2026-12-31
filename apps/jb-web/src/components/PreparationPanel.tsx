import { errorMessage, taskMessageLabel } from '../uiLabels'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Collapse, Drawer, Form, Input, Modal, Radio, Select, Space, Table, Tag, Typography, message } from 'antd'
import { api, AttachmentSource, FactSuggestions, PreparationState, PreparationTask, BidMember, Person } from '../api'
import CompanyFactsFields, { STAT_FIELDS } from './CompanyFactsFields'
import CommercialFields from './CommercialFields'
import AttachmentLink from './AttachmentLink'
import RelationshipConfirmation from './RelationshipConfirmation'
import { useProjectWorkspace } from './ProjectWorkspace'
import { bidPersonnel, memberTier, nextPreparationTask, preparationTasks } from './preparationTasks'
import BidTeamFields from './BidTeamFields'
import './PreparationPanel.css'
import { projectUrl, taskFinished } from '../projectNavigation'
import { useTask } from '../useTask'

const LABELS: Record<string, string> = { ...Object.fromEntries(STAT_FIELDS), staff_as_of: '统计日期', staff_source: '统计依据', signed_date: '合同签约日期', shareholders: '股东出资明细' }
const ACTIONS: Record<string, string> = {
  commercial: '核对声明与证明', authorization: '选择授权委托人', team: '选择人员和角色', relationship: '确认人员关系',
  registration: '核对登记与股权', statistics: '填写人员统计', performance: '补录合同日期',
}

export default function PreparationPanel({ id, profile, pkgIndex, disabled, onSaved, onRepair, onCheck, onDirtyChange }: {
  id: string; profile: string; pkgIndex: number; disabled: boolean; onSaved: () => void; onRepair: () => void; onCheck: () => void
  onDirtyChange?: (dirty: boolean) => void
}) {
  const qc = useQueryClient()
  const { project } = useProjectWorkspace()
  const pkg = project.package_list[pkgIndex]
  const packageLabel = pkg ? [pkg.sub_no, pkg.pkg_no || `第 ${pkgIndex + 1} 包`].filter(Boolean).join(' ') : '当前采购包'
  const [params, setParams] = useSearchParams()
  const { data, error, refetch } = useQuery({ queryKey: ['preparation', id, profile, pkgIndex], queryFn: () => api.preparation(id, profile, pkgIndex), refetchInterval: 15000 })
  const [editor, setEditor] = useState<{ kind: string; snapshot: PreparationState }>()
  const [saving, setSaving] = useState(false)
  const [dirty, setDirty] = useState(false)
  useEffect(() => { onDirtyChange?.(dirty || saving) }, [dirty, saving, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])
  const contentStart = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (editor) contentStart.current?.scrollIntoView({ block: 'start' })
  }, [editor])
  const groups = data && preparationTasks(data)
  const next = editor && groups && nextPreparationTask(groups.pending, editor.kind)
  const history = editor && ['system', 'other'].includes(editor.kind)
  const stale = !!editor && !history && !!data && data.revision !== editor.snapshot.revision && !saving
  const [form] = Form.useForm()
  const [suggestionTask, setSuggestionTask] = useState<string>()
  const [suggesting, setSuggesting] = useState(false)
  const [itemId, setItemId] = useState<string>()
  const members: BidMember[] = Form.useWatch('members', form) ?? []
  const mode = Form.useWatch('mode', form)
  const personId = Form.useWatch('person_id', form)
  const { data: task, error: taskError } = useTask(suggestionTask)
  const result = task?.status === 'done' ? task.result as unknown as FactSuggestions : undefined
  const suggestion = result?.kind === editor?.kind && result?.profile === profile && result?.pkg_index === pkgIndex && (result?.item_id || '') === (itemId || '') ? result : undefined
  useEffect(() => {
    if (editor && !suggestionTask && data?.active_suggestion) setSuggestionTask(data.active_suggestion)
  }, [editor, suggestionTask, data?.active_suggestion])
  const editorRef = useRef(editor)
  editorRef.current = editor
  const suggestionRunning = suggesting || (!!suggestionTask && !taskFinished(task?.status))
  const suggestionCache = useRef(new Map<string, string>())
  useEffect(() => {
    if (editor?.kind !== 'registration' || disabled) return
    const key = `${id}:${profile}:${pkgIndex}:${editor.snapshot.revision}`
    const cached = suggestionCache.current.get(key)
    if (cached) { setSuggestionTask(cached); return }
    let active = true
    setSuggesting(true)
    void api.suggestPreparation(id, profile, pkgIndex, 'registration').then(r => {
      if (!r.busy_other) suggestionCache.current.set(key, r.task_id)
      if (active) setSuggestionTask(r.task_id)
    }).catch(e => { if (active) message.error(`资料整理未完成，可点击重新查找：${errorMessage(e)}`) })
      .finally(() => { if (active) setSuggesting(false) })
    return () => { active = false; setSuggesting(false) }
  }, [editor, id, profile, pkgIndex, disabled])
  const snapshot = editor?.snapshot
  const roster = useMemo(() => bidPersonnel(data), [data])
  const personnel = useMemo(() => snapshot && snapshot !== data ? bidPersonnel(snapshot) : roster, [snapshot, data, roster])
  const { candidates, agentOptions, tiers } = personnel
  const selectedAgent = candidates.find(p => p.id === personId)
  const updateMembers = (nextMembers: Partial<BidMember>[]) => {
    setDirty(true)
    form.setFieldValue('members', nextMembers)
    form.setFieldValue('arrival_commitment', false)
  }
  const returnTo = projectUrl(id, 'workbench', { profile, pkgIndex }, 'prepare') + (editor ? '&task=' + encodeURIComponent(editor.kind) : '')
  const kbLink = (tab: string) => '/kb/' + encodeURIComponent(profile) + '?tab=' + tab + '&returnTo=' + encodeURIComponent(returnTo)
  const legal = snapshot?.profile.legal_person
  const legalFiles = new Set([...(snapshot?.profile.certificates ?? []).filter(x => x.status === 'approved' && x.cert_type === '身份证明'), ...(snapshot?.profile.personnel ?? []).filter(x => x.status === 'approved')].filter(x => legal && x.name === legal).flatMap(x => x.attachments ?? []))
  const personLink = (person?: Person) => `${kbLink('personnel')}&item=${encodeURIComponent(person?.id ?? 'new')}`
  const open = (kind: string, source = data) => {
    if (!source) return
    setEditor({ kind, snapshot: source })
    setDirty(false)
    setSuggestionTask(undefined)
    setItemId(undefined)
    form.resetFields()
    if (kind === 'statistics') form.setFieldsValue(Object.fromEntries([...STAT_FIELDS.map(x => x[0]), 'staff_as_of', 'staff_source'].map(k => [k, source.profile[k]])))
    if (kind === 'registration') form.setFieldsValue({ registration: source.profile.registration ?? {}, shareholders: source.profile.shareholders ?? [] })
    if (['authorization', 'team', 'commercial'].includes(kind)) form.setFieldsValue(source.facts[kind]?.confirmation?.data ?? (kind === 'team' ? { members: [], arrival_commitment: false } : {}))
    if (kind === 'commercial' && source.facts.commercial?.stale && source.quote_items?.length) {
      form.setFieldValue('quote_basis_confirmed', false)
    }
    if (kind === 'team') {
      const saved = source.facts.team?.confirmation?.data.members ?? []
      form.setFieldValue('members', saved.map(m => ({ ...m, tier: memberTier(m) })))
      if (source.facts.team?.stale || !saved.length) form.setFieldValue('arrival_commitment', false)
    }
  }
  useEffect(() => {
    const target = params.get('task')
    if (!data || editor || saving || disabled || !target || !data.tasks.some(t => t.id === target)) return
    open(target)
    setParams(current => { const next = new URLSearchParams(current); next.delete('task'); return next }, { replace: true })
  }, [data, params, setParams, editor, saving, disabled])
  const discardThen = (action: () => void) => {
    if (saving) return
    if (!dirty) return action()
    Modal.confirm({
      title: '放弃本次修改？', content: '本项还有未保存的内容，放弃后将恢复上次保存的资料。',
      okText: '放弃修改', okButtonProps: { danger: true }, cancelText: '继续编辑', autoFocusButton: 'cancel', onOk: action,
    })
  }
  const close = () => discardThen(() => { setEditor(undefined); setDirty(false) })
  const selectPerformance = (value: string) => {
    if (dirty) form.setFieldValue('id', itemId)
    discardThen(() => {
      setDirty(false); setItemId(value); setSuggestionTask(undefined)
      const item = snapshot?.profile.performances.find(x => x.id === value)
      form.setFieldsValue({ id: value, signed_date: item?.signed_date || '', source: '' })
    })
  }
  const save = async (advance: boolean, relationship?: Parameters<typeof api.saveRelationship>[3]) => {
    if (!editor || disabled || saving || stale) return
    setSaving(true)
    try {
      if (relationship) {
        await api.saveRelationship(id, profile, pkgIndex, relationship)
      } else {
        const values = await form.validateFields()
        // 清空数字需要显式传null，不能被JSON省略后沿用旧值。
        if (editor.kind === 'statistics') for (const [key] of STAT_FIELDS) values[key] = values[key] ?? null
        // 未展开的依据输入框尚未挂载，仍需保留已核对的来源。
        if (editor.kind === 'registration') values.registration = form.getFieldValue('registration')
        if (editor.kind === 'team') values.arrival_commitment = values.arrival_commitment === true
        if (editor.kind === 'team' && !values.members?.length) throw new Error('请先选择团队成员，空名单不能确认为本包团队')
        await api.savePreparation(id, profile, pkgIndex, editor.kind, editor.snapshot.revision, values)
      }
      setDirty(false)
      for (const key of [['profile', profile], ['profiles'], ['materials', id], ['relationship', id], ['qualification', id], ['requirements', id]]) {
        void qc.invalidateQueries({ queryKey: key })
      }
      // 更新其他包的缓存，当前包只读取一次，以最新 revision 打开下一项。
      await qc.invalidateQueries({ queryKey: ['preparation', id], refetchType: 'none' })
      const fresh = await refetch()
      onSaved()
      if (!fresh.isSuccess) {
        setEditor(undefined)
        message.warning('资料已保存，待办刷新失败，请重新读取清单。')
        return
      }
      const { pending } = preparationTasks(fresh.data)
      const remaining = pending.find(t => t.id === editor.kind)
      const following = advance && nextPreparationTask(pending, editor.kind)
      if (following) open(following.id, fresh.data)
      else setEditor(undefined)
      if (remaining) message.info(`已保存，${remaining.title}仍有待核对内容`)
      else message.success(`${editor.snapshot.tasks.find(t => t.id === editor.kind)?.title || '资料'}已保存`)
    } catch (e) {
      if (e && typeof e === 'object' && 'errorFields' in e && Array.isArray(e.errorFields) && e.errorFields.length) {
        form.scrollToField(e.errorFields[0].name, { block: 'center', focus: true })
        message.warning('请先核对标红的字段')
      } else {
        message.error(errorMessage(e))
        if (errorMessage(e).includes('资料已被更新')) void refetch()
      }
    }
    finally { setSaving(false) }
  }
  const suggest = async () => {
    if (!editor) return
    setSuggesting(true)
    try { const r = await api.suggestPreparation(id, profile, pkgIndex, editor.kind, itemId); if (editorRef.current === editor) setSuggestionTask(r.task_id) }
    catch (e) { message.error(errorMessage(e)) } finally { setSuggesting(false) }
  }
  const apply = (candidate: FactSuggestions['candidates'][number]) => {
    if (!editor || stale || suggestion?.revision !== editor.snapshot.revision) return
    setDirty(true)
    const source = `${candidate.source}；原文：${candidate.quote}`
    if (editor.kind === 'registration' && candidate.field !== 'shareholders') {
      form.setFieldValue(['registration', candidate.field], { value: String(candidate.value), not_applicable: false, reason: '', source })
    } else {
      form.setFieldValue(candidate.field, candidate.value)
      if (editor.kind === 'performance') form.setFieldValue('source', source)
      if (editor.kind === 'statistics') form.setFieldValue('staff_source', source)
      if (candidate.field === 'shareholders' && Array.isArray(candidate.value)) form.setFieldValue('shareholders', candidate.value.map(x => ({ ...x, source })))
    }
    message.info('建议已带入表单，尚未保存，请核对后保存')
  }
  const selectedPerformance = snapshot?.profile.performances.find(x => x.id === itemId)
  const sourceLink = ({ attachment_id: id, page }: AttachmentSource, label: string) => id
    ? <AttachmentLink id={id} page={page} filename={snapshot?.attachments.find(a => a.id === id)?.filename || label} label={label} />
    : <Typography.Text>{label}</Typography.Text>
  const attachmentsFor = (ids: string[] = []) => <Space wrap>{ids.map(key => {
    const attachment = snapshot?.attachments.find(x => x.id === key)
    return attachment ? <AttachmentLink key={key} id={key} filename={attachment.filename} /> : null
  })}</Space>
  const signed = data?.facts.authorization?.confirmation?.data
  const who = (id?: string) => (id && roster.names.get(id)) || '待选择'
  const agent = signed?.mode === 'legal' ? `法人本人 · ${data?.profile.legal_person}` : who(roster.agent?.id)
  const dualRole = roster.agent && roster.tiers.get(roster.agent.id)
  const teamNames = [...roster.tiers].map(([id, tier]) => ({ name: who(id), tier }))
  const row = (t: PreparationTask) => {
    const confirmation = data?.readiness.confirmations.find(c => c.task === t.id)
    const notes = t.current_notes?.length ? t.current_notes : confirmation ? [confirmation.message] : []
    const pending = !!confirmation || (t.required && !t.complete)
    const action = t.id === 'commercial' && data?.quote_items?.length ? '填写技术响应及声明' : ACTIONS[t.id]
    return <div key={t.id} className="preparation-task">
      <div className="preparation-task-main">
        <div className="preparation-task-title">
          <strong>{t.title}</strong>
          {pending && <Tag color={confirmation ? 'gold' : 'blue'}>{confirmation ? '生成前确认' : '资料核对'}</Tag>}
          {t.status && <span>{taskMessageLabel(t.status)}</span>}
        </div>
        {pending && notes.length > 0 && <div className="preparation-task-notes">
          {taskMessageLabel(notes[0])}
          {notes.length > 1 && <details>
            <summary>其余 {notes.length - 1} 条</summary>
            <ul>{notes.slice(1).map((note, i) => <li key={i}>{taskMessageLabel(note)}</li>)}</ul>
          </details>}
        </div>}
      </div>
      <Button disabled={disabled} type={pending ? 'default' : 'link'} onClick={() => open(t.id)}>
        {pending ? action || '完善资料' : t.complete ? '查看 / 修改' : '查看 / 完善'}
      </Button>
    </div>
  }
  const sections = groups && [
    { key: 'completed', label: `已完成事项（${groups.completed.length}）`, tasks: groups.completed },
    { key: 'optional', label: `按需完善（${groups.optional.length}）`, tasks: groups.optional },
    { key: 'history', label: '上次生成发现的问题', tasks: groups.history },
  ].filter(section => section.tasks.length).map(({ key, label, tasks }) => ({
    key, label, children: key === 'history'
      ? <Space wrap>
        {tasks.map(t => <Button key={t.id} disabled={disabled} onClick={() => open(t.id)}>{t.title}</Button>)}
        <Button disabled={disabled} onClick={onRepair}>更新标书并检查</Button>
      </Space> : tasks.map(row),
  }))
  return <Card size="small" className="preparation-checklist" loading={!data && !error}
    title={<Space wrap>本包准备清单{groups && <span className="preparation-count" role="status">
      待确认 {groups.confirmations.length} · 待核对 {groups.review.length}
    </span>}</Space>}
    extra={<Button size="small" onClick={onCheck}>按本包核对资料</Button>}>
    {error && <Alert type="error" message={errorMessage(error)} action={<Button onClick={() => void refetch()}>重新读取</Button>} />}
    {groups && <>
      <Typography.Text type="secondary">从<Link to={kbLink('personnel')}>企业资料 · 人员库</Link>的已审核档案中选人。授权委托人可兼任项目负责人或其他主要人员。</Typography.Text>
      <div className="preparation-roster">
        <Button type="link" disabled={disabled} onClick={() => open('authorization')}>授权委托人：{data?.facts.authorization?.stale ? '待重新确认' : agent}{dualRole && `（兼任${dualRole}）`}</Button>
        <Button type="link" disabled={disabled} onClick={() => open('team')}>项目负责人：{data?.facts.team?.stale ? '待重新确认' : teamNames.find(m => m.tier === '项目负责人')?.name || '待选择'}</Button>
        <Button type="link" disabled={disabled} onClick={() => open('team')}>其他主要人员：{data?.facts.team?.stale ? '待重新确认' : teamNames.filter(m => m.tier === '其他主要人员').map(m => m.name).join('、') || '待选择'}</Button>
      </div>
      {groups.pending.map(row)}
      {!groups.pending.length && <Alert type="success" showIcon message="当前清单没有待确认或待核对事项。" />}
      {!!sections?.length && <Collapse size="small" ghost items={sections} />}
      <Space wrap size={[18, 6]} className="preparation-links">
        <Link to={kbLink('main')}>法人、负责人及单位概况</Link>
        <Link to={kbLink('financials')}>年度财务 {data?.financial_years?.join(' / ')}</Link>
        <Link to={kbLink('certificates')}>证照与证明附件</Link>
      </Space>
    </>}
    <Drawer width="min(880px, 96vw)" open={!!editor} destroyOnClose onClose={close} closable={!saving}
      title={<div className="preparation-drawer-title">
        <div>{snapshot?.tasks.find(x => x.id === editor?.kind)?.title ?? '处理任务'}
          {(dirty || saving) && <Tag role="status" color="orange">{saving ? '正在保存' : '未保存'}</Tag>}
          {stale && <Tag role="status" color="red">资料已更新，请重新载入</Tag>}
        </div>
        <small>{profile} · {packageLabel}{editor && !history && (['statistics', 'registration', 'performance'].includes(editor.kind)
          ? ' · 保存将更新企业档案' : ' · 仅用于本包')}</small>
      </div>}
      footer={editor && !history && editor.kind !== 'relationship' && <Space wrap>
        <Button disabled={saving} onClick={close}>取消</Button>
        <Button type={next ? 'default' : 'primary'} disabled={disabled || saving || stale} loading={saving} onClick={() => void save(false)}>保存</Button>
        {next && <Button type="primary" disabled={disabled || saving || stale} onClick={() => void save(true)}>保存并处理下一项</Button>}
        {next && <Typography.Text type="secondary">下一项 · {next.title}</Typography.Text>}
      </Space>}>
      {snapshot && editor && <div ref={contentStart} className="preparation-editor" key={editor.kind + snapshot.revision}>
        {stale && <Alert type="warning" showIcon message="资料已在别处更新，当前填写内容已保留。请核对后重新载入。"
          action={<Button onClick={() => discardThen(() => open(editor.kind))}>载入最新资料</Button>} />}
        {['statistics', 'registration', 'performance', 'team'].includes(editor.kind) && <Card size="small" title={editor.kind === 'team' ? 'AI 查找人员证明并推荐岗位' : '1. 已有资料中的相关记录'} extra={<Button loading={suggestionRunning} disabled={disabled || saving || stale || suggestionRunning || (editor.kind === 'performance' && !itemId)} onClick={() => void suggest()}>{suggestionRunning ? '正在整理资料' : suggestion ? '重新查找' : '查找已有资料'}</Button>}>
          <Typography.Paragraph type="secondary">系统先从本企业已有资料提取，来源和页码随建议带入，无需重复查找。多条同名建议请比较日期与原文后选择；不会覆盖已保存记录。{editor.kind === 'team' ? '核实并保存后，仅作为本包人员安排，不自动认定资格通过。' : '核实并保存后才更新企业资料。'}</Typography.Paragraph>
          {editor.kind === 'registration' && <Collapse items={[{ key: 'files', label: '已提供的相关资料（可直接查看原件）', children: <Space direction="vertical">{snapshot.attachments.filter(a => /营业|信用|公示|股东|章程|补充|说明/.test(a.filename)).map(a => <AttachmentLink key={a.id} id={a.id} filename={a.filename} />)}<Link to={kbLink('attachments')}>查看附件库或补充资料</Link></Space> }]} />}
          {taskError && <Alert type="warning" showIcon message="暂时无法获取查找进度，正在重试" description={errorMessage(taskError)} />}
          {suggestionRunning && !taskError && <Alert type="info" showIcon message="本项目正在整理资料，已接续任务进度。您可以继续核对下方内容，无需重复点击。" />}
          {task && <Alert type={task.status === 'failed' ? 'error' : 'info'} message={task.message} />}
          {result && !suggestion && <Alert type="info" message="其他资料的检索已完成，现在可以开始本项检索。" />}
          {suggestion && <>
            <Typography.Paragraph>{suggestion.message}</Typography.Paragraph>
            {suggestion.recommendations?.map((r, i) => <Card key={`person-${i}`} size="small" title={`${r.name} · ${r.role}（待确认建议）`} extra={<Button disabled={saving || disabled || stale || suggestion.revision !== snapshot.revision || !personnel.names.has(r.person_id) || members.some(x => x.person_id === r.person_id)} onClick={() => updateMembers([...members, { person_id: r.person_id, role: r.role, tier: memberTier(r) }])}>带入待确认团队</Button>}>
              <Typography.Paragraph>{r.reason}</Typography.Paragraph>
              <Typography.Paragraph>原文：{r.quote}</Typography.Paragraph>
              <Typography.Text type="secondary">来源：{sourceLink(r, r.source)}</Typography.Text>
              <Typography.Paragraph>仍需核实：{r.missing.join('、') || '能否参加本包项目情况及岗位资格原件'}。建议不代表资格通过。</Typography.Paragraph>
            </Card>)}
            {suggestion.revision !== snapshot.revision && <Alert type="warning" message="资料已发生变化，请刷新本页并重新查找资料。" />}
            {suggestion.candidates.map((c, i) => <Card size="small" key={i} title={LABELS[c.field] ?? c.field} extra={<Button disabled={suggestion.revision !== snapshot.revision || saving || disabled || stale} onClick={() => apply(c)}>采用此记录（待保存）</Button>}>
              <pre style={{ whiteSpace: 'pre-wrap' }}>{Array.isArray(c.value) ? c.value.map(x => `${x.name}：出资 ${x.amount_wan ?? '未记载'} 万元；比例 ${x.ratio ?? '未记载'}%`).join('\n') : String(c.value)}</pre>
              <Typography.Paragraph>原文：{c.quote}</Typography.Paragraph>
              {sourceLink(c, c.source)}
              <Typography.Paragraph type="secondary">{c.note}</Typography.Paragraph>
            </Card>)}
            {!suggestion.candidates.length && !suggestion.recommendations?.length && <Typography.Paragraph>没有找到可核实的记录。请查看原件，不能据此认定“不适用”。</Typography.Paragraph>}
            <Collapse items={[{ key: 'coverage', label: '查看查找过的资料及未能读取的文件', children: <><ul>{suggestion.checked.map((x, i) => <li key={i}>{sourceLink(x, x.title)}</li>)}</ul><ul>{suggestion.unreadable.map((x, i) => <li key={i}>{x}</li>)}</ul></> }]} />
          </>}
        </Card>}
        {snapshot.tasks.find(t => t.id === editor.kind)?.items.length ? <Collapse items={[{ key: 'issues', label: snapshot.generation_stale ? '历史版本问题（不代表当前缺项）' : '查看关联文件中的原始提示', children: <ul>{snapshot.tasks.find(t => t.id === editor.kind)?.items.map((x, i) => <li key={i}>{x.message}<Typography.Text type="secondary">（{x.file}）</Typography.Text></li>)}</ul> }]} /> : null}
        {editor.kind === 'relationship' ? <RelationshipConfirmation id={id} profile={profile} pkgIndex={pkgIndex}
          disabled={disabled || stale} saving={saving} onCancel={close} nextTitle={next?.title}
          onDirtyChange={setDirty} onSave={(value, advance) => void save(advance, value)} /> :
          <Form form={form} layout="vertical" disabled={disabled || saving || stale}
            onChangeCapture={() => { if (editor.kind === 'registration') setDirty(true) }}
            onValuesChange={changes => {
              if (editor.kind === 'performance' && 'id' in changes) return
              if (editor.kind === 'team' && 'members' in changes) form.setFieldValue('arrival_commitment', false)
              setDirty(true)
            }}>
            {editor.kind === 'registration' && <>
              <Typography.Title level={5}>2. 核对将写入标书的内容</Typography.Title>
              <Collapse items={[{ key: 'original', label: '为什么需要这些信息？查看招标原文', children: snapshot.registration_requirements?.length ? snapshot.registration_requirements.map((x, i) => <Typography.Paragraph key={i}><strong>{x.title}</strong><br />{x.text}</Typography.Paragraph>) : '当前未提取到包含这些字段的招标原表。以下为企业长期资料，不表示本包全部必填；请先核对采购原件。' }]} />
            </>}
            {['statistics', 'registration'].includes(editor.kind) && <CompanyFactsFields kind={editor.kind} form={form} />}
            {editor.kind === 'commercial' && <>
              <Link to={kbLink('certificates')}>维护证照及证明附件</Link>
              <CommercialFields snapshot={snapshot} form={form} />
            </>}
            {editor.kind === 'authorization' && <>
              <Form.Item name="mode" label="本包签署方式" rules={[{ required: true }]}><Radio.Group options={[{ label: '法人本人响应', value: 'legal' }, { label: '委托代理', value: 'agent' }]} /></Form.Item>
              <Link to={kbLink('main')}>核对法定代表人及职务</Link> · <Link to={kbLink('certificates')}>上传同名身份证明</Link>
              <Form.Item name="legal_attachments" label={String(legal || '法人未录入') + ' · 法人身份证明正反面'} extra="从同名的已审核人员附件或身份证明中核对后选择"><Select mode="multiple" options={snapshot.attachments.filter(x => legalFiles.has(x.id)).map(x => ({value:x.id, label:x.filename}))} /></Form.Item>
              {mode === 'agent' && <>
              <Form.Item name="person_id" label="授权委托人（被授权人）" rules={[{ required: true, message: '请从企业人员库选择授权委托人' }]}
                extra={selectedAgent && tiers.has(selectedAgent.id) ? `该人员已任本包${tiers.get(selectedAgent.id)}，可同时担任授权委托人。` : '如需兼任项目负责人或其他主要人员，请在“本次项目团队”中选择同一人。'}>
                <Select showSearch optionFilterProp="label" placeholder="从企业人员库中选择" options={agentOptions}
                  notFoundContent={candidates.length ? '未找到匹配人员' : '请先在人员库新增并审核人员'}
                  onChange={value => {
                    const person = candidates.find(x => x.id === value)
                    form.setFieldValue('title', person?.position || '')
                    form.setFieldValue('identity_attachments', snapshot.attachments.filter(x => person?.attachments?.includes(x.id) && x.filename.includes('身份证')).map(x => x.id))
                  }} />
              </Form.Item>
              {personId && !selectedAgent && <Alert type="warning" message="此人员已不在已审核名单，请重新选择授权委托人。" />}
              <Form.Item name="identity_attachments" label="本次授权书附用的身份证明" extra="请核对材料内容并选择身份证正反面或要求的身份证明，系统自动装入商务文件。"><Select mode="multiple" options={snapshot.attachments.filter(x => selectedAgent?.attachments?.includes(x.id)).map(x => ({ value: x.id, label: x.filename }))} /></Form.Item>
              <Form.Item name="title" label="被授权人职务" rules={[{ required: true, whitespace: true }]}><Input /></Form.Item>
              {selectedAgent && <Card size="small" title="被授权人已有证明材料">{attachmentsFor(selectedAgent.attachments)}<br /><Link to={personLink(selectedAgent)}>补充或核对该人员的身份证及职务材料</Link></Card>}
              <Space wrap><Link to={kbLink('personnel')}>查看企业人员库</Link><Link to={personLink()}>新增企业人员</Link></Space></>}
            </>}
            {editor.kind === 'team' && <div className="preparation-team">
              <BidTeamFields snapshot={snapshot} members={members} personnel={personnel} onUpdateMembers={updateMembers}
                libraryLink={kbLink('personnel')} personLink={personLink} disabled={disabled || saving || stale} />
              {members.map((m, i) => {
                const person = candidates.find(x => x.id === m.person_id)
                return person ? <Card size="small" key={`${person.id}-${i}`} title={`${person.name} · ${m.role || '岗位未选'}`} extra={<Tag>{m.tier}</Tag>}>
                  <Typography.Paragraph>{person.education || '学历未录入'} · {person.major || '专业未录入'} · {person.title || '职务/职称未录入'}</Typography.Paragraph>
                  <Typography.Paragraph>毕业日期：{String(person.graduation_date || '未录入')}；相关工作年限：{person.relevant_experience_years == null ? '未录入' : `${person.relevant_experience_years}年`}；经历依据：{String(person.experience_source || '未录入')}</Typography.Paragraph>
                  <Typography.Paragraph>证明类型：{person.credentials.join('、') || '未录入'}；社保单位：{person.social_insurance_unit || '未录入'}；月份：{person.social_insurance_months?.join('、') || '未录入'}</Typography.Paragraph>
                  {attachmentsFor(person.attachments)}
                </Card> : null
              })}
            </div>}
            {editor.kind === 'performance' && <>
              <Alert type="info" showIcon message="这里填写历史业绩合同的签约日期，不是本次招标项目的日期。请以签署页或其他有效证明为依据，约略日期不要填成精确日期。" />
              <Form.Item name="id" label="具体历史业绩" rules={[{ required: true }]}><Select options={snapshot.profile.performances.map(x => ({ value: x.id, label: `${x.project}${x.signed_date ? `（${x.signed_date}）` : '（签约日期缺失）'}` }))} onChange={selectPerformance} /></Form.Item>
              {selectedPerformance && <Card size="small" title="现有材料与出处"><Typography.Paragraph>{selectedPerformance.source || '暂无文字出处'}</Typography.Paragraph>{attachmentsFor(selectedPerformance.attachments)}</Card>}
              <Form.Item name="signed_date" label="合同签约日期" rules={[{ required: true }]}><Input type="date" /></Form.Item>
              <Form.Item name="source" label="本次核对依据及页码" rules={[{ required: true }]}><Input.TextArea rows={3} placeholder="合同名称、第几页、签署日期记载；不得用发票开具日代替" /></Form.Item>
              {selectedPerformance && <Link to={`/kb/${encodeURIComponent(profile)}?tab=performances&item=${selectedPerformance.id}&returnTo=${encodeURIComponent(returnTo)}`}>补充该业绩附件</Link>}
            </>}

            {['system', 'other'].includes(editor.kind) && <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Alert type="info" showIcon message={snapshot.generation_stale ? '这些是旧文件问题，先更新标书再复核' : '先由 AI 重新查找原文、修复引用并起草内容'} description="系统不会替您确认人员投入或编造企业事实。更新后仍未解决的项目保留具体位置和说明。" />
              <Table size="small" rowKey={r => r.file + r.message} pagination={{ pageSize: 5 }} dataSource={snapshot.tasks.find(t => t.id === editor.kind)?.items ?? []} columns={[
                { title: '问题及位置', render: (_, r) => <><Typography.Paragraph>{r.message}</Typography.Paragraph><Typography.Text type="secondary">{r.file}</Typography.Text></> },
                { title: '处理方式', width: '40%', render: (_, r) => /原文|规范正文|招标编号|分标名称/.test(r.message) ? <><Typography.Paragraph>核对采购原件中的这一项；若原件已提供，重新解析后更新标书。</Typography.Paragraph><Link to={projectUrl(id, 'trm', { profile, pkgIndex })}>核对采购信息</Link></> : <Typography.Paragraph>{/引用|来源|数值/.test(r.message) ? '系统重新匹配原文和证据，修复可验证的引用；无法证实的值继续保留提示。' : /起草|响应|方案|模型/.test(r.message) ? 'AI 根据本包原文重新起草并检查；失败时在生成结果中显示原因。' : '系统重新查找已选企业资料并填充；仍无法确定的内容会保留原问题，请按此项名称核对具体资料。'}</Typography.Paragraph> },
              ]} />
              <Button type="primary" disabled={disabled} onClick={() => { setEditor(undefined); onRepair() }}>AI 更新标书并检查</Button>
              <Typography.Text type="secondary">本次更新整个采购包的商务、技术文件，不只重试单个章节。旧版本保留，完成后审阅新版本。</Typography.Text>
            </Space>}

          </Form>}

      </div>}
    </Drawer>
  </Card>
}
