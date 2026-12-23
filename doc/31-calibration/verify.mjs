import { strict as assert } from 'node:assert'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import C from './experiment.js'
const draft=C.example()
const p=await C.compile(draft)
assert.deepEqual(p,await C.compile(draft))
assert.equal(p.executable,false)
assert.equal(new Set(p.blocks.flatMap(b=>b.samples.map(s=>s.sample_id))).size,8)
assert.deepEqual(p.blocks.map(b=>b.samples[0].group),['control','candidate','control','candidate'])
assert.notEqual((await C.compile(draft,2)).plan_id,p.plan_id)
assert.notEqual((await C.compile({...draft,candidate:draft.candidate+'。'})).plan_id,p.plan_id)
assert((await C.compile({...draft,candidate:draft.candidate+' T+5'})).possible_answer_hint)
for(const change of [{control:'其他'}, {snapshot_id:'other'}, {base_group:'A'}, {executable:true}, {notes:[]},
  {candidate:draft.control+'\n '},{candidate:'覆盖'}, {runtime:{...draft.runtime,model:'other'}}]){
  await assert.rejects(C.compile({...draft,...change}))
}
for(const n of [0,1.5,101])await assert.rejects(C.compile(draft,n))
const sim=s=>C.compare(p,C.simulate(p,s))
assert.equal(sim('improve').X1.delta_pp,-50)
assert.equal(sim('reverse').X1.delta_pp,50)
assert.equal(sim('refuse').abstention.delta_pp,100)
assert.equal(sim('refuse').F1.delta_pp,-25)
assert.equal(sim('missing').X1.delta_pp,null)
const rows=C.simulate(p,'improve')
rows[0].X1=null
assert.equal(C.compare(p,rows).X1.valid,3)
assert.equal(C.compare(p,rows).F1.valid,4)
assert.equal(C.compare(p,rows.slice(1)).F1.valid,3)
assert.throws(()=>C.compare(p,[...rows,rows[1]]))
for(const change of [{synthetic:false},{group:'candidate'},{plan_id:'wrong'},{X1:3}])
  assert.throws(()=>C.compare(p,[{...rows[0],...change}]))
console.log('PASS 计划复现、单因素约束、指标分母、错组与跨计划拒绝')
const { chromium } = createRequire(new URL('../../runner/package.json',import.meta.url))('playwright-core')
const browser=await chromium.launch({headless:true})
try {
  const page=await browser.newPage()
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.setDefaultTimeout(4000)
  const download=async sel=>{
    const [f]=await Promise.all([page.waitForEvent('download'),page.click(sel)])
    return JSON.parse(await readFile(await f.path(),'utf8'))
  }
  await page.goto(new URL('../29-Agent_Eval-M6独立溯源与校准.html',import.meta.url).href)
  await page.fill('#extra','请分别说明原文及适用条件。')
  const real=await download('#draft')
  await page.goto(new URL('../31-Agent_Eval-M8校准实验与效果验证.html',import.meta.url).href)
  await page.waitForSelector('#download:enabled')
  const upload=x=>page.setInputFiles('#file',{name:'m7.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(x))})
  await upload(real)
  await page.getByText('请分别说明原文及适用条件。',{exact:true}).waitFor()
  await page.selectOption('#trials','2')
  await page.getByText(/2 对　·　4 个/).waitFor()
  await page.selectOption('#scenario','refuse')
  assert((await page.textContent('#reason')).includes('全部拒答'))
  assert.deepEqual(await download('#download'),await C.compile(real,2))
  for(const width of [390,1360]){
    await page.setViewportSize({width,height:930})
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  }
  await upload({...real,executable:true})
  await page.getByText(/无法生成计划/).waitFor()
  assert(await page.isDisabled('#download'))
  if(process.argv.includes('--demo')){
    await page.goto('http://127.0.0.1:8797/')
    await page.getByText('本机模拟 · 0 模型用量',{exact:true}).waitFor()
    await page.click('#ask')
    await page.click('#toDraft')
    const proposal=await download('#draft')
    assert(proposal.candidate.endsWith(await page.inputValue('#extra')))
    await page.goto(new URL('../31-Agent_Eval-M8校准实验与效果验证.html',import.meta.url).href)
    await upload(proposal)
    await page.getByText('m7.json',{exact:true}).waitFor()
    assert.deepEqual(await download('#download'),await C.compile(proposal))
    console.log('PASS M7 本地模拟回复 → 导出建议 → M8 待审计划')
  }
  assert.deepEqual(errors,[])
  console.log('PASS 草案实际导出、浏览器导入与重编译、异常清空、桌面与窄屏')
}finally{await browser.close()}
