import { chromium } from '../runner/node_modules/playwright/index.mjs'
import assert from 'node:assert/strict'
import {pathToFileURL} from 'node:url'
import {readFileSync} from 'node:fs'
import {execFileSync} from 'node:child_process'
const browser=await chromium.launch({channel:'msedge',headless:true})
try{
const page=await browser.newPage()
page.setDefaultTimeout(5000)
const errors=[]
page.on('pageerror',e=>errors.push(e.message))
for(const [name,n,diff] of [['full',6,2],['customer',2,0],['behavior',4,0],['reasoning',4,2],['legacy',6,2]]){
 const profile=name+'@1'
 const file=name==='legacy'?'m96-smoke.html':'m97-'+profile+'.html'
 if(name!=='legacy')execFileSync('python',['-B','-m','experiments.calibration97','--profile',profile])
 if(name==='legacy'){
   const html=execFileSync('python',['-B','-c','from experiments.calibration96 import packet,render;print(render(packet()))'],{env:{...process.env,PYTHONIOENCODING:'utf-8'}})
   await page.goto('about:blank')
   await page.setContent(html.toString())
 }else await page.goto(pathToFileURL('archive/calibration/'+file).href)
 assert.deepEqual(errors,[])
 assert.equal(await page.locator('select').count(),n)
 assert(await page.locator('#reveal').isDisabled())
 for(const s of await page.locator('select').all())await s.selectOption('0')
 for(const t of await page.locator('textarea').all())await t.fill('UI smoke check')
 await page.click('#reveal')
 assert.equal(await page.locator('mark').count(),diff)
 const pending=page.waitForEvent('download',{timeout:5000})
 await page.click('#save')
 const path=await (await pending).path()
 const data=JSON.parse(readFileSync(path))
 if(name==='legacy')assert.equal(data.reviews[0].labels.length,3)
 else {
  const result=JSON.parse(execFileSync('python',['-B','-m','experiments.calibration97','--profile',profile,'--replay',path],{env:{...process.env,PYTHONIOENCODING:'utf-8'}}))
  assert.equal(result.length,n)
  assert.equal(result.filter(r=>r.state==='different').length,diff)
  assert.equal(result.filter(r=>r.state==='unreferenced').length,name==='behavior'?4:0)
 }
 for(const width of [390,1200]){
  await page.setViewportSize({width,height:860})
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 }
 console.log(name,'ok')
}
assert.deepEqual(errors,[])
}finally{await browser.close()}
