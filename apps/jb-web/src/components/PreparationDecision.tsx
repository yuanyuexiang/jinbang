import { Button, Space } from 'antd'
import { GenResult, PreparationState, WorkflowState } from '../api'
import type { preparationAction } from '../projectNavigation'
import { purchaseWarningLabel } from '../uiLabels'
import { versionLabel } from './ReviewPanel'

interface Props {
  flow: WorkflowState
  preparation: PreparationState
  action: ReturnType<typeof preparationAction>
  gen?: GenResult
  disabled: boolean
  dirty: boolean
  materialsDirty: boolean
  onPrepare: (task?: string) => void
  onMaterials: () => void
  onProcurement: () => void
  onReview: () => void
  onDraft: () => void
  onGenerate: () => void
}

export default function PreparationDecision({ flow, preparation, action, gen, disabled, dirty, materialsDirty,
  onPrepare, onMaterials, onProcurement, onReview, onDraft, onGenerate }: Props) {
  const { readiness } = preparation
  const checkTrm = action.kind === 'procurement'
  const chooseMaterials = action.kind === 'materials' || materialsDirty
  const generate = action.kind === 'generate'
  const target = action.kind === 'confirm' ? action.target : undefined
  const title = dirty ? '请先保存本次修改' : checkTrm ? '请先核对采购信息' : chooseMaterials ? '请重新核对本包选材'
    : generate ? gen && flow.stale ? '资料已变化，请更新标书' : '本包可生成商务和技术文件'
    : readiness.confirmations.length ? `生成前还有 ${readiness.confirmations.length} 项待确认` : '请核对准备清单'
  const blockers = [...new Set([...readiness.blockers, ...(flow.preflight ?? []).filter(i => i.blocking).map(i => i.message)])]
  const note = dirty ? '生成只会使用已保存的资料。' : checkTrm || chooseMaterials
    ? blockers[0] ? purchaseWarningLabel(blockers[0]) : '确认采购信息后，才能生成本包文件。'
    : generate ? '生成后进入检查。正式导出还需通过本版文件检查。'
    : readiness.confirmations.map(item => item.title).join('、')
  const label = chooseMaterials ? '查看本包选材' : checkTrm ? '核对采购信息' : generate
    ? gen ? '更新标书' : '生成标书' : target ? `处理「${target.title}」` : '查看准备清单'
  return <section className="bid-next" data-tone={dirty || checkTrm || chooseMaterials || (gen && flow.stale) ? 'warning' : 'info'}>
    <div className="bid-decision">
      <div>
        <h2 aria-live="polite">{title}</h2>
        {note && <div>{note}</div>}
        {gen && <div className="bid-version">{versionLabel(gen)}{flow.stale && ' · 已失效'}</div>}
      </div>
      <Space wrap>
        {gen && <Button disabled={disabled} onClick={onReview}>查看已有文件</Button>}
        {!dirty && !generate && !checkTrm && !chooseMaterials && !readiness.staffing_required && <Button disabled={disabled} onClick={onDraft}>先生成待完善草稿</Button>}
        {(!dirty || materialsDirty) && <Button type="primary" disabled={disabled}
          onClick={chooseMaterials ? onMaterials : checkTrm ? onProcurement : generate ? onGenerate : () => onPrepare(target?.task)}>
          {label}
        </Button>}
      </Space>
    </div>
    {blockers.length > 1 && <details className="bid-reasons">
      <summary>另有 {blockers.length - 1} 项需处理</summary>
      <ul>{blockers.slice(1).map(item => <li key={item}>{purchaseWarningLabel(item)}</li>)}</ul>
    </details>}
  </section>
}
