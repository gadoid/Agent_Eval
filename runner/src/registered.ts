/** Frozen experiment input for the existing CLI. No live adapter is selectable here. */
import { execFileSync } from 'node:child_process'
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DshAdapter, DSH_CLI_CAPABILITIES } from './adapters/dsh-cli.js'
import type { EvalRow, ExperimentAttempt, Profile } from './domain.js'
import type { AgentAdapter, AgentSession } from './ports.js'
import { materializeSkills } from './materialize.js'
import { runEvaluation } from './orchestrator.js'
import { loadEvalset, loadMethod, planRegistered, type RegisteredEpisode } from './planner.js'
import { ConfigError, loadProfile, sha256 } from './profile.js'
import { canonicalJson, inventoryStale, loadInventory } from './snapshot.js'

const root = fileURLToPath(new URL('../../', import.meta.url))
type Sample = Omit<ExperimentAttempt,'plan_id'|'registration_id'> & { run_id: string; trial: number }
interface Registration {
  registration_id: string
  manifest: { plan_id: string; design: string; source_fp: string; samples: Sample[] }
  base: EvalRow
  cases: Record<string,EvalRow>
  sources: Record<string,string>
  skill_target?: { file: string; name: string; hits: number }
  controls: { persona: string; routing: string; provider: string }
  runtime: { model?: string; effort: string }
  models?: Record<string,string>
  harnesses?: Record<string,NonNullable<RegisteredEpisode['expectedHarness']>>
  plugins?: Record<string,NonNullable<RegisteredEpisode['expectedPlugin']>>
  tools?: Record<string,{ names: string[]; sha256: string }>
  synthetic: boolean
  system_prompt_sha?: string
}

/** 预登记与派发前使用相同的去重、隔离副本和替换逻辑。 */
async function inspectCopies(profile: Profile, groups: Record<string,EvalRow>) {
  if (profile.skills_mode !== 'isolated' || !profile.skills_roots || !profile.skills_inventory || await inventoryStale(profile)) {
    throw new ConfigError('需要有效的隔离 Skill 配置与清单')
  }
  const inventory = await loadInventory(profile.skills_inventory)
  if (!inventory) throw new ConfigError('无法加载 Skill 清单')
  const temp = await mkdtemp(join(tmpdir(),'registered-check-'))
  const result: Record<string,{sha256:string; hits:number[]}> = {}
  try {
    for (const [group,row] of Object.entries(groups)) {
      const copy = await materializeSkills(temp,profile.skills_roots,row.injections ?? [],inventory)
      if (copy.error) throw new ConfigError(copy.error.detail)
      result[group] = {sha256:copy.sha256,hits:copy.applied.map(a=>a.found)}
    }
    return result
  } finally {
    await rm(temp,{recursive:true,force:true})
  }
}

export async function inspectSkillPair(uid: string, version: string) {
  if (!/^v[0-9]+-[0-9]+$/.test(version)) throw new ConfigError('评测集版本无效')
  const { rows } = await loadEvalset(join(root,'evalset','dist',`evalset-${version}.jsonl`))
  const matches = rows.filter(row=>row.uid===uid && row.evalset_version===version)
  const row = matches[0]
  if (matches.length!==1 || !row || row.injections?.length!==1 ||
      !/^[a-zA-Z0-9_-]+\.md$/.test(row.injections[0]!.file)) throw new ConfigError('需要唯一的单文件注入')
  const { profile } = await loadProfile(join(root,'runner','profile.sparkseed-rc5.yaml'))
  return inspectCopies(profile,{control:{...row,injections:[]},candidate:row})
}

function readRegistration(draft: string, output?: string): Registration {
  const args = ['-B','-m','experiments.preregister','runner-input','--draft',resolve(draft)]
  if (output) args.push('--out',resolve(output))
  return JSON.parse(execFileSync('python',args,{cwd:root,encoding:'utf8',timeout:60000,
    stdio:['ignore','pipe','pipe'],windowsHide:true}))
}

