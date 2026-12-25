import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/dashboard/home.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { preferredHome, saveHome, homeTarget, isWorkspaceIndex, overviewMine } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

function storage(t, value) {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value })
  t.after(() => {
    if (descriptor) Object.defineProperty(globalThis, 'localStorage', descriptor)
    else delete globalThis.localStorage
  })
}

test('首页偏好按账号隔离，缺省和异常值均回到投标总览', t => {
  const values = new Map()
  storage(t, { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) })
  assert.equal(homeTarget('a', ''), '/dashboard')
  assert.equal(saveHome('a', '/projects'), true)
  assert.equal(homeTarget('a', ''), '/projects')
  assert.equal(homeTarget('b', ''), '/dashboard')
  assert.equal(saveHome('b', '/users'), false)
  assert.equal(saveHome('', '/projects'), false)
  assert.equal(values.size, 1)
  values.set(values.keys().next().value, '//other.example')
  assert.equal(preferredHome('a'), '/dashboard')
  assert.equal(saveHome('a', '/dashboard'), true)
  assert.equal(homeTarget('a', ''), '/dashboard')
})

test('遇到存储权限或容量错误时，浏览和旧列表链接仍然可用', t => {
  const fail = () => { throw new Error('storage unavailable') }
  storage(t, { getItem: fail, setItem: fail })
  assert.equal(saveHome('a', '/projects'), false)
  assert.equal(homeTarget('a', ''), '/dashboard')
  for (const query of ['?filter=risk', '?owner=me', '?scope=all', '?view=board', '?new=1',
    '?scope=active&owner=me&view=board&filter=due&extra=%26%3D']) {
    assert.equal(homeTarget('a', query), '/projects' + query)
  }
  assert.equal(homeTarget('a', '?source=link'), '/dashboard?source=link')
})

test('只有总览和项目列表常驻订阅，按角色提供可切换的总览初始视角', () => {
  for (const path of ['/dashboard', '/projects', '/projects/', '/dashboard/']) {
    assert.equal(isWorkspaceIndex(path), true)
  }
  for (const path of ['/', '/projects/one/workbench', '/kb', '/users', '/settings', '/projects-old']) {
    assert.equal(isWorkspaceIndex(path), false)
  }
  assert.equal(overviewMine(null, 'admin'), false)
  assert.equal(overviewMine(null, 'member'), true)
  assert.equal(overviewMine('all', 'member'), false)
  assert.equal(overviewMine('me', 'admin'), true)
  assert.equal(overviewMine('other', 'member'), true)
})
