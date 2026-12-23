// 只调用编译和编号函数。没有运行 Agent、创建队列或重试入口。
import { readFile } from 'node:fs/promises'
import { isDeepStrictEqual } from 'node:util'
import C from '../31-calibration/experiment.js'
import { episodeId } from '../../runner/lib/episode-runner.js'

const supplied = process.argv[2] ? JSON.parse(await readFile(process.argv[2], 'utf8')) : null
const draft = C.example()
if (supplied) draft.candidate = supplied.design.factor.candidate
const plan = await C.compile(draft,supplied ? supplied.design.runtime.trials : 4)
if (supplied && !isDeepStrictEqual(supplied, plan)) throw Error('预览与重编译结果不一致')
const ids = plan.blocks.flatMap(block => block.samples.map(sample => ({
  sample:sample.sample_id,
  legacy:episodeId(plan.design.uid,'natural',block.trial)
})))
console.log(JSON.stringify({design:plan.design,plan_id:plan.plan_id,
  ids,samples:new Set(ids.map(i=>i.sample)).size,
  legacy_keys:new Set(ids.map(i=>i.legacy)).size,first_key:ids[0].legacy}))