/** 工作区、Skill 和消息保持不变，每次 send 只切换底层会话及其日志目录。 */
export function perTurnAdapter(base: AgentAdapter): AgentAdapter {
  if (base.name !== 'fake-dsh') throw new ConfigError('逐轮新会话仅支持本地模拟器')
  return {
    name:'fake-dsh-per-turn',version:base.version,capabilities:base.capabilities,
    async open(context) {
      let turn = 0
      let last: Awaited<ReturnType<AgentSession['close']>> = {sessionId:null,sessionLog:null}
      return {
        async send(message) {
          const session = await base.open({...context,runDir:join(context.runDir,`turn-${++turn}`)})
          try { return await session.send(message) }
          finally { last = await session.close() }
        },
        async close() { return last },
      }
    },
  }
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
      sha256(canonicalJson(['routing/v1',base.routing])) !== controls.routing) {
    throw new ConfigError('评测集或 Profile 与冻结计划不符')
  }
  const plans = manifest.samples.map(s => {
    const {run_id,trial,...sample} = s
    const model = input.models ? input.models[s.group] : runtime.model
    const expectedTools = input.tools?.[s.group]
    const expectedPlugin = input.plugins?.[s.group]
    const expectedHarness = input.harnesses?.[s.group]
    if (input.harnesses && (!expectedHarness || !expectedTools || !expectedPlugin)) {
      throw new ConfigError('冻结计划缺少会话策略或固定条件')
    }
    if (!model || (input.tools && !expectedTools) || (input.plugins && !expectedPlugin)) {
      throw new ConfigError('冻结计划缺少组别模型、工具或插件配置')
    }
    const identity = {plan_id:manifest.plan_id,registration_id:input.registration_id,
      pair_id:sample.pair_id,group:sample.group,sample_id:sample.sample_id,
      attempt:sample.attempt,attempt_id:sample.attempt_id}
    const episode = planRegistered(input.cases[s.group],base,DSH_CLI_CAPABILITIES,trial,method?.method)
    return {episode,identity,runId:run_id,source:input.sources[s.group],evalsetSha:evalset.sha256,
      model,expectedModel:model,expectedTools,expectedPlugin,expectedHarness,expectedSystemPrompt:input.system_prompt_sha}
  })
  const copies = await inspectCopies(base,input.cases)
  for (const [group,copy] of Object.entries(copies)) {
    const hits = group==='control' ? [] : [input.skill_target?.hits]
    if (copy.sha256 !== input.sources[group] || (input.skill_target && canonicalJson(copy.hits)!==canonicalJson(hits))) {
      throw new ConfigError('Skill 副本或替换范围与冻结来源不符')
    }
  }
  out.write(JSON.stringify({synthetic:true,registration_id:input.registration_id,
    skill_target:input.skill_target,
    samples:plans.map(p=>({run_id:p.runId,group:p.identity.group,trial:p.episode.trial,model:p.model,
      tools:p.expectedTools,plugins:p.expectedPlugin,harness:p.expectedHarness,skills_sha256:p.source,messages:p.episode.messages}))})+'\n')
  if (options.dry) return 0
  const output = resolve(options.output!)
  const fake = join(root,'runner/tests/fake-dsh.mjs')
  const version = execFileSync(process.execPath,[fake,'--version'],{encoding:'utf8'}).trim()
  if (version !== 'fake-dsh 0.2.1-test') throw new ConfigError('模拟器版本不符')
  if (canonicalJson(readRegistration(options.draft,output)) !== canonicalJson(input)) {
    throw new ConfigError('派发前预登记内容变化')
  }
  const fixture = input.harnesses ? 'case-harness' : input.plugins ? 'case-plugin' : manifest.design === 'paired-case-tool@1.0.0' ? 'case-tool' : input.skill_target ? 'case-skill'
    : input.models || manifest.design === 'paired-case-prompt@1.0.0' ? 'case-prompt' : 'ec0401-followup'
  for (const registered of plans) {
    const outDir = join(output,registered.runId)
    const home = join(outDir,'home')
    if (registered.expectedPlugin) {
      const dir = join(home,'profiles',controls.persona)
      const file = join(dir,'cordis.yml')
      const content = canonicalJson(registered.expectedPlugin.entries)
      // 仅在新运行目录里创建，已有会话缺失或改动配置时不能自动修复。
      const fresh = await mkdir(outDir,{recursive:true})
      if (fresh) {
        await mkdir(dir,{recursive:true})
        await writeFile(file,content,{flag:'wx'})
      } else if (!options.resume || await readFile(file,'utf8').catch(()=>null) !== content) {
        throw new ConfigError('已有实验目录或插件配置漂移，禁止重发')
      }
    }
    const profile: Profile = {...base,model:registered.model,reasoning_effort:runtime.effort,
      model_provider:controls.provider,dsh:{profile:controls.persona,home,
        timeout_ms:10000,env:{AGENT_EVAL_FIXTURE:fixture,
          ...(input.system_prompt_sha && {AGENT_EVAL_FIXED:'1'}),
          ...(registered.expectedTools && {AGENT_EVAL_TOOLS:JSON.stringify(registered.expectedTools.names)}),
          ...(input.skill_target && {AGENT_EVAL_SKILL_FILE:input.skill_target.file})}}}
    const dsh = new DshAdapter(profile,()=>({bin:process.execPath,prefixArgs:[fake],version:version.split(' ')[1]}))
    const adapter = {name:'fake-dsh',version:dsh.version,capabilities:dsh.capabilities,open:dsh.open.bind(dsh)}
    const result = await runEvaluation({registered,profile,profileSha256,profilePath:options.profilePath,
      evalsetPath:options.evalset,outDir,diagnostic:true,modes:['natural'],trials:1,concurrency:1,
      methodSha:method?.methodSha,resume:options.resume,keepWorkspace:options.keepWorkspace,
      adapter:registered.expectedHarness?.name==='fake-dsh-per-turn' ? perTurnAdapter(adapter) : adapter})
    out.write(JSON.stringify({run_id:result.run_id,...result.episodes,status:result.status_counts})+'\n')
    if (result.status_counts.ok !== 1) return 2
  }
  return 0
}
