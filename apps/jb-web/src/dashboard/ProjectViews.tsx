import { useRef, useState, type DragEvent } from 'react'
import { Button, Pagination, Progress, Tooltip, message } from 'antd'
import { ArrowDownOutlined, ArrowUpOutlined, HolderOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth'
import { documentTaskAction, documentTaskPercent, documentTaskUrl } from '../documentTaskModel'
import { useDocumentTasks } from '../documentTasks'
import { taskActive } from '../projectNavigation'
import { projectStageLabel, taskMessageLabel } from '../uiLabels'
import { generationStatus, lanes, moveCard, rowStatus, type DashboardRow } from './model'
import { Assignee, PackageList, ProjectActions } from './ProjectActions'
import { mergeLaneOrder, previewOffsets } from './boardOrder'
import { projectPage, projectPageSizes } from './projectPagination'
import './Board.css'
import './ProjectList.css'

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
  const { markRead, error } = useDocumentTasks()
  const task = row.documentTask
  const context = [task?.package_label, task?.profile].filter(Boolean).join(' · ')
  if (task && taskActive(task.status)) {
    const stage = error ? '正在重新连接，显示上次进度' : taskMessageLabel(task.message)
    const description = [context, stage].filter(Boolean).join(' · ')
    return <div className="jb-row-status">
      <Link to={documentTaskUrl(task)} className="jb-status is-1" title={description}>
        {generationStatus(task)}
      </Link>
      <small title={description}>
        <Progress className="jb-row-progress" percent={documentTaskPercent(task)} showInfo={false}
          size="small" status={error ? 'normal' : 'active'} aria-label="草稿生成进度" />
        {error ? stage : description}
      </small>
    </div>
  }
  const p = row.project
  const reason = [row.target?.label, row.reason].filter(Boolean).join(' · ')
  const active = !p.outcome
  return <div className="jb-row-status">
    <Tooltip title={`历史进度 · ${projectStageLabel(p.stage) || p.stage_cn || '尚无记录'}`}>
      <span className={`jb-status is-${row.risk ? 'risk' : lanes.indexOf(row.lane)}`}>
        {rowStatus(row)}
      </span>
    </Tooltip>
    <small title={reason}>{active ? reason : `历史进度 · ${projectStageLabel(p.stage) || p.stage_cn}`}
      {task && <Link to={documentTaskUrl(task)} className="jb-row-result" data-status={task.status}
        onClick={() => markRead([task.id])} title={context}>
        <span>{generationStatus(task)}</span> {documentTaskAction(task)}{context && ' · ' + context}
      </Link>}
    </small>
  </div>
}

export function ProjectList({ rows, page, pageSize, onPage }: {
  rows: DashboardRow[]; page: number; pageSize: number
  onPage: (page: number, pageSize: number) => void
}) {
  const table = useRef<HTMLTableElement>(null)
  const { current, items } = projectPage(rows, page, pageSize)
  const changePage = (next: number, nextSize: number) => {
    if (current === next && pageSize === nextSize) return
    onPage(nextSize === pageSize ? next : 1, nextSize)
    // 只在手动翻页时回到表头，保留从项目详情返回时的滚动位置。
    requestAnimationFrame(() => {
      const list = table.current
      if (list && list.getBoundingClientRect().top < 0) list.scrollIntoView({ block: 'start' })
    })
  }
  return <>
    <table ref={table} className="jb-table">
      <thead><tr><th>投标项目 / 采购包</th><th>投标截止</th><th>当前状态</th><th>内部经办人</th><th>下一步</th></tr></thead>
      <tbody>{items.map(row =>
        <tr key={row.project.id}>
          <td><Name row={row} /></td><td><Deadline row={row} /></td><td><Status row={row} /></td>
          <td><Assignee project={row.project} /></td><td><ProjectActions row={row} /></td>
        </tr>)}</tbody>
    </table>
    <Pagination className="jb-project-pager" aria-label="投标项目分页" responsive showLessItems
      current={current} pageSize={pageSize} total={rows.length} showTotal={total => `共 ${total} 项`}
      showSizeChanger pageSizeOptions={projectPageSizes} onChange={changePage} />
  </>
}

type Drag = { ids: string[]; heights: number[]; from: number; to: number }

