import type { InjectionOp, LoadedSkill, Observations, PluginContext, Profile, TurnTrace } from '../domain.js'
import type { Probe } from '../ports.js'
import { sha256 } from '../profile.js'
import { canonicalJson } from '../snapshot.js'
import { extractText } from '../vendor/collector.js'
import type { ToolCallRecord, ToolResultRecord } from '../vendor/types.js'

/** dsh-tool-skill 成功结果的渲染标记：<skill_content name="..."> */
const SKILL_CONTENT = /<skill_content\b/

interface SkillLoad {
  name: string
  /** 成功加载的内容；失败为 null */
  text: string | null
}

/** 把 skill 工具调用与结果按 callId 配对（无 callId 的旧日志按出现顺序配对） */
function skillLoads(toolCalls: readonly ToolCallRecord[], toolResults: readonly ToolResultRecord[], skillTool: string): SkillLoad[] {
  const resultsById = new Map<string, ToolResultRecord>()
  const unmatched: ToolResultRecord[] = []
  for (const r of toolResults) {
    if (r.callId) resultsById.set(r.callId, r)
    else if (r.name === skillTool) unmatched.push(r)
  }
  const loads: SkillLoad[] = []
  for (const call of toolCalls) {
    if (call.name !== skillTool) continue
    const result = call.callId ? resultsById.get(call.callId) : unmatched.shift()
    const ok = result !== undefined && SKILL_CONTENT.test(result.text)
    loads.push({ name: skillNameFromArgs(call.argsJson), text: ok && result ? result.text : null })
  }
  return loads
}

/**
 * 模型主动加载的 skill：工具名为 profile.skill_tool、参数 { name } 的调用；
 * 结果按 callId 关联，含 <skill_content 视为成功，内容取 sha256。
 */
export function extractLoadedSkills(toolCalls: readonly ToolCallRecord[], toolResults: readonly ToolResultRecord[], skillTool: string): LoadedSkill[] {
  return skillLoads(toolCalls, toolResults, skillTool).map((l) =>
    l.text === null ? { name: l.name, ok: false } : { name: l.name, ok: true, sha256: sha256(l.text) },
  )
}

function skillNameFromArgs(argsJson: string): string {
  try {
    const args = JSON.parse(argsJson) as unknown
    if (args && typeof args === 'object' && typeof (args as { name?: unknown }).name === 'string') return (args as { name: string }).name
  } catch {
    // 参数不是 JSON：原样记录，便于排查
  }
  return argsJson === '' ? '<unknown>' : `<unparsed:${argsJson.slice(0, 80)}>`
}

export const skillProbe: Probe<'skills'> = {
  key: 'skills',
  observe: (trace, profile) => extractLoadedSkills(trace.toolCalls, trace.toolResults, profile.skill_tool),
}

/** 注入文件所属 skill 名：`trade-documents.md` → trade-documents；`trade-documents/SKILL.md` → trade-documents */
function skillNameOfFile(file: string): string {
  const parts = file.split(/[\\/]/)
  return parts.length > 1 ? parts[0] : parts[0].replace(/\.[^.]+$/, '')
}

/**
 * 注入是否被 agent 看见：看本轮已加载的 skill 内容。
 * 改写（value 非空）命中改写文本即生效；删除（value 为空）要求原 key 不再出现。
 * 本轮没加载任何 skill 时返回 undefined（不可判，不是「未生效」）。
 */
export function extractInjectionsObserved(
  toolCalls: readonly ToolCallRecord[],
  toolResults: readonly ToolResultRecord[],
  skillTool: string,
  injections: readonly InjectionOp[],
): Record<string, boolean> | undefined {
  if (injections.length === 0) return undefined
  const loaded = skillLoads(toolCalls, toolResults, skillTool).filter((l) => l.text !== null)
  if (loaded.length === 0) return undefined
  const observed: Record<string, boolean> = {}
  for (const op of injections) {
    if (op.value !== '') {
      observed[op.id] = loaded.some((l) => (l.text as string).includes(op.value))
      continue
    }
    const named = loaded.filter((l) => l.name === skillNameOfFile(op.file))
    const scope = named.length > 0 ? named : loaded
    observed[op.id] = scope.every((l) => !(l.text as string).includes(op.key))
  }
  return observed
}

export const toolProbe: Probe<'tools'> = {
  key: 'tools',
  observe: (trace) => trace.toolCalls.map((c) => ({ name: c.name, args: c.argsJson })),
}

export const toolErrorProbe: Probe<'tool_errors'> = {
  key: 'tool_errors',
  observe: (trace) => trace.toolErrors,
}

export const usageProbe: Probe<'usage'> = {
  key: 'usage',
  observe: (trace) => ({ steps: trace.steps, tokens: trace.tokens }),
}

/** 反问（ask_user 工具调用）与 timed 自动放行信号 */
const ASK_USER_TOOL = 'ask_user'
const AUTO_RELEASE = /timed?.?(out)?|跳过|skip/i

