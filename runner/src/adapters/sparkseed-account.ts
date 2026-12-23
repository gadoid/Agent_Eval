import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { parseDocument, stringify } from 'yaml'
import type { DshCommand } from '../vendor/dsh-kernel.js'
import { ConfigError } from '../profile.js'

const execute = promisify(execFile)
const gateway = 'https://elineai.21eline.com'
const services = {
  credentials: 'credentials-local',
  authorization: 'authorization',
  'deepseek-account': 'deepseek-account',
} as const

// 只切换内置服务的启用状态，保留发行包配置的身份、凭据存储和网关。
export type AccountSource = 'evaluation' | 'desktop'
const desktopHome = join(homedir(), '.sparkseed')

export function accountOverlay(source: AccountSource = 'evaluation'): string {
  return stringify(Object.keys(services).map(id => id === 'credentials' && source === 'desktop'
    ? { id, disabled: false, config: { dshHome: desktopHome } }
    : { id, disabled: false }))
}

interface Plugin {
  id: string
  name: string
  disabled?: boolean
  config?: Record<string, unknown>
}

export function checkAccountConfig(tree: Plugin[], source: AccountSource = 'evaluation'): void {
  const active = (id: string, suffix = id) => {
    const rows = tree.filter(x => x.id === id)
    const row = rows[0]
    if (rows.length !== 1 || row.name !== '@deepseek-ai/dsh-' + suffix ||
        (row.disabled !== undefined && row.disabled !== false)) {
      throw new ConfigError('SparkSeed 账号服务不可用：' + id)
    }
    return row.config ?? {}
  }
  for (const [id, name] of Object.entries(services)) active(id, name)
  const credentials = active('credentials', 'credentials-local')
  if (credentials.path !== undefined ||
      credentials.dshHome !== (source === 'desktop' ? desktopHome : undefined)) {
    throw new ConfigError('SparkSeed 账号目录与本次授权范围不一致')
  }
  const account = active('deepseek-account')
  const provider = active('llm-deepseek-account')
  if (active('agent-default-model').provider !== 'deepseek-account' ||
      [account.platformOrigin, account.inferenceOrigin, account.harnessOrigin, provider.baseURL]
        .some(url => url !== gateway)) {
    throw new ConfigError('SparkSeed 评测网关或账号提供方不匹配，未发送请求')
  }
}

export async function accountPromptPatch(dsh: DshCommand, profile: string, overlay: string,
  cwd: string, env: NodeJS.ProcessEnv, source: AccountSource): Promise<string> {
  let tree: Plugin[]
  try {
    const { stdout } = await execute(dsh.bin, [...dsh.prefixArgs, '--profile', profile,
      '--patch', overlay, '--dump-config'], { cwd, env, windowsHide: true, timeout: 30_000 })
    // 发行包中的 !!js 表达式仅作原文处理，禁止执行或打印合并配置。
    const document = parseDocument(stdout, { logLevel: 'silent' })
    if (document.errors.length) throw new Error()
    tree = document.toJS()
    if (!Array.isArray(tree) || tree.some(x => !x || typeof x.id !== 'string')) throw new Error()
  } catch {
    throw new ConfigError('无法核对 SparkSeed 合并配置，未发送请求')
  }
  checkAccountConfig(tree, source)
  // rc.5 不再提供 cwd 模板变量。只修复旧 evalmin 的已知后缀，保留原业务人设。
  const prompt = tree.find(x => x.id === 'system-prompt')?.config
  if (prompt?.personaSuffix !== 'Your working directory is {{cwd}}.') return ''
  if (typeof prompt.personaPrefix !== 'string' ||
      Object.keys(prompt).some(k => k !== 'personaPrefix' && k !== 'personaSuffix')) {
    throw new ConfigError('无法安全替换旧版 evalmin 的 cwd，请核对 system-prompt')
  }
  return stringify([{ id: 'system-prompt', name: '@deepseek-ai/dsh-system-prompt',
    config: { personaPrefix: prompt.personaPrefix, personaSuffix: 'Your working directory is ' + cwd + '.' } }])
}

export function accountFailure(stderr: string): { errorCode: string; error: string } | undefined {
  if (/ACCOUNT_QUOTA/.test(stderr)) {
    return { errorCode: 'account-quota', error: 'SparkSeed 账号余额不足或无可用资源包，请核对模型额度' }
  }
  if (/ACCOUNT_SIGN_IN_REQUIRED|ACCOUNT_TOKEN_INVALID/.test(stderr)) {
    return { errorCode: 'account-sign-in-required',
      error: 'SparkSeed 账号未授权或登录已失效，请检查评测 home 的登录状态和公司网关授权' }
  }
  if (/\b(?:401|403|AUTH|UNAUTHORIZED|FORBIDDEN)\b/i.test(stderr)) {
    return { errorCode: 'account-access-denied', error: 'SparkSeed 账号或网关拒绝访问，请核对模型权限' }
  }
  return undefined
}
