// 复用 M8 的冻结模板，从唯一可变输入重新编译，不接受外部编号或控制参数。
import C from '../doc/31-calibration/experiment.js'
const chunks = []
for await (const chunk of process.stdin) chunks.push(chunk)
const {candidate,trials} = JSON.parse(Buffer.concat(chunks).toString('utf8'))
const draft = C.example()
if (candidate !== undefined) draft.candidate = candidate
console.log(JSON.stringify(await C.compile(draft,trials)))
