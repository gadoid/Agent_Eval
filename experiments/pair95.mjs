import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { DshAdapter } from '../runner/lib/adapters/dsh-cli.js'
import { runEpisode } from '../runner/lib/episode-runner.js'
import { natural } from '../runner/lib/interventions/index.js'
import { loadProfile } from '../runner/lib/profile.js'
import { computeSnapshot, hashTree, subjectSection } from '../runner/lib/snapshot.js'

const [group, approval] = process.argv.slice(2)
assert(['control','candidate'].includes(group))
const root = resolve('archive/experiments/m95-ec0401-followup-pair01')
const dir = join(root, group)
const read = async path => JSON.parse(await readFile(path, 'utf8'))
const save = async (file, data) => writeFile(join(dir,file), JSON.stringify(data,null,2), {flag:'wx'})
const plan = await read(join(root,'plan.json'))
assert.equal(plan.manifest.plan_id,'35d5d0ceb7b5705a156c3a30f0750a6b926816416f67ab3e6b77489725499f03')
assert.equal(plan.live,true)
const spec = await read(join(dir,'spec.json'))
const sample = plan.manifest.samples.find(s => s.group === group)
assert.equal(spec.run_id, sample.run_id)
assert.equal(spec.group, group)
assert.equal(spec.row.uid,'ec-0401#0')
assert.equal(spec.row.turns.length,2)
assert.equal(spec.accountSource,'desktop')
assert.equal(createHash('sha256').update(await readFile(join(dir,'spec.json'))).digest('hex'),approval)
if (group === 'candidate') assert.equal((await read(join(root,'control','record.json'))).status,'ok')
const {profile} = await loadProfile(resolve('runner/profile.sparkseed-rc5.yaml'))
assert.equal(profile.dsh.bin,spec.bin)
assert.equal(profile.dsh.auth,'sparkseed-account')
assert.equal(profile.skills_mode,'isolated')
assert.equal(profile.dsh.profile,'evalmin')
profile.model = 'deepseek-v4-flash'
profile.reasoning_effort = 'high'
const adapter = new DshAdapter(profile, undefined, 'desktop')
assert.equal(adapter.version,'0.2.2-rc.5')
const skills = await read(join(dir,'copy.json'))
assert.equal(await hashTree(skills.dirs), plan.manifest.source_fp)
assert.equal(skills.sha256,plan.manifest.source_fp)
const file = resolve('evalset/dist/evalset-v20261031-4.jsonl')
const sha = createHash('sha256').update(await readFile(file)).digest('hex')
const snapshot = await computeSnapshot(profile,file,sha,{name:adapter.name,version:adapter.version})
snapshot.evalset.version = spec.row.evalset_version
const started_at = new Date().toISOString()
await save('run.json',{run_id:sample.run_id,started_at,diagnostic:true,snapshot,subject:subjectSection(profile,snapshot)})
await save('started',{started_at,attempt_id:sample.attempt_id})
const record = await runEpisode({runId:sample.run_id,row:spec.row,mode:'natural',trial:1,
  intervention:natural,plan:natural.plan(),runDir:dir,workspace:spec.workspace,skills},{adapter,profile})
await save('record.json',record)
console.log(group,record.status,record.turns.length,record.usage.tokens.total)
