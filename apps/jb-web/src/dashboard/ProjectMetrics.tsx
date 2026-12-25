import { ClockCircleOutlined, FileTextOutlined, ReloadOutlined, UserSwitchOutlined, WarningOutlined } from '@ant-design/icons'
import { filterRows, type DashboardRow, type Metric } from './model'

export const metrics = [
  { key: 'total', title: '在投项目', icon: FileTextOutlined, hint: '包括已递交、待结果的项目。' },
  { key: 'due', title: '7 天内截止', icon: ClockCircleOutlined, hint: '未来 168 小时内截止且尚未递交的项目。' },
  { key: 'risk', title: '存在风险', icon: WarningOutlined, hint: '解析失败，或至少一个包存在采购信息、文件或审查阻断。' },
  { key: 'human', title: '待人工确认', icon: UserSwitchOutlined, hint: '采购信息、拟实施响应等需要人工核对或重新确认。' },
  { key: 'regenerate', title: '待重新生成', icon: ReloadOutlined, hint: '至少一个包的生成依据或文件已变化，需要更新标书。' },
] as const

export default function ProjectMetrics({ rows, checking, onSelect }: {
  rows: DashboardRow[]; checking: boolean; onSelect: (metric: Metric) => void
}) {
  return <div className="jb-stats" role="group" aria-label="按指标查看投标项目">
    {metrics.map(({ key, title, hint, icon: Icon }) => {
      const pending = checking && key !== 'total' && key !== 'due'
      return <button type="button" key={key} title={hint} className={`jb-stat-${key}`}
        disabled={pending} onClick={() => onSelect(key)}>
        <span><Icon /></span>
        <div>{title}<strong>{pending ? '—' : filterRows(rows, key).length}</strong></div>
      </button>
    })}
  </div>
}
