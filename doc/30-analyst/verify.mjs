import { createRequire } from 'node:module'
import { strict as assert } from 'node:assert'
const { chromium } = createRequire(new URL('../../runner/package.json', import.meta.url))('playwright-core')
const browser = await chromium.launch({headless:true})
try{
  const page=await browser.newPage()
  page.setDefaultTimeout(3500)
  const errors=[]
  page.on('pageerror',error=>errors.push(error.message))
  const base='http://127.0.0.1:8797'
  await page.goto(base+'/')
  await page.locator('#mode').getByText(/本机模拟/).waitFor()
  await page.click('#ask')
  await page.locator('#log').getByText(/再次检索/).waitFor()
  await page.reload()
  await page.locator('#log article').waitFor()
  await page.fill('#question','如何调整追问？')
  await page.click('#ask')
  await page.locator('#log article').nth(1).waitFor()
  await page.click('#toDraft')
  assert((await page.inputValue('#extra')).includes('逐条引用'))
  assert((await page.textContent('#suggestion')).startsWith(await page.textContent('#original')))
  const old=await page.inputValue('#threads')
  await page.click('#newThread')
  await page.locator('#log article').first().waitFor({state:'detached'})
  await page.selectOption('#threads',old)
  await page.locator('#log article').nth(1).waitFor()
  const denied=await page.request.post(base+'/discussion',{headers:{Origin:'https://example.invalid'},data:{action:'open'}})
  assert.equal(denied.status(),403)
  assert.deepEqual(errors,[])
  console.log('PASS 模拟提问、刷新恢复、二轮追问、草案交接、新讨论隔离、跨域拒绝')
}finally{await browser.close()}
