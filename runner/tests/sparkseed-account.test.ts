import { describe, expect, it } from 'vitest'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { homedir, tmpdir } from 'node:os'
import { join } from 'node:path'
import { parse, stringify } from 'yaml'
import { parseProfile } from '../lib/profile.js'
import { DshAdapter } from '../lib/adapters/dsh-cli.js'
import { accountFailure, accountOverlay, checkAccountConfig } from '../lib/adapters/sparkseed-account.js'
import { collectFromJsonl } from '../lib/vendor/collector.js'
import { runEpisode } from '../lib/episode-runner.js'
import { natural } from '../lib/interventions/index.js'

const gateway = 'https://elineai.21eline.com'
function config() {
  return [
    {id:'credentials',name:'@deepseek-ai/dsh-credentials-local',disabled:false},
    {id:'authorization',name:'@deepseek-ai/dsh-authorization',disabled:false},
    {id:'deepseek-account',name:'@deepseek-ai/dsh-deepseek-account',disabled:false,
     config:{platformOrigin:gateway,inferenceOrigin:gateway,harnessOrigin:gateway}},
    {id:'llm-deepseek-account',name:'@deepseek-ai/dsh-llm-deepseek-account',config:{baseURL:gateway}},
    {id:'agent-default-model',name:'@deepseek-ai/dsh-agent-default-model',config:{provider:'deepseek-account'}},
    {id:'system-prompt',name:'@deepseek-ai/dsh-system-prompt',
     config:{personaPrefix:'原业务人设\n',personaSuffix:'Your working directory is {{cwd}}.'}},
  ]
}

describe('SparkSeed Headless 原生账号', () => {
  it('优先按 turn/end 识别额度不足，不透传网关消息，后续回合不继承错误', () => {
    const frame = JSON.stringify({type:'turn/end',data:{reason:{kind:'error',
      error:{code:'ACCOUNT_QUOTA',status:429,message:'private-test-marker'}}}})
    const trace = collectFromJsonl(frame)
    expect(accountFailure(trace.turnErrorCode!)?.errorCode).toBe('account-quota')
    expect(JSON.stringify(trace)).not.toContain('private-test-marker')
    expect(collectFromJsonl(frame+'\n{"type":"turn/end","data":{"reason":{"kind":"completed"}}}').turnErrorCode).toBeUndefined()
  })
  it('默认不启用，显式配置只接受独立 home 和账号提供方', () => {
    expect(parseProfile('id: legacy').dsh.auth).toBeUndefined()
    expect(()=>parseProfile('id: a\ndsh: {auth: literal}')).toThrow(/dsh.auth/)
    expect(()=>parseProfile('id: a\ndsh: {auth: sparkseed-account}')).toThrow(/dsh.home/)
    const dsh = {auth:'sparkseed-account', home:tmpdir()}
    expect(()=>parseProfile(stringify({id:'a',dsh:{...dsh,home:join(homedir(),'.sparkseed')}}))).toThrow(/独立评测目录/)
    expect(()=>parseProfile(stringify({id:'a',dsh,model_provider:'other'}))).toThrow(/提供方/)
    expect(()=>parseProfile(stringify({id:'a',dsh:{...dsh,env:{API_KEY:'test-only'}}}))).toThrow(/凭据/)
  })
  it('会话补丁只包含三个开关', () => {
    expect(parse(accountOverlay())).toEqual(['credentials','authorization','deepseek-account']
      .map(id=>({id,disabled:false})))
    checkAccountConfig(config())
  })
  it('桌面授权仅作用于凭据插件，不可回退到其他账号目录', () => {
    const patch = parse(accountOverlay('desktop'))
    expect(patch.filter((p:{config?:unknown})=>p.config).map((p:{id:string})=>p.id)).toEqual(['credentials'])
    const tree = config().map(x => ({ ...x, ...patch.find((p:{id:string})=>p.id===x.id) }))
    checkAccountConfig(tree, 'desktop')
    expect(()=>checkAccountConfig(tree)).toThrow(/目录/)
    expect(()=>checkAccountConfig(config(),'desktop')).toThrow(/目录/)
    tree[0].config.path = 'other'
    expect(()=>checkAccountConfig(tree,'desktop')).toThrow(/目录/)
  })
  it('拒绝缺失、重复、禁用或替换服务', () => {
    expect(()=>checkAccountConfig(config().slice(1))).toThrow()
    expect(()=>checkAccountConfig([...config(),config()[0]])).toThrow()
    const tree = config()
    tree[0].disabled = true
    expect(()=>checkAccountConfig(tree)).toThrow()
    tree[0].disabled = false
    tree[0].name = 'other'
    expect(()=>checkAccountConfig(tree)).toThrow()
  })
  it('网关漂移应阻断', () => {
    const tree = config()
    tree[3].config!.baseURL = gateway+'.invalid'
    expect(()=>checkAccountConfig(tree)).toThrow(/网关/)
  })
  it.each([['ACCOUNT_QUOTA 429','account-quota'],
           ['429','rate-limited'],
           ['ACCOUNT_SIGN_IN_REQUIRED','account-sign-in-required'],
           ['403','account-access-denied']])('账号错误 %s 不泄漏原始 stderr', async (code, expected) => {
    const dir = await mkdtemp(join(tmpdir(),'sparkseed-auth-'))
    const oldHome = process.env.DSH_HOME
    try {
      const script = join(dir,'fake.mjs')
      await writeFile(script, [
        "if(process.env.DSH_HOME!=="+JSON.stringify(dir)+")process.exit(2)",
        "if(process.argv.includes('--version')) console.log('0.2.2-rc.5')",
        "else if(process.argv.includes('--dump-config')) console.log("+JSON.stringify(stringify(config()))+")",
        "else { console.error('"+code+" test-only-sensitive-value');process.exit(1) }"
      ].join('\n'))
      const profile = parseProfile(stringify({id:'test',dsh:{auth:'sparkseed-account',home:dir,
        bin:'"'+process.execPath+'" "'+script+'"'}}))
      const adapter = new DshAdapter(profile)
      const workspace = join(dir,'work')
      const record = await runEpisode({runId:'test',row:{uid:'test#0',case_id:'test',variant_index:0,
        dim:'测试',turns:[{role:'user',content:'问题'}]}, mode:'natural',trial:1,
        intervention:natural,plan:{ok:true,forcedSkills:[]},runDir:dir,workspace},{adapter,profile})
      expect(record.error_code).toBe(expected)
      expect(JSON.stringify(record)).not.toContain('test-only-sensitive-value')
      const overlay = parse(await readFile(join(dir,'overlay.patch.yml'),'utf8'))
      expect(overlay.find((x:{id:string})=>x.id==='system-prompt').config)
        .toEqual({personaPrefix:'原业务人设\n',personaSuffix:'Your working directory is '+workspace+'.'})
      expect(process.env.DSH_HOME).toBe(oldHome)
    } finally {
      await rm(dir,{recursive:true,force:true})
    }
  })
})
