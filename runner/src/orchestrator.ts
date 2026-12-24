import { randomBytes } from 'node:crypto'
import { mkdir, rm, writeFile, readFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import type { EpisodeRecord, Profile, RunManifest } from './domain.js'
import { RECORD_SCHEMA } from './domain.js'
import { episodeId, runEpisode } from './episode-runner.js'
import type { EpisodeSpec } from './episode-runner.js'
import { INTERVENTIONS } from './interventions/index.js'
import { materializeSkills, rehearseInjections } from './materialize.js'
import { loadEvalset, planEpisodes } from './planner.js'
import type { PlanOptions, PlannedEpisode, RegisteredEpisode } from './planner.js'
import type { AgentAdapter } from './ports.js'
import { mirrorSessions } from './mirror.js'
import { ConfigError, sha256 } from './profile.js'
import { canonicalJson, computeSnapshot, inventoryStale, loadInventory, subjectSection } from './snapshot.js'
import { checkResumable, countStatuses, ResultStore } from './store.js'

export interface EvaluationOptions extends PlanOptions {
  registered?: RegisteredEpisode
  /** 诊断执行（doc/15 §3.10）：显式给 --modes/--anchors 时的 run 标记，不进正式分 */
  diagnostic?: boolean
  /** 执行所用测法的 method_sha（run.json 留档；scoring 落 runs.method_sha） */
  methodSha?: string
  evalsetPath: string
  profilePath: string
  profile: Profile
  profileSha256: string
  outDir: string
  adapter: AgentAdapter
  concurrency: number
  resume?: boolean
  keepWorkspace?: boolean
  /** 执行记录标题（--title）：写进 run.json，入库为 runs.title；纯展示层，不参与任何键 */
  title?: string
  /** 成本估算基数：上一同 Profile run 的每轮平均 token / 小时（cli 从历史 run.json 取） */
  lastAverages?: { tokensPerTurn: number; hoursPerTurn: number }
  onEpisodeDone?: (record: EpisodeRecord, done: number, total: number) => void
}

// request/header 可能只在首轮出现。至少观测一次，且所有观测均须与登记相符。
function matchesModel(record: EpisodeRecord, expected: string): boolean {
  const observed = record.turns.map(t => t.observations?.model).filter(m => m != null)
  return observed.length > 0 && observed.every(m => m === expected) &&
    !record.turns.some(t => t.observations?.conflicting_models?.length)
}

function matchesTools(record: EpisodeRecord, expected: NonNullable<RegisteredEpisode['expectedTools']>): boolean {
  if (record.tool_conflict || canonicalJson(record.observed_tools) !== canonicalJson(expected)) return false
  const skills = new Set<string>()
  for (const { observations: o } of record.turns) {
    if (!o || !Array.isArray(o.tools) || !Array.isArray(o.tool_errors) || !Array.isArray(o.skills) ||
        o.tools.length !== o.skills.length || [...o.tools,...o.tool_errors].some(t => !expected.names.includes(t.name))) return false
    for (const skill of o.skills) skills.add(skill.name)
  }
  return canonicalJson([...skills]) === canonicalJson(record.loaded_skills)
}

function matchesPlugin(record: EpisodeRecord, plugin: NonNullable<RegisteredEpisode['expectedPlugin']>): boolean {
  const first = record.turns[0]?.input
  if (!first || record.turns.length < 2) return false
  const recall = plugin.entries.map(e => ({id:e.id,sha256:sha256(first)}))
  return record.turns.every((t,i) =>
    canonicalJson(t.observations?.plugin_context) === canonicalJson(i === 0 ? [] : recall))
}

function matchesSessions(record: EpisodeRecord, plan: RegisteredEpisode): boolean {
  const reset = plan.expectedHarness?.name === 'fake-dsh-per-turn'
  const ids = new Set<string>()
  if (record.turns.length < (plan.expectedHarness ? 2 : 1) || !record.system_prompt_sha) return false
  for (const [i,t] of record.turns.entries()) {
    const session = t.observations?.session
    if (!session?.id || session.prior_turns !== (reset ? 0 : i) ||
        session.tools_sha !== plan.expectedTools?.sha256 || session.system_prompt_sha !== record.system_prompt_sha ||
        t.observations?.model !== plan.expectedModel) return false
    ids.add(session.id)
  }
  return ids.size === (reset ? record.turns.length : 1) &&
    record.artifacts.session_id === record.turns.at(-1)?.observations?.session?.id
}

/** 完成和续跑共用同一份观测校验。执行成功不代表实验有效。 */
function rejection(record: EpisodeRecord, plan: RegisteredEpisode): string | undefined {
  if (record.status !== 'ok') return '执行未成功'
  if (plan.expectedModel && !matchesModel(record,plan.expectedModel)) return '缺少模型观测或与登记不符'
  if (record.tool_conflict || (plan.expectedTools && !matchesTools(record,plan.expectedTools))) return '工具清单或调用与登记不符'
  if (plan.expectedPlugin && !matchesPlugin(record,plan.expectedPlugin)) return '插件上下文观测缺失或与登记不符'
  if ((plan.expectedHarness || plan.expectedSystemPrompt) && !matchesSessions(record,plan)) return '会话或历史轮数与登记不符'
  if (plan.expectedSystemPrompt && record.system_prompt_sha !== plan.expectedSystemPrompt) return '系统提示与登记不符'
  if (record.skills_sha256 !== plan.source || record.turns.length !== plan.episode.messages.length ||
      record.turns.some((t,i) => t.input !== plan.episode.messages[i] || t.status !== 'ok' || t.source !== 'live') ||
      record.final_output !== record.turns.at(-1)?.output) return '实验输入或回答不一致'
}

/** 一次运行：快照与预演 → 规划 → 并发执行各段会话（isolated 时先物化）→ 落盘 → 运行清单 */
export async function runEvaluation(options: EvaluationOptions): Promise<RunManifest> {
  // CLI 通道凭据/home 定向：默认 home(~/.dsh) 的 profile 可能被改动，评测固定指向有效 home
  const registered = options.registered
  if (!registered && options.profile.dsh.home) process.env.DSH_HOME = options.profile.dsh.home
  if (!registered && options.profile.dsh.env) Object.assign(process.env, options.profile.dsh.env)
  const outDir = resolve(options.outDir)
  const { rows, sha256: evalsetSha } = await loadEvalset(options.evalsetPath)
  const { adapter, profile } = options
  const harness = registered?.expectedHarness
  const expectedName = harness && registered?.identity.group === 'candidate' ? 'fake-dsh-per-turn' : 'fake-dsh'
  if (registered && (registered.evalsetSha !== evalsetSha || adapter.name !== expectedName ||
      (registered.expectedSystemPrompt && (!registered.expectedTools || adapter.version !== '0.2.1-test' ||
        canonicalJson(adapter.capabilities) !== canonicalJson({multiTurn:true,prefillHistory:false}))) ||
      (harness && (harness.name !== expectedName || harness.version !== adapter.version ||
        !registered.expectedModel || !registered.expectedTools || registered.expectedPlugin?.entries.length !== 0)) ||
      profile.skills_mode !== 'isolated' || profile.dsh.auth || !options.diagnostic ||
      (registered.expectedModel && registered.expectedModel !== profile.model))) {
    throw new ConfigError('预登记只允许隔离模拟，评测集必须与规划时一致')
  }
  const warnings: string[] = []

  const inventory = profile.skills_mode === 'isolated' && profile.skills_inventory
    ? await loadInventory(profile.skills_inventory)
    : null
  if (profile.skills_mode === 'isolated' && profile.skills_inventory && !inventory) {
    warnings.push('skills_inventory 文件不可读（P0-2 盘点缺失）')
  }
  const stale = await inventoryStale(profile)
  if (stale) warnings.push(`inventory 过期：${stale}`)

  const snapshot = await computeSnapshot(profile, resolve(options.evalsetPath), evalsetSha, {
    name: adapter.name,
    version: adapter.version ?? null,
  })
  const plugin = registered?.expectedPlugin
  if (registered?.expectedSystemPrompt && !plugin && snapshot.eline_profile.files.length) {
    throw new ConfigError('隔离目录中出现未登记的配置文件')
  }
  if (plugin && (snapshot.cordis?.plugins_sha !== plugin.plugins_sha ||
      canonicalJson(snapshot.cordis.configured_plugin_ids) !== canonicalJson(plugin.entries.map(e=>e.id)) ||
      canonicalJson(snapshot.eline_profile.files) !== canonicalJson(['cordis.yml']) ||
      snapshot.eline_profile.sha256 !== sha256('# cordis.yml\n'+canonicalJson(plugin.entries)))) {
    throw new ConfigError('隔离插件配置与冻结计划不符')
  }
  // bundle 盲区提示（doc/18 §2.1）：配置侧取不到的字段按 null 落 subject，各自的兜底口径见方案
  if (!profile.model && snapshot.cordis && snapshot.cordis.model_from === 'bundle_or_missing') {
    warnings.push('agent-default-model 不在本地 cordis 三件套（来自 bundle 或缺失）：subject.model 为空，model 轴将回退观测值')
  }
  if (snapshot.cordis && snapshot.cordis.persona_from === 'bundle_or_missing') {
    warnings.push('persona 不在本地 cordis 三件套（来自 bundle 或缺失）：persona_sha 为空，persona 轴不可用')
  }

  // 注入预演（isolated 才有注入可跑；default-roots 下 ec 已在规划期整体跳过）
  let rehearsal: ReadonlyMap<string, string> | undefined
  if (!registered && profile.skills_mode !== 'default-roots' && profile.skills_roots && profile.skills_roots.length > 0) {
    const result = await rehearseInjections(rows, profile.skills_roots)
    rehearsal = new Map(
      [...result].filter(([, v]) => !v.ok).map(([uid, v]) => [uid, `${v.reason ?? 'injection-key-missed'}（预演）`]),
    )
  }

  const { episodes, skipped } = registered ? { episodes: [registered.episode], skipped: [] } : planEpisodes(rows, profile, adapter.capabilities, adapter.name, {
    ...options,
    skillsMode: profile.skills_mode,
    rehearsal,
  })

  await mkdir(outDir, { recursive: true })
  const store = new ResultStore(outDir)
  const previous = await store.readRecords()
  const started = join(outDir, 'attempt.started')
  const marker = await readFile(started, 'utf8').catch((e) => {
    if (e.code === 'ENOENT') return null
    throw e
  })
  const old = await store.readManifest()
  if (marker !== null || registered || old?.experiment || previous.some(r => r.experiment_attempt_id)) {
    if (marker !== null || old || previous.length) {
      const record = previous[0]
      if (!registered || !options.resume || marker !== registered.identity.attempt_id ||
          !old?.finished_at || !old.synthetic || !old.diagnostic || old.run_id !== registered.runId ||
          canonicalJson(old.experiment) !== canonicalJson(registered.identity) ||
          old.profile.sha256 !== options.profileSha256 || old.evalset.sha256 !== evalsetSha ||
          previous.length !== 1 || record.run_id !== old.run_id || !record.synthetic ||
          record.experiment_attempt_id !== marker || rejection(record,registered) ||
          ((registered.expectedSystemPrompt || old.experiment_validation) && old.experiment_validation?.status !== 'accepted') ||
          old.agent.name !== adapter.name || old.agent.version !== (adapter.version ?? null) ||
          canonicalJson(old.agent.capabilities) !== canonicalJson(adapter.capabilities) ||
          canonicalJson(old.snapshot?.agent) !== canonicalJson(snapshot.agent) ||
          canonicalJson(old.snapshot?.cordis) !== canonicalJson(snapshot.cordis) ||
          canonicalJson(old.snapshot?.eline_profile) !== canonicalJson(snapshot.eline_profile) ||
          old.snapshot?.skills_base !== snapshot.skills_base || old.snapshot?.skills_mode !== snapshot.skills_mode ||
          sha256(JSON.stringify(old.profile.content)) !== snapshot.runner_profile ||
          canonicalJson(old.subject) !== canonicalJson(subjectSection(profile,snapshot)) ||
          (registered.expectedModel && canonicalJson(old.snapshot?.models_observed) !== canonicalJson([registered.expectedModel])) ||
          record.episode_id !== episodeId(registered.episode.row.uid, 'natural', registered.episode.trial) ||
          canonicalJson(record.case) !== canonicalJson(registered.episode.row)) {
        throw new ConfigError('实验已启动、记录冲突或中断，禁止自动重发')
      }
      return { ...old, episodes: { planned: 1, resumed: 1, executed: 0 } }
    }
    if (registered) {
      await writeFile(started, registered.identity.attempt_id, { flag: 'wx' })
    }
  }
  if (previous.length > 0 && !options.resume) {
    throw new ConfigError(`${store.resultsPath} 已存在，续跑请加 --resume，否则换一个输出目录`)
  }
  const previousManifest = previous.length > 0 ? old : null
  if (previousManifest && previousManifest.profile.content.id !== profile.id) {
    throw new ConfigError(`已有结果来自 Profile ${previousManifest.profile.content.id}，与本次 ${profile.id} 不一致，不能续跑`)
  }
  checkResumable(previous, profile, rows, {
    previous: (previousManifest?.snapshot as Record<string, unknown> | undefined) ?? null,
    current: snapshot as unknown as Record<string, unknown>,
  })

  const done = new Set(previous.map((r) => episodeId(r.uid, r.mode, r.trial)))
  const pending = episodes.filter((e) => !done.has(episodeId(e.row.uid, e.mode, e.trial)))
  const runId = registered?.runId ?? previousManifest?.run_id ?? previous[0]?.run_id ?? newRunId()

  // 成本估算：计划总轮数 × 上一 run 每轮平均（无历史则只报轮数）
  const totalTurns = episodes.reduce((n, e) => n + e.messages.length, 0)
  const est = options.lastAverages
    ? {
        total_turns: totalTurns,
        est_tokens: Math.round(totalTurns * options.lastAverages.tokensPerTurn),
        est_hours: round(totalTurns * options.lastAverages.hoursPerTurn),
      }
    : { total_turns: totalTurns, est_tokens: null, est_hours: null }

  const manifest: RunManifest = {
    ...(registered && { experiment: registered.identity, synthetic: true, experiment_validation:{status:'pending' as const} }),
    schema: RECORD_SCHEMA,
    run_id: runId,
    title: options.title?.trim() || previousManifest?.title || null,
    started_at: previousManifest?.started_at ?? new Date().toISOString(),
    finished_at: null,
    evalset: {
      path: resolve(options.evalsetPath),
      sha256: evalsetSha,
      versions: [...new Set(rows.map((r) => r.evalset_version))].sort(),
      rows: rows.length,
    },
    profile: { path: resolve(options.profilePath), sha256: options.profileSha256, content: profile },
    agent: { name: adapter.name, version: adapter.version ?? null, capabilities: adapter.capabilities },
    modes: [...options.modes],
    diagnostic: options.diagnostic ?? false,
    method: options.methodSha ? { method_sha: options.methodSha } : null,
    trials: options.trials,
    concurrency: options.concurrency,
    filters: { dims: [...(options.dims ?? [])], only: [...(options.only ?? [])] },
    episodes: { planned: episodes.length, resumed: episodes.length - pending.length, executed: 0 },
    status_counts: countStatuses(previous),
    error_rate: 0,
    skipped,
    snapshot: snapshot as unknown as Record<string, unknown>,
    subject: subjectSection(profile, snapshot),
    anchor_uids: [...new Set(episodes.filter((e) => e.anchor).map((e) => e.row.uid))],
    estimate: est,
    warnings,
  }
  await store.writeManifest(manifest)

  const startedWall = Date.now()
  let next = 0
  let finished = 0
  const worker = async (): Promise<void> => {
    while (!manifest.stop_reason && next < pending.length) {
      const planned = pending[next++] as PlannedEpisode
      const record = await executeOne(planned, runId, outDir, options, inventory)
      if (registered) {
        record.experiment_attempt_id = registered.identity.attempt_id
        record.synthetic = true
      }
      if (profile.dsh.auth && !manifest.stop_reason && record.error_code?.startsWith('account-')) {
        manifest.stop_reason = record.error_code
        warnings.push(`账号检查未通过，停止派发后续会话（${record.error_code}）`)
      }
      await store.append(record)
      manifest.episodes.executed++
      manifest.status_counts[record.status]++
      finished++
      options.onEpisodeDone?.(record, finished, pending.length)
    }
  }
  const workers = Math.max(1, Math.min(options.concurrency, pending.length || 1))
  await Promise.all(Array.from({ length: workers }, worker))

  const all = await store.finalize()
  manifest.status_counts = countStatuses(all)
  const failed = manifest.status_counts.error + manifest.status_counts.timeout
  manifest.error_rate = all.length === 0 ? 0 : Math.round((failed / all.length) * 10_000) / 10_000
  const totalTokens = all.reduce((n, r) => n + r.usage.tokens.total, 0)
  manifest.actuals = { total_tokens: totalTokens, hours: round((Date.now() - startedWall) / 3_600_000) }
  // 快照收尾：models_observed 汇总 + 非阻断告警
  const models = [...new Set(all.flatMap((r) => r.turns.map((t) => t.observations?.model).filter((m): m is string => !!m)))]
  if (models.length > 0) {
    ;(manifest.snapshot as Record<string, unknown>).models_observed = models
    if (models.length > 1) warnings.push(`model_drift：本 run 观测到多个模型标识（${models.join('、')}），结论需按模型分组看`)
  }
  if (profile.skills_mode === 'isolated' || profile.skills_mode === 'bundled-copy') {
    const baseline = snapshot.skills_base
    const mismatch = all.filter(
      (r) => r.skills_sha256 && r.skills_sha256 !== baseline && (r.injections_applied ?? []).length === 0,
    )
    if (mismatch.length > 0) warnings.push(`skills_mismatch：${String(mismatch.length)} 段无注入会话的副本 sha256 与基底不一致`)
  }
  // 同 run 内工具清单应一致（doc/18 §2.2）：各会话 header 观测的 tools_sha 不同即告警
  const toolShas = new Set(all.map((r) => r.observed_tools?.sha256).filter((x): x is string => !!x))
  if (toolShas.size > 1) {
    warnings.push(`tools_mismatch：本 run 各会话的工具清单不一致（${String(toolShas.size)} 种 sha），对比页按 tools 轴需注意`)
  }
  manifest.warnings = warnings
  if (registered) {
    const reason = all.length === 1 ? rejection(all[0]!,registered) : '实验记录数量不符'
    manifest.experiment_validation = reason ? {status:'rejected',reason} : {status:'accepted'}
  }
  manifest.finished_at = new Date().toISOString()
  await store.writeManifest(manifest)
  if (manifest.experiment_validation?.status === 'rejected' && !failed) {
    throw new ConfigError(manifest.experiment_validation.reason+'，已保留记录并停止派发')
  }
  return manifest
}

async function executeOne(
  planned: PlannedEpisode,
  runId: string,
  outDir: string,
  options: EvaluationOptions,
  inventory: Awaited<ReturnType<typeof loadInventory>>,
): Promise<EpisodeRecord> {
  const runDir = join(
    outDir,
    '.work',
    `${String(planned.seq).padStart(4, '0')}-${slug(planned.row.uid)}-${planned.mode}-t${String(planned.trial)}`,
  )
  const workspace = join(runDir, 'workspace')
  if (!options.registered) await rm(runDir, { recursive: true, force: true })
  await mkdir(workspace, { recursive: true })

  const materializing = options.profile.skills_mode !== 'default-roots' && options.profile.skills_roots  // isolated | bundled-copy
  let skills: EpisodeSpec['skills']
  if (materializing) {
    const mat = await materializeSkills(runDir, options.profile.skills_roots ?? [], planned.row.injections ?? [], inventory)
    if (options.registered && (mat.sha256 !== options.registered.source || mat.error)) {
      throw new ConfigError('实验 Skill 副本与冻结来源不符')
    }
    if (mat.error) {
      // 物化失败（文件缺失 / key 未命中）：不降级为无注入运行，整段会话记 error
      return failedRecord(planned, runId, runDir, mat.error.code === 'injection-key-missed'
        ? 'injection-key-missed'
        : 'injection-file-missing', `skill 物化失败：${mat.error.detail}`)
    }
    skills = { dirs: mat.dirs, sha256: mat.sha256, applied: mat.applied }
  }

  const record = await runEpisode(
    {
      runId,
      row: planned.row,
      mode: planned.mode,
      trial: planned.trial,
      intervention: INTERVENTIONS[planned.mode],
      plan: planned.plan,
      runDir,
      workspace,
      skills,
      env: options.profile.skills_mode === 'bundled-copy' && skills
        ? { DSH_BUNDLED_SKILL_DIR: skills.dirs[0] as string }
        : undefined,
      anchor: planned.anchor,
    },
    { adapter: options.adapter, profile: options.profile },
  )
  // 双端留存：把本段会话的 session 日志镜像到客户端会话目录（可选，Profile 配置）
  const mirrorRoot = options.profile.dsh.mirror_sessions
  if (mirrorRoot) {
    const target = resolve(mirrorRoot)
    const copied = await mirrorSessions(join(runDir, 'session'), target)
    record.artifacts.session_mirror = copied > 0 ? target : null
  }
  // 工作区在整段会话结束后才删除：续接会话要求工作目录不变
  if (!options.keepWorkspace) await rm(workspace, { recursive: true, force: true })
  return record
}

function failedRecord(planned: PlannedEpisode, runId: string, runDir: string, errorCode: string, error: string): EpisodeRecord {
  return {
    schema: RECORD_SCHEMA,
    run_id: runId,
    episode_id: episodeId(planned.row.uid, planned.mode, planned.trial),
    uid: planned.row.uid,
    case_id: planned.row.case_id,
    variant_index: planned.row.variant_index,
    dim: planned.row.dim,
    topic: planned.row.topic ?? null,
    granularity: planned.row.granularity ?? null,
    mode: planned.mode,
    trial: planned.trial,
    history: planned.row.history ?? 'live',
    evalset_version: planned.row.evalset_version,
    skills_sha256: null,
    anchor: planned.anchor,
    forced_skills: planned.plan.forcedSkills,
    status: 'error',
    error,
    error_code: errorCode,
    failed_turn: null,
    turns: [],
    final_output: '',
    loaded_skills: [],
    usage: { steps: 0, tokens: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, reasoning: 0, total: 0 } },
    duration_ms: 0,
    artifacts: { session_log: null, session_id: null, run_dir: runDir },
    case: planned.row,
    finished_at: new Date().toISOString(),
  }
}

function slug(s: string): string {
  return s.replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'case'
}

function newRunId(): string {
  const ts = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z')
  return `${ts}-${randomBytes(2).toString('hex')}`
}

function round(n: number): number {
  return Math.round(n * 1000) / 1000
}
