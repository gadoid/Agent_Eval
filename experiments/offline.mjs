import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { DshAdapter } from '../runner/lib/adapters/dsh-cli.js'
import { runEpisode } from '../runner/lib/episode-runner.js'
import { natural } from '../runner/lib/interventions/index.js'
import { materializeSkills } from '../runner/lib/materialize.js'
import { loadProfile } from '../runner/lib/profile.js'
import { hashTree, inventoryStale, loadInventory, subjectSection } from '../runner/lib/snapshot.js'

// This entry point has no live adapter or account selection.
let input = ''
process.stdin.setEncoding('utf8')
for await (const chunk of process.stdin) input += chunk
const { samples, cases, source_fp, runtime } = JSON.parse(input)
assert.deepEqual(samples.map(s => s.group).sort(), ['candidate', 'control'])
const { profile: base } = await loadProfile(resolve('runner/profile.sparkseed-rc5.yaml'))
assert.equal(base.skills_mode, 'isolated')
assert.equal(await inventoryStale(base), null)
const inventory = await loadInventory(base.skills_inventory)
assert(inventory)
const fake = resolve('runner/tests/fake-dsh.mjs')
const version = execFileSync(process.execPath, [fake, '--version'], { encoding: 'utf8' }).trim()
assert.equal(version, 'fake-dsh 0.2.1-test')
const root = await mkdtemp(join(tmpdir(), 'm94-'))
try {
  const batch = []
  for (const s of samples) {
    const row = cases[s.group]
    assert.equal(row.uid, 'ec-0401#0')
    const runDir = join(root, s.group)
    await mkdir(runDir)
    const skills = await materializeSkills(runDir, base.skills_roots, row.injections, inventory)
    assert.deepEqual(skills.applied.map(x => x.found), [6])
    assert.equal(skills.sha256, source_fp)
    batch.push({ s, row, runDir, skills })
  }
  const output = []
  for (const { s, row, runDir, skills } of batch) {
    const profile = { ...base, model: runtime.model, reasoning_effort: runtime.effort,
      dsh: { profile: base.dsh.profile, home: join(runDir, 'home'), timeout_ms: 10000,
        env: { AGENT_EVAL_FIXTURE: 'ec0401-followup' } } }
    const adapter = new DshAdapter(profile, () => ({
      bin: process.execPath, prefixArgs: [fake], version: version.split(' ')[1]
    }))
    const snapshot = { agent: { name: 'fake-dsh', version: adapter.version },
      evalset: { version: row.evalset_version }, skills_base: await hashTree(base.skills_roots) }
    const run = { synthetic: true, run_id: s.run_id, snapshot, subject: subjectSection(profile, snapshot) }
    const record = await runEpisode({ runId: s.run_id, row, mode: 'natural', trial: s.trial,
      intervention: natural, plan: natural.plan(), runDir, workspace: join(runDir, 'workspace'), skills },
      { adapter, profile })
    assert.equal(record.status, 'ok', record.error)
    const receipt = JSON.parse(await readFile(join(runDir, 'workspace', 'receipt.json'), 'utf8'))
    assert.equal(receipt.id, record.artifacts.session_id)
    assert.deepEqual(receipt.users, row.turns.map(t => t.content))
    assert(receipt.overlay.includes('includeDefaultRoots: false'))
    const roots = [...receipt.overlay.matchAll(/^      - (".*")$/gm)].map(m => JSON.parse(m[1]))
    assert.deepEqual(roots, skills.dirs)
    assert.equal(await hashTree(skills.dirs), source_fp)
    assert.deepEqual(record.observed_tools?.names, ['fixture-skill'])
    output.push({ sample: s.sample_id, run, record: { ...record, synthetic: true } })
  }
  process.stdout.write(JSON.stringify(output))
} finally {
  await rm(root, { recursive: true, force: true })
}
