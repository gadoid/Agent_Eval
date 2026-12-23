/** Frozen experiment input for the existing CLI. No live adapter is selectable here. */
import { execFileSync } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DshAdapter, DSH_CLI_CAPABILITIES } from './adapters/dsh-cli.js'
import type { EvalRow, ExperimentAttempt, Profile } from './domain.js'
import { materializeSkills } from './materialize.js'
import { runEvaluation } from './orchestrator.js'
import { loadEvalset, loadMethod, planRegistered } from './planner.js'
import { ConfigError, loadProfile, sha256 } from './profile.js'
import { canonicalJson, inventoryStale, loadInventory } from './snapshot.js'

const root = fileURLToPath(new URL('../../', import.meta.url))
type Sample = Omit<ExperimentAttempt,'plan_id'|'registration_id'> & { run_id: string; trial: number }
interface Registration {
  registration_id: string
  manifest: { plan_id: string; source_fp: string; samples: Sample[] }
  base: EvalRow
  cases: Record<string,EvalRow>
  controls: { persona: string; routing: string; provider: string }
  runtime: { model: string; effort: string }
  synthetic: boolean
}

function readRegistration(draft: string, output?: string): Registration {
  const args = ['-B','-m','experiments.preregister','runner-input','--draft',resolve(draft)]
  if (output) args.push('--out',resolve(output))
  return JSON.parse(execFileSync('python',args,{cwd:root,encoding:'utf8',timeout:60000,
    stdio:['ignore','pipe','pipe'],windowsHide:true}))
}

export async function registeredRun(options: {
  draft: string; profilePath: string; evalset: string; output?: string
  resume: boolean; keepWorkspace: boolean; dry: boolean
}, out: NodeJS.WritableStream): Promise<number> {
  const input = readRegistration(options.draft)
  const { manifest, runtime, controls } = input
  const { profile: base, sha256: profileSha256 } = await loadProfile(options.profilePath)
  const evalset = await loadEvalset(options.evalset)
  const method = await loadMethod(options.evalset)
  const match = evalset.rows.find(r => r.uid === input.base.uid)
  if (!input.synthetic || canonicalJson(match) !== canonicalJson(input.base) ||
      base.skills_mode !== 'isolated' || !base.skills_roots || !base.skills_inventory ||
      base.dsh.profile !== controls.persona || base.skill_tool !== 'skill' ||
      (base.model && base.model !== runtime.model) || (base.reasoning_effort && base.reasoning_effort !== runtime.effort) ||
      (base.model_provider && base.model_provider !== controls.provider) ||
      sha256(canonicalJson(['routing/v1',base.routing])) !== controls.routing || await inventoryStale(base)) {
    throw new ConfigError('评测集或 Profile 与冻结计划不符')
  }
  const inventory = await loadInventory(base.skills_inventory)
  if (!inventory) throw new ConfigError('无法加载 Skill 清单')
  const plans = manifest.samples.map(s => {
    const {run_id,trial,...sample} = s
    const identity = {plan_id:manifest.plan_id,registration_id:input.registration_id,
      pair_id:sample.pair_id,group:sample.group,sample_id:sample.sample_id,
      attempt:sample.attempt,attempt_id:sample.attempt_id}
    const episode = planRegistered(input.cases[s.group],base,DSH_CLI_CAPABILITIES,trial,method?.method)
    return {episode,identity,runId:run_id,source:manifest.source_fp,evalsetSha:evalset.sha256}
  })
  const temp = await mkdtemp(join(tmpdir(),'registered-check-'))
  try {
    for (const row of Object.values(input.cases)) {
      const copy = await materializeSkills(temp,base.skills_roots,row.injections ?? [],inventory)
      if (copy.error || copy.sha256 !== manifest.source_fp) throw new ConfigError('Skill 副本与冻结来源不符')
    }
  } finally {
    await rm(temp,{recursive:true,force:true})
  }
  out.write(JSON.stringify({synthetic:true,registration_id:input.registration_id,
    samples:plans.map(p=>({run_id:p.runId,group:p.identity.group,trial:p.episode.trial,messages:p.episode.messages}))})+'\n')
  if (options.dry) return 0
  const output = resolve(options.output!)
  const fake = join(root,'runner/tests/fake-dsh.mjs')
  const version = execFileSync(process.execPath,[fake,'--version'],{encoding:'utf8'}).trim()
  if (version !== 'fake-dsh 0.2.1-test') throw new ConfigError('模拟器版本不符')
  if (canonicalJson(readRegistration(options.draft,output)) !== canonicalJson(input)) {
    throw new ConfigError('派发前预登记内容变化')
  }
  for (const registered of plans) {
    const outDir = join(output,registered.runId)
    const profile: Profile = {...base,model:runtime.model,reasoning_effort:runtime.effort,
      model_provider:controls.provider,dsh:{profile:controls.persona,home:join(outDir,'home'),
        timeout_ms:10000,env:{AGENT_EVAL_FIXTURE:'ec0401-followup'}}}
    const dsh = new DshAdapter(profile,()=>({bin:process.execPath,prefixArgs:[fake],version:version.split(' ')[1]}))
    const result = await runEvaluation({registered,profile,profileSha256,profilePath:options.profilePath,
      evalsetPath:options.evalset,outDir,diagnostic:true,modes:['natural'],trials:1,concurrency:1,
      methodSha:method?.methodSha,resume:options.resume,keepWorkspace:options.keepWorkspace,
      adapter:{name:'fake-dsh',version:dsh.version,capabilities:dsh.capabilities,open:dsh.open.bind(dsh)}})
    out.write(JSON.stringify({run_id:result.run_id,...result.episodes,status:result.status_counts})+'\n')
    if (result.status_counts.ok !== 1) return 2
  }
  return 0
}
