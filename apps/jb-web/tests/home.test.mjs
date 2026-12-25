import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/dashboard/home.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
})
const { homeTarget, isWorkspaceIndex, overviewMine } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)

test('普通登录和非项目查询统一进入投标总览', () => {
  assert.equal(homeTarget(''), '/dashboard')
  assert.equal(homeTarget('?source=link'), '/dashboard?source=link')
})

test('旧版项目入口保留筛选、看板、分组和上传参数', () => {
  for (const query of ['?filter=risk', '?owner=me', '?scope=all', '?view=board', '?new=1',
    '?group=unassigned', '?scope=active&owner=me&view=board&filter=due&extra=%26%3D']) {
    assert.equal(homeTarget(query), '/projects' + query)
  }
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
