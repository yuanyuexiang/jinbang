import { Link } from 'react-router-dom'
import { Alert, AutoComplete, Button, Checkbox, Collapse, Form, Input, Select, Space, Table, Tag, Typography } from 'antd'
import type { BidMember, Person, PreparationState } from '../api'
import { assignAgentAsOther, type BidPersonnel } from './preparationTasks'

export default function BidTeamFields({ snapshot, members, personnel, onUpdateMembers, libraryLink, personLink, disabled }: {
  snapshot: PreparationState; members: BidMember[]; personnel: BidPersonnel; disabled: boolean
  onUpdateMembers: (members: Partial<BidMember>[]) => void
  libraryLink: string; personLink: (person?: Person) => string
}) {
  const form = Form.useFormInstance()
  const { candidates, teamOptions, agent, names } = personnel
  const withAgent = assignAgentAsOther(members, agent)
  const selectedIds = new Set(members.map(m => m.person_id).filter(Boolean))
  const hasLead = members.some(m => m.tier === '项目负责人')
  const posts = [...new Set([...snapshot.roles.map(r => r.role), '项目负责人', '项目经理'])]
  const requiredCount = snapshot.roles.reduce((n, r) => n + r.count, 0)
  const summary = snapshot.team_summary
  return <div className="preparation-team">
    <Alert type="info" showIcon message="请选择 1 名项目负责人和至少 1 名其他主要人员。"
      description="从企业人员库选人，按采购原文填写拟任岗位。授权委托人可以兼任团队岗位，只有在这里选中才会列入技术文件。" />
    {!!snapshot.roles.length && <Table size="small" rowKey="role" pagination={false} dataSource={snapshot.roles} columns={[
      { title: '原文岗位', dataIndex: 'role' }, { title: '人数', dataIndex: 'count', width: 65 },
      { title: '岗位要求及出处', render: (_, row) => <>{row.requirement}<br /><Typography.Text type="secondary">{row.source}</Typography.Text></> },
    ]} />}
    {!!snapshot.team_requirements.length && <Collapse items={[{ key: 'req', label: '查看人员要求原文', children: snapshot.team_requirements.map(x => <Typography.Paragraph key={x.id}>{x.text}</Typography.Paragraph>) }]} />}
    {summary?.headers.length ? <>
      <Typography.Paragraph>{summary.original ? '本包汇总表列' : '未识别到原表，以下为备用汇总表参考列'}：{summary.headers.join('、')}</Typography.Paragraph>
      {!!summary.custom.length && <Alert type="warning" showIcon message={`特有列：${summary.custom.join('、')}`}
        description="请在人员库的“汇总表扩展字段”按上述表头逐人填写，已填写的值会自动带入。" />}
    </> : null}
    <Typography.Paragraph>已选 {selectedIds.size} 人 · <Link to={libraryLink}>企业人员库</Link>可选 {candidates.length} 人。{requiredCount ? `原岗位表要求 ${requiredCount} 人。` : '未识别到岗位人数，请核对原件。'}</Typography.Paragraph>
    {agent && withAgent && <Space wrap style={{ marginBottom: 12 }}>
      本包授权委托人：{names.get(agent.id)}
      <Button disabled={disabled} onClick={() => onUpdateMembers(withAgent)}>兼任其他主要人员</Button>
    </Space>}
    <Form.List name="members">{(fields, { add, remove }) => <>
      {fields.map(({ key, name }) => {
        const current = members[name]
        const person = candidates.find(x => x.id === current?.person_id)
        const lead = current?.tier === '项目负责人'
        const missing = person && summary?.missing[person.id]
        return <div key={key} className="preparation-member">
          <Form.Item name={[name, 'tier']} label="本包角色" rules={[{ required: true }]}>
            <Select options={[{ value: '项目负责人', disabled: hasLead && !lead }, { value: '其他主要人员' }]}
              onChange={tier => {
                if (tier === '其他主要人员' && ['项目负责人', '项目经理'].includes(current?.role)) {
                  form.setFieldValue(['members', name, 'role'], '')
                }
              }} />
          </Form.Item>
          <Form.Item name={[name, 'person_id']} label="企业人员库" rules={[{ required: true, message: '请选择已审核人员' }]}>
            <Select showSearch optionFilterProp="label" optionLabelProp="short" popupMatchSelectWidth={320}
              placeholder="搜索姓名、部门或专业" notFoundContent={candidates.length ? '未找到匹配人员' : '请先在人员库新增并审核人员'}
              onChange={() => form.setFieldValue(['members', name, 'available'], undefined)}
              options={teamOptions.map(o => ({ ...o, disabled: o.value !== current?.person_id && selectedIds.has(o.value) }))} />
          </Form.Item>
          <Form.Item name={[name, 'role']} label="拟任岗位" rules={[{ required: true, whitespace: true, message: '请填写拟任岗位' }]}>
            <AutoComplete maxLength={200} placeholder="选择或输入原文岗位" options={posts.filter(post => lead || !['项目负责人', '项目经理'].includes(post)).map(value => ({ value }))} />
          </Form.Item>
          <Form.Item name={[name, 'available']} label="本包可投入" rules={[{ required: true, message: '请确认可投入情况' }]}>
            <Select placeholder="请选择" options={[{ value: true, label: '确认可以参加' }, { value: false, label: '暂时不能参加' }]} />
          </Form.Item>
          <div className="preparation-member-details">
            <Form.Item name={[name, 'duties']} label="本包职责分工" extra={summary?.assignments?.duties && `原表列：${summary.assignments.duties}`}><Input maxLength={1000} placeholder="汇总表要求时填写" /></Form.Item>
            <Form.Item name={[name, 'period']} label="拟投入时间" extra={summary?.assignments?.period && `原表列：${summary.assignments.period}`}><Input maxLength={200} placeholder="按采购要求填写" /></Form.Item>
          </div>
          <div className="preparation-member-actions">
            <Space wrap size={[8, 4]}>
              {person && <>
                {person.id === agent?.id && <Tag color="blue">兼任授权委托人</Tag>}
                <Typography.Text type="secondary">{[person.department, person.position, person.title, person.major, person.education, person.qualification_name].filter(Boolean).join(' · ')}</Typography.Text>
                <Link to={personLink(person)}>核对档案与证明</Link>
              </>}
              {current?.person_id && !person && <Typography.Text type="danger">此人员已不在已审核名单，请重选</Typography.Text>}
            </Space>
            <Button type="link" danger onClick={() => remove(name)}>移除</Button>
          </div>
          {!!missing?.length && <Typography.Text type="warning" style={{ gridColumn: '1 / -1' }}>人员库尚缺：{missing.join('、')}</Typography.Text>}
        </div>
      })}
      <div className="preparation-team-actions">
        {!hasLead && <Button type="dashed" disabled={!candidates.length} onClick={() => add({ tier: '项目负责人', role: '项目负责人' }, 0)}>＋ 选择项目负责人</Button>}
        <Button type="dashed" disabled={fields.length >= candidates.length} onClick={() => add({ tier: '其他主要人员' })}>＋ 添加其他主要人员</Button>
        <Link to={personLink()}>新增企业人员</Link>
      </div>
    </>}</Form.List>
    <Form.Item name="arrival_commitment" valuePropName="checked"><Checkbox disabled={disabled || !members.length || members.some(x => x.available !== true)}>确认所选人员的本包到岗安排，允许据此起草到岗承诺（仍需按采购要求签章）</Checkbox></Form.Item>
  </div>
}
