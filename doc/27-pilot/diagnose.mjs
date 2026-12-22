// 只读复验会话的最终错误码，绝不输出原始事件、网关消息或请求头。
import { readFile } from 'node:fs/promises'
import { join, resolve, sep } from 'node:path'
import { strict as assert } from 'node:assert'
import { collectFromJsonl } from '../../runner/lib/vendor/collector.js'
import { decodeZstdLog } from '../../runner/lib/vendor/zstd.js'
import { accountFailure } from '../../runner/lib/adapters/sparkseed-account.js'

const dir = resolve(process.argv[2])
const record = JSON.parse(await readFile(join(dir, 'record.json'), 'utf8'))
const path = resolve(record.artifacts.session_log)
assert(path.startsWith(join(dir, 'session') + sep))
const data = await readFile(path)
const trace = collectFromJsonl(path.endsWith('.zstd') ? decodeZstdLog(data) : data.toString('utf8'))
const failure = accountFailure(trace.turnErrorCode ?? '')
console.log(JSON.stringify({errorCode:failure?.errorCode ?? null}))