export function extractAskUser(toolCalls: readonly ToolCallRecord[], toolResults: readonly ToolResultRecord[]): { count: number; auto: boolean } {
  const calls = toolCalls.filter((c) => c.name === ASK_USER_TOOL)
  if (calls.length === 0) return { count: 0, auto: false }
  const resultsById = new Map(toolResults.filter((r) => r.callId).map((r) => [r.callId as string, r]))
  const auto = calls.some((c) => {
    const r = c.callId ? resultsById.get(c.callId) : undefined
    return r !== undefined && AUTO_RELEASE.test(r.text)
  })
  return { count: calls.length, auto }
}

/** 依次运行全部探针，组装本轮观测（ask_user 并入工具探针、model 并入用量探针输出） */
export function observe(trace: TurnTrace, profile: Profile, injections: readonly InjectionOp[] = []): Observations {
  return {
    skills: skillProbe.observe(trace, profile),
    tools: toolProbe.observe(trace, profile),
    tool_errors: toolErrorProbe.observe(trace, profile),
    usage: usageProbe.observe(trace, profile),
    ask_user: extractAskUser(trace.toolCalls, trace.toolResults),
    model: trace.models?.[0] ?? null,
    ...(trace.harnessSession && trace.headerTools && trace.systemPrompt && {
      session: {...trace.harnessSession,tools_sha:toolsFingerprint(trace.headerTools).sha256,
        system_prompt_sha:sha256(trace.systemPrompt)},
    }),
    ...(trace.pluginContext && { plugin_context: trace.pluginContext }),
    ...(trace.models && trace.models.length > 1 && { conflicting_models: trace.models }),
    injections_observed: extractInjectionsObserved(trace.toolCalls, trace.toolResults, profile.skill_tool, injections),
  }
}

// ---------------------------------------------------------------- 会话级 header 观测（doc/18 §2.2）

export interface HeaderToolEntry { name: string; description?: unknown; parameters?: unknown }

/**
 * 从一段会话日志文本解析 request/header 的生效工具清单与 system/message 系统提示
 * （doc/18 §2.2）。`request/header` 每会话一帧、只随第 1 轮切出的日志出现——调用方
 * 传本轮 fresh 文本，返回 null 表示该段没有这些帧；会话级字段由 episode-runner
 * 取各轮第一个非空值。与 vendor 的 collectFromJsonl 吃同一段文本，vendor 零改动。
 */
export function parseSessionHeader(text: string, observePlugin = false): {
  tools: HeaderToolEntry[]; toolsPresent: boolean; toolConflict: boolean; systemPrompt: string
  pluginContext?: PluginContext[]
  priorTurns?: number
} | null {
  let priorTurns: number | undefined
  let pluginContext: PluginContext[] | undefined
  let tools: HeaderToolEntry[] | null = null
  let toolConflict = false
  let systemPrompt: string | null = null
  for (const line of text.split(/\r?\n/)) {
    if (line.trim() === '') continue
    let frame: { type?: unknown; data?: Record<string, unknown> }
    try {
      frame = JSON.parse(line)
    } catch {
      continue
    }
    if (frame.type === 'request/header') {
      const header = frame.data?.header as { tools?: unknown; evalPluginContext?: unknown; evalPriorTurns?: unknown } | undefined
      if (observePlugin && header?.evalPriorTurns !== undefined) {
        const count = header.evalPriorTurns
        if (priorTurns !== undefined || typeof count !== 'number' || !Number.isInteger(count) || count < 0) {
          throw new Error('模拟会话历史轮数重复或无效')
        }
        priorTurns = count
      }
      const t = header?.tools
      const context = header?.evalPluginContext
      if (observePlugin && context !== undefined) {
        if (pluginContext || !Array.isArray(context) ||
            !context.every(c => typeof c?.id === 'string' && typeof c.text === 'string')) {
          throw new Error('模拟插件上下文重复或格式无效')
        }
        pluginContext = context.map(c => ({id:c.id,sha256:sha256(c.text)}))
      }
      if (Array.isArray(t)) {
        const entries = t.filter(
          (x): x is HeaderToolEntry => !!x && typeof x === 'object' && typeof (x as HeaderToolEntry).name === 'string',
        )
        if (entries.length !== t.length || (tools && toolsFingerprint(tools).sha256 !== toolsFingerprint(entries).sha256)) {
          toolConflict = true
        }
        tools ??= entries
      } else if (t !== undefined) toolConflict = true
    } else if (frame.type === 'system/message') {
      // 同 assistant/message：文本在 data.message（string / ContentBlock[] / {content}）
      const s = extractText((frame.data as { message?: unknown } | undefined)?.message)
      if (typeof s === 'string' && s !== '') systemPrompt = s
    }
  }
  if (tools === null && systemPrompt === null && !toolConflict && !pluginContext) return null
  return { tools: tools ?? [], toolsPresent: tools !== null, toolConflict, systemPrompt: systemPrompt ?? '', pluginContext, priorTurns }
}

/** 工具清单指纹（doc/18 §2.2）：(name, description, parameters) 排序后规范化哈希；名称清单去重排序 */
export function toolsFingerprint(tools: readonly HeaderToolEntry[]): { sha256: string; names: string[] } {
  const payload = tools
    .map((t) => ({ name: t.name, description: t.description ?? null, parameters: t.parameters ?? null }))
    .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))
  return { sha256: sha256(canonicalJson(payload)), names: [...new Set(tools.map((t) => t.name))].sort() }
}
