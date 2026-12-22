// 仅在 SparkSeed 自带的 Node 运行时中加载已安装的 Skill 提供方。无 Agent 会话。
import { pathToFileURL } from 'node:url'
import { resolve, join } from 'node:path'
import { readFileSync } from 'node:fs'
import { strict as assert } from 'node:assert'
const { FileSystemSkillProvider } = await import(pathToFileURL(
  'D:/sparkseed/resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-skill-filesystem/lib/index.js').href)
const [workspace, ...dirs] = process.argv.slice(2)
const controller = new AbortController()
const provider = new FileSystemSkillProvider({get:()=>undefined,logger:{warn:msg=>console.error(msg)}},
  {invalidate:()=>{},signal:controller.signal},{includeDefaultRoots:false,customSkillDirs:dirs,watch:false})
try {
  const roots = await provider.roots(workspace)
  assert.deepEqual(roots.map(r=>resolve(r.path)),dirs.map(d=>resolve(d)))
  const list = await provider.list({cwd:workspace})
  assert(Array.isArray(list) && list.length === 39, 'incomplete skill discovery')
  const found = list.filter(x=>x.name==='lvyue-ticket-settlement')
  assert.equal(found.length,1)
  const skill = await provider.get(found[0], {cwd:workspace})
  const path = join(dirs[1],'lvyue-ticket-settlement.md')
  assert.equal(resolve(skill.path),resolve(path))
  const content = readFileSync(path,'utf8')
  assert(content.includes(skill.content))
  console.log(JSON.stringify({count:list.length,roots:roots.length,
    before:skill.content.split('客户的保证金回款最长时效为T+5工作日').length-1,
    after:skill.content.split('客户的保证金回款最长时效为T+30工作日').length-1}))
} finally { await provider.dispose() }
