import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/dashboard/projectPagination.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { projectPage, projectPageSizes } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

test('14 个项目默认显示 10 个，第二页保留剩余 4 个，原顺序和总数不变', () => {
  const rows = Object.freeze(Array.from({ length: 14 }, (_, i) => i + 1))
  const [size] = projectPageSizes
  const first = projectPage(rows, 1, size)
  const second = projectPage(rows, 2, size)
  assert.equal(first.items.length, 10)
  assert.deepEqual(second, { current: 2, items: [11, 12, 13, 14] })
  assert.deepEqual([...first.items, ...second.items], rows)
})

test('记录减少后退到最后一个有效页，空列表和越界页码从第一页开始', () => {
  assert.deepEqual(projectPageSizes, [10, 20, 50])
  for (const size of projectPageSizes) {
    const rows = Array.from({ length: 2 * size }, (_, i) => i)
    assert.deepEqual(projectPage(rows, 3, size), { current: 2, items: rows.slice(size) })
    assert.deepEqual(projectPage(rows, 0, size), { current: 1, items: rows.slice(0, size) })
    assert.deepEqual(projectPage([], 2, size), { current: 1, items: [] })
  }
})
