import { useState } from 'react'
import { Button, Empty, Pagination, Tooltip } from 'antd'
import { ArrowDownOutlined, ArrowUpOutlined, HolderOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth'
import { projectStageLabel } from '../uiLabels'
import { lanes, moveCard, type DashboardRow } from './model'
import { Assignee, PackageList, ProjectActions } from './ProjectActions'

export function Deadline({ row }: {row: DashboardRow}) {
  return <div className="jb-deadline">
    <span>{row.project.deadline || '未录入'}</span>
    {!row.project.outcome && <small className={`jb-${row.deadline.tone}`}>{row.deadline.label}</small>}
  </div>
}

function Name({ row }: {row: DashboardRow}) {
  const [more, setMore] = useState(false)
  const p = row.project
  return <div className="jb-row-name">
    <Link to={row.url} title={row.title}>{row.title}</Link>
    <div>{p.batch_no || '批次待核对'}
      {row.packages.length > 1
        ? <button onClick={() => setMore(true)}>共 {p.packages} 包 ›</button>
        : <span>{p.pkg_nos.length > 1 ? `共 ${p.pkg_nos.length} 包` : p.pkg_nos[0]}</span>}
    </div>
    {more && <PackageList row={row} close={() => setMore(false)} />}
  </div>
}

function Status({ row }: {row: DashboardRow}) {
  const p = row.project
  const reason = [row.target?.label, row.reason].filter(Boolean).join(' · ')
  const active = !p.outcome
  return <div className="jb-row-status">
    <Tooltip title={`历史进度 · ${projectStageLabel(p.stage) || p.stage_cn || '尚无记录'}`}>
      <span className={`jb-status is-${row.risk ? 'risk' : lanes.indexOf(row.lane)}`}>
        {active ? row.risk ? '需处理' : row.lane : p.outcome_cn}
      </span>
    </Tooltip>
    <small title={reason}>{active ? reason : `历史进度 · ${projectStageLabel(p.stage) || p.stage_cn}`}</small>
  </div>
}

export function ProjectList({ rows }: {rows: DashboardRow[]}) {
  const [page, setPage] = useState(1)
  const size = 15
  const current = Math.min(page, Math.ceil(rows.length / size))
  return <>
    <table className="jb-table">
      <thead><tr><th>投标项目 / 采购包</th><th>投标截止</th><th>当前状态</th><th>负责人</th><th>下一步</th></tr></thead>
      <tbody>{rows.slice((current - 1) * size, current * size).map(row =>
        <tr key={row.project.id}>
          <td><Name row={row} /></td><td><Deadline row={row} /></td><td><Status row={row} /></td>
          <td><Assignee project={row.project} /></td><td><ProjectActions row={row} /></td>
        </tr>)}</tbody>
    </table>
    <Pagination size="small" hideOnSinglePage showSizeChanger={false} current={current}
      pageSize={size} total={rows.length} onChange={setPage} />
  </>
}

function BoardLane({ title, rows }: { title: string; rows: DashboardRow[] }) {
  const user = useAuth(s => s.user?.id)
  const key = `jinbang.board.${user}.${title}`
  const [order, setOrder] = useState<string[]>(() => {
    try {
      const value = JSON.parse(localStorage.getItem(key) || '[]')
      return Array.isArray(value) ? value.filter(id => typeof id === 'string') : []
    } catch { return [] }
  })
  const [drag, setDrag] = useState('')
  const [over, setOver] = useState('')
  const ranked = new Map(order.map((id, i) => [id, i]))
  const sorted = [...rows].sort((a, b) =>
    (ranked.get(a.project.id) ?? Infinity) - (ranked.get(b.project.id) ?? Infinity))
  const ids = sorted.map(r => r.project.id)
  const save = (next: string[]) => {
    setOrder(next)
    try { localStorage.setItem(key, JSON.stringify(next)) } catch { /* 当前页面内仍然生效 */ }
  }
  const move = (from: string, to: string) => {
    // 只重排筛选可见的卡片，保留其他项目的个人次序。
    const next = moveCard(ids, from, to)
    const all = [...new Set([...order, ...ids])]
    let i = 0
    save(all.map(id => ids.includes(id) ? next[i++] : id))
  }
  return <section className="jb-column">
    <div><strong>{title}</strong><span>{rows.length}</span>
      {!!order.length && <Button type="link" size="small" onClick={() => save([])}>恢复默认</Button>}
    </div>
    {!rows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无项目" />}
    {sorted.map((row, index) => {
      const id = row.project.id
      const movable = rows.length > 1 && !row.project.outcome
      return <article key={id} className={over === id ? 'is-over' : ''}
        onDragOver={e => { if (drag && drag !== id) { e.preventDefault(); setOver(id) } }}
        onDrop={e => { if (drag) { e.preventDefault(); move(drag, id); setDrag(''); setOver('') } }}>
        {movable && <div className="jb-move">
          <span draggable title="拖动调整本列个人顺序"
            onDragStart={e => { e.dataTransfer.setData('text/plain', id); setDrag(id) }}
            onDragEnd={() => { setDrag(''); setOver('') }}><HolderOutlined /> 排序</span>
          <Button type="text" size="small" icon={<ArrowUpOutlined />} aria-label="上移" disabled={!index}
            onClick={() => move(id, ids[index - 1])} />
          <Button type="text" size="small" icon={<ArrowDownOutlined />} aria-label="下移" disabled={index === ids.length - 1}
            onClick={() => move(id, ids[index + 1])} />
        </div>}
        <Name row={row} />
        <Deadline row={row} />
        <Status row={row} />
        <footer><Assignee project={row.project} /><ProjectActions row={row} /></footer>
      </article>
    })}
  </section>
}

export function Board({ rows }: { rows: DashboardRow[] }) {
  const stages = lanes.filter((lane, i) => (i < 4 && rows.some(r => !r.project.outcome)) || rows.some(r => r.lane === lane))
  return <>
    <div className="jb-board-caption">按项目最需处理的采购包分列。列内排序仅对你在本机生效，办理状态由实际操作更新。</div>
    <div className="jb-board">{stages.map(lane => <BoardLane title={lane} key={lane}
      rows={rows.filter(r => r.lane === lane)} />)}</div>
  </>
}
