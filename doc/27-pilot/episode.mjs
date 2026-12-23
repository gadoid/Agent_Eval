// M5 专用桥接。准备阶段只生成副本与 overlay。send 只使用已核验的副本。
import { strict as assert } from 'node:assert'
import { readFile, writeFile } from 'node:fs/promises'
import { basename, dirname, join, resolve } from 'node:path'
import { DshAdapter } from '../../runner/lib/adapters/dsh-cli.js'
import { materializeSkills } from '../../runner/lib/materialize.js'
import { hashTree, inventoryStale, loadInventory } from '../../runner/lib/snapshot.js'
import { loadProfile } from '../../runner/lib/profile.js'
import { runEpisode } from '../../runner/lib/episode-runner.js'
import { natural } from '../../runner/lib/interventions/index.js'

const [action, dir] = process.argv.slice(2)
const spec = JSON.parse(await readFile(join(dir,'spec.json'),'utf8'))
const {profile} = await loadProfile(resolve('runner/profile.sparkseed-rc5.yaml'))
assert.equal(profile.dsh.bin, spec.bin)
assert.equal(profile.dsh.auth, 'sparkseed-account')
profile.model = spec.model
profile.reasoning_effort = spec.effort
assert.equal(profile.skills_mode,'isolated')
assert.equal(profile.dsh.profile,'evalmin')
assert.equal(await inventoryStale(profile),null)
const source = spec.accountSource ?? 'evaluation'
if (action === 'send') {
  assert.equal(source,'desktop')
  const expected = spec.model === 'deepseek-v4-flash'
    ? 'm5-ec0401-rc5-deepseek-v4-flash-pair01' : 'm5-ec0401-rc5-pair01-v4'
  assert.equal(resolve(dirname(dir)), resolve('archive/experiments',expected))
  assert.equal(basename(dir), spec.group)
  assert(['A', 'B'].includes(spec.group))
  if (spec.group === 'A') {
    const first = JSON.parse(await readFile(join(dirname(dir),'B','record.json'),'utf8'))
    assert.equal(first.status, 'ok')
    assert.equal(first.turns.length, 2)
    assert(first.turns.every(turn => turn.status === 'ok') && first.final_output)
  }
}
const adapter = new DshAdapter(profile, undefined, source)
assert.equal(adapter.version,'0.2.2-rc.5')
const workspace = spec.workspace
const metadata = join(dir,'copy.json')
if(action==='prepare'){
  const skills = await materializeSkills(dir,profile.skills_roots,spec.row.injections,
    await loadInventory(profile.skills_inventory))
  assert(!skills.error)
  const handle = await adapter.open({runDir:dir,workspace,skillsDirs:skills.dirs,timeoutMs:profile.dsh.timeout_ms})
  await handle.close()
  await writeFile(metadata,JSON.stringify(skills),{flag:'wx'})
} else if (action==='send') {
  const skills = JSON.parse(await readFile(metadata,'utf8'))
  assert.equal(await hashTree(skills.dirs),skills.sha256)
  assert.equal(spec.row.uid,'ec-0401#0')
  assert(['glm-5.3-flash','deepseek-v4-flash'].includes(profile.model))
  assert.equal(profile.reasoning_effort,'high')
  await writeFile(join(dir,'started'),new Date().toISOString(),{flag:'wx'})
  const record = await runEpisode({runId:spec.run_id,row:spec.row,mode:'natural',trial:1,
    intervention:natural,plan:natural.plan(),runDir:dir,workspace,skills},{adapter,profile})
  await writeFile(join(dir,'record.json'),JSON.stringify(record,null,2),{flag:'wx'})
  console.log(spec.group,record.status,record.turns.length,record.usage.tokens.total)
} else throw Error('unsupported action')
