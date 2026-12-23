// 离线交互回归。只打开本地页面，禁止远程访问。
import { createRequire } from 'node:module'
import { strict as assert } from 'node:assert'
import { readFile } from 'node:fs/promises'
const { chromium } = createRequire(new URL('../../runner/package.json', import.meta.url))('playwright-core')
const browser = await chromium.launch({headless:true})
const url = new URL('../29-Agent_Eval-M6独立溯源与校准.html',import.meta.url).href
const errors = []
try {
  const page = await browser.newPage({acceptDownloads:true})
  page.on('pageerror',e=>errors.push(e.message))
  await page.route(/^https?:/, route=>{ errors.push('remote request'); return route.abort() })
  page.setDefaultTimeout(4000)
  async function download(button) {
    const [file] = await Promise.all([page.waitForEvent('download'), page.click(button)])
    return JSON.parse(await readFile(await file.path(),'utf8'))
  }
  await page.goto(url)
  for(const width of [1360,390]){
    await page.setViewportSize({width,height:950})
    for (const [i,expected] of ['C2 采信','内部控制上的最晚','kb_search','4061'].entries()){
      await page.locator('#tabs button').nth(i).click()
      assert((await page.textContent('#evidence')).includes(expected))
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    if(process.env.M6_PREVIEW && width===1360){
      await page.locator('#tabs button').first().click()
      await page.screenshot({path:process.env.M6_PREVIEW})
    }
  }
  await page.selectOption('#topic','2')
  assert((await page.textContent('#answer')).includes('再次检索'))
  const note='<img src=x> 私有讨论内容'
  await page.fill('#note',note)
  await page.selectOption('#topic','1')
  assert.equal(await page.inputValue('#note'),'')
  await page.selectOption('#topic','2')
  assert.equal(await page.inputValue('#note'),note)
  await page.click('#add')
  const discussion = await download('#save')
  assert.deepEqual(discussion.notes,[{topic:2,text:note}])
  await page.reload()
  const upload = body => page.setInputFiles('#load',{name:'notes.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify(body))})
  await upload(discussion)
  await page.waitForSelector('#thread p')
  assert.equal(await page.locator('#thread img').count(),0)
  await upload({...discussion,snapshot_id:'wrong'})
  await page.getByText(/版本不匹配/).waitFor()
  assert.equal(await page.locator('#thread p').count(),1)
  for (const i of ['0','1','2']){
    await page.selectOption('#strategy',i)
    assert((await page.innerText('#suggestion')).startsWith(await page.innerText('#original')))
  }
  await page.fill('#extra',' ')
  assert(await page.isDisabled('#draft'))
  await page.fill('#extra','请核对出处。')
  await page.selectOption('#strategy','0')
  await page.selectOption('#strategy','2')
  assert.equal(await page.inputValue('#extra'),'请核对出处。')
  const draft = await download('#draft')
  assert(!JSON.stringify(draft).includes('私有讨论内容'))
  assert.equal(draft.snapshot_id,discussion.snapshot_id)
  assert.equal(draft.executable,false)
  assert.equal(draft.base_group,'B')
  assert.equal(draft.candidate,draft.control+'\n请核对出处。')
  assert.deepEqual(errors,[])
  console.log('PASS  窄屏与桌面、四类证据、批注往返、跨版本拒绝、草案分离、无远程请求')
} finally {
  await browser.close()
}
