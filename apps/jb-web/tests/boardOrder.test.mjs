import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/dashboard/boardOrder.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { mergeLaneOrder, previewOffsets } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

test('首次在筛选内排序保留其他项目的位置，已有个人顺序同样保留', () => {
  const all = Object.freeze(['a', 'b', 'c', 'd'])
  assert.deepEqual(mergeLaneOrder([], all, ['d', 'b']), ['a', 'd', 'c', 'b'])
  assert.deepEqual(mergeLaneOrder(['c', 'b', 'a'], all, ['d', 'b']), ['c', 'd', 'a', 'b'])
  assert.deepEqual(mergeLaneOrder(['b', 'b'], all, ['d', 'b']), ['d', 'a', 'c', 'b'])
  // 筛选可能使同一项目改用次要采购包，临时出现在另一列。
  assert.deepEqual(mergeLaneOrder([], all, ['e', 'b']), ['a', 'e', 'c', 'd', 'b'])
})

test('不同高度的卡片按实际尺寸上下让位，原地拖放和失效目标不产生位移', () => {
  const sizes = Object.freeze([100, 120, 90, 135])
  assert.deepEqual(previewOffsets(sizes, 1, 3), [0, 225, -120, -120])
  assert.deepEqual(previewOffsets(sizes, 2, 0), [90, 90, -220, 0])
  for (const [from, to] of [[2, 2], [1, 4], [-1, 2]]) {
    assert.deepEqual(previewOffsets(sizes, from, to), [0, 0, 0, 0])
  }
})
