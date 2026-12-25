import { useCallback, useEffect, useRef, useState } from 'react'
import { useBeforeUnload, useBlocker } from 'react-router-dom'
import { Modal } from 'antd'
import { projectView } from '../projectNavigation'

/** 步骤、包和企业都编码在 URL 中。处理任务链接、关闭已保存的抽屉不应触发离开提示。 */
export function useWorkbenchEdits() {
  const [preparationDirty, setPreparationDirty] = useState(false)
  const [materialsDirty, setMaterialsDirty] = useState(false)
  // 保存在同一事件内关闭抽屉时，路由判断需要同步读到最新状态。
  const requirementDirty = useRef(false)
  const setRequirementDirty = useCallback((dirty: boolean) => { requirementDirty.current = dirty }, [])
  const dirty = preparationDirty || materialsDirty
  const blocker = useBlocker(({ currentLocation, nextLocation }) => {
    if (!dirty && !requirementDirty.current) return false
    const from = new URLSearchParams(currentLocation.search)
    const to = new URLSearchParams(nextLocation.search)
    return currentLocation.pathname !== nextLocation.pathname
      || ['profile', 'pkg'].some(key => from.get(key) !== to.get(key))
      || projectView(from.get('view')) !== projectView(to.get('view'))
      || (requirementDirty.current && from.get('requirement') !== to.get('requirement'))
      || (preparationDirty && from.get('task') !== to.get('task'))
  })
  useBeforeUnload(useCallback((e) => {
    if (dirty || requirementDirty.current) { e.preventDefault(); e.returnValue = true }
  }, [dirty]))
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    const dialog = Modal.confirm({
      title: '还有修改未保存',
      content: '离开后，本次未保存的修改将丢失。已保存的资料将保留。',
      okText: '放弃修改并离开', cancelText: '继续编辑', okButtonProps: { danger: true }, autoFocusButton: 'cancel',
      onOk: () => blocker.proceed(), onCancel: () => blocker.reset(),
    })
    return () => dialog.destroy()
  }, [blocker])
  return { dirty, materialsDirty, setPreparationDirty, setMaterialsDirty, setRequirementDirty }
}