function BoardLane({ title, rows, allIds, storageKey }: {
  title: DashboardRow['lane']; rows: DashboardRow[]; allIds: string[]; storageKey: string
}) {
  const [order, setOrder] = useState<string[]>(() => {
    try {
      const value = JSON.parse(localStorage.getItem(storageKey) || '[]')
      return Array.isArray(value) ? value.filter(id => typeof id === 'string') : []
    } catch { return [] }
  })
  const [drag, setDrag] = useState<Drag | null>(null)
  const cards = useRef<HTMLDivElement>(null)
  const ranked = new Map(order.map((id, i) => [id, i]))
  const sorted = [...rows].sort((a, b) =>
    (ranked.get(a.project.id) ?? Infinity) - (ranked.get(b.project.id) ?? Infinity))
  const ids = sorted.map(r => r.project.id)
  // 工作流刷新可能导致卡片换列。只允许按开始拖动时的同一组卡片落位。
  const preview = drag && drag.ids.length === ids.length && drag.ids.every((id, i) => ids[i] === id)
    ? drag : null
  const offsets = preview && previewOffsets(preview.heights, preview.from, preview.to)

  function save(next: string[], feedback: string) {
    setOrder(next)
    try {
      localStorage.setItem(storageKey, JSON.stringify(next))
    } catch {
      message.warning({ key: 'board-order', content: '无法保存到本机，排序仅本次有效' })
      return
    }
    message.success({ key: 'board-order', content: feedback, duration: 1.6 })
  }
  function move(from: number, to: number) {
    if (from === to || !ids[from] || !ids[to]) return
    const next = moveCard(ids, ids[from], ids[to])
    save(mergeLaneOrder(order, allIds, next), `已移至「${title}」第 ${to + 1} 位`)
  }
  function startDrag(e: DragEvent, from: number) {
    const slots = Array.from(cards.current?.children ?? [])
    const card = slots[from]?.firstElementChild
    if (!card) return e.preventDefault()
    const rect = card.getBoundingClientRect()
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('application/x-jinbang-order', 'move')
    e.dataTransfer.setDragImage(card, e.clientX - rect.left, e.clientY - rect.top)
    setDrag({ ids, from, to: from, heights: slots.map(slot => slot.getBoundingClientRect().height) })
  }

  return <section className="jb-column" aria-label={title}>
    <div className="jb-column-title">
      <strong className={`jb-status is-${lanes.indexOf(title)}`}>{title}</strong><span>{rows.length}</span>
      {!!order.length && <Button type="link" size="small"
        onClick={() => save([], `已恢复「${title}」默认顺序`)}>恢复默认</Button>}
    </div>
    {!rows.length && <p className="jb-column-empty">暂无项目</p>}
    <div ref={cards} className={preview ? 'jb-cards is-sorting' : 'jb-cards'}
      onDragLeave={e => {
        if (preview && !(e.relatedTarget instanceof Node && e.currentTarget.contains(e.relatedTarget))) {
          setDrag({ ...preview, to: preview.from })
        }
      }}>
      {sorted.map((row, index) => {
        const movable = rows.length > 1 && !row.project.outcome
        function nudge(delta: number, button: HTMLButtonElement) {
          if (!ids[index + delta]) return
          move(index, index + delta)
          // 移动 DOM 节点后继续在原按钮上接收键盘操作。
          requestAnimationFrame(() => {
            button.focus({ preventScroll: true })
            button.closest('article')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
          })
        }
        return <div key={row.project.id} className="jb-card-slot"
          onDragOver={e => {
            if (!preview) return
            e.preventDefault()
            e.dataTransfer.dropEffect = 'move'
            if (index !== preview.to) setDrag({ ...preview, to: index })
          }}
          onDrop={e => {
            if (!preview) return
            e.preventDefault()
            setDrag(null)
            move(preview.from, index)
          }}>
          <article aria-label={row.title}
            data-position={preview?.from === index && preview.to !== index ? `放到第 ${preview.to + 1} 位` : undefined}
            style={offsets ? { transform: `translateY(${offsets[index]}px)` } : undefined}>
            <Name row={row} />
            <Deadline row={row} />
            <Status row={row} />
            {movable && <div className="jb-move">
              <span draggable title="拖动调整本列个人顺序" aria-hidden="true"
                onDragStart={e => startDrag(e, index)}
                onDragEnd={() => setDrag(null)}><HolderOutlined /></span>
              {[-1, 1].map(delta => {
                const label = delta < 0 ? '上移' : '下移'
                return <button type="button" key={delta} aria-label={label} aria-disabled={!ids[index + delta]}
                  title={`${label}（也可按 ↑ 或 ↓）`}
                  onClick={e => nudge(delta, e.currentTarget)}
                  onKeyDown={e => {
                    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
                    e.preventDefault()
                    nudge(e.key === 'ArrowUp' ? -1 : 1, e.currentTarget)
                  }}>{delta < 0 ? <ArrowUpOutlined /> : <ArrowDownOutlined />}</button>
              })}
            </div>}
            <footer><Assignee project={row.project} /><ProjectActions row={row} /></footer>
          </article>
        </div>
      })}
    </div>
  </section>
}

export function Board({ rows, allRows = rows }: { rows: DashboardRow[]; allRows?: DashboardRow[] }) {
  const user = useAuth(s => s.user?.id)
  const active = rows.some(r => !r.project.outcome)
  const stages = lanes.filter((lane, i) => (i < 4 && active) || rows.some(r => r.lane === lane))
  return <>
    {active && <div className="jb-board-caption">
      按优先处理的采购包分列。<span>拖动手柄或</span>用上下箭头调整本机列内顺序，办理状态随实际操作更新。
    </div>}
    <div className="jb-board" role="region" aria-label="项目看板" tabIndex={0}>
      {stages.map(lane => {
        const storageKey = `jinbang.board.${user}.${lane}`
        return <BoardLane title={lane} key={storageKey} storageKey={storageKey}
          rows={rows.filter(r => r.lane === lane)}
          allIds={allRows.filter(r => r.lane === lane).map(r => r.project.id)} />
      })}
    </div>
  </>
}
