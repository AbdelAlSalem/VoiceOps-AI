import { randomUUID } from 'node:crypto'
import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { dirname, resolve } from 'node:path'
import { cwd } from 'node:process'
import { parseArgs, promisify } from 'node:util'

const root = resolve(process.env.VOICEOPS_BENCH_ROOT || cwd())
const require = createRequire(resolve(root, 'frontend', 'package.json'))
const { chromium } = require('@playwright/test')
const { values } = parseArgs({ options: {
  url: { type: 'string' }, out: { type: 'string' }, fixtures: { type: 'string' },
  turns: { type: 'string', default: '8' }, warmups: { type: 'string', default: '4' },
  mode: { type: 'string', default: 'ptt' }, 'turns-per-session': { type: 'string', default: '1' },
  channel: { type: 'string', default: 'msedge' }, model: { type: 'string' },
  cases: { type: 'string', default: 'all' },
} })
if (!values.url || !values.out || !values.fixtures) throw new Error('Provide --url, --out and --fixtures from the repository root.')
const url = new URL(values.url)
if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(url.hostname) || !url.port || ['8001', '5173'].includes(url.port)) {
  throw new Error('Use an isolated loopback API port. The production and dev-proxy ports are excluded.')
}
const turns = Number(values.turns)
const warmups = Number(values.warmups)
const perSession = Number(values['turns-per-session'])
if (![turns, warmups, perSession].every(Number.isInteger) || turns < 1 || warmups < 0 || perSession < 1 ||
    !['ptt', 'handsfree', 'mixed'].includes(values.mode) || !['all', 'rag', 'tools'].includes(values.cases)) {
  throw new Error('Invalid number of turns, warmups, session length, listening mode or case group.')
}
const cases = [
  { id: 'en-rag', language: 'en', group: 'rag', text: 'How much is a dental consultation?' },
  { id: 'ar-rag', language: 'ar', group: 'rag', text: 'كَمْ تَبْلُغُ تَكْلِفَةُ اسْتِشَارَةِ الْأَسْنَانِ؟' },
  { id: 'en-slots', language: 'en', group: 'tools', text: 'Check available dental appointments in the afternoon.' },
  { id: 'ar-slots', language: 'ar', group: 'tools', text: 'أُرِيدُ مَوَاعِيدَ الْأَسْنَانِ الْمُتَاحَةَ فِي فَتْرَةِ بَعْدَ الظُّهْرِ.' },
]
const selectedCases = cases.filter(item => values.cases === 'all' || item.group === values.cases)
async function getFixtures() {
  if (existsSync(values.fixtures)) return JSON.parse(await readFile(values.fixtures, 'utf-8'))
  const python = process.env.VOICEOPS_BROWSER_PYTHON || resolve(root, '.venv-v2', 'Scripts', 'python.exe')
  const code = [
    'import asyncio, base64, json, sys',
    'from backend.app.audio.speech import SpeechService',
    'from backend.app.core.config import Settings',
    'async def fixtures():',
    '    settings = Settings()',
    '    speech = SpeechService(settings)',
    '    cases = json.loads(sys.argv[1])',
    '    audio = {c["id"]: base64.b64encode(await speech.synthesize(c["text"], c["language"])).decode() for c in cases}',
    '    print(json.dumps({"cases": cases, "voices": {"en": settings.voice_en, "ar": settings.voice_ar}, "audio": audio}))',
    'asyncio.run(fixtures())',
  ].join('\n')
  const { stdout } = await promisify(execFile)(python, ['-X', 'utf8', '-c', code, JSON.stringify(cases)], { cwd: root, maxBuffer: 12 * 1024 * 1024 })
  const fixtures = JSON.parse(stdout.trim())
  await mkdir(dirname(resolve(values.fixtures)), { recursive: true })
  await writeFile(values.fixtures, JSON.stringify(fixtures) + '\n')
  return fixtures
}

function instrumentBrowser(audio) {
  let current = null
  const addAudio = AudioBufferSourceNode.prototype.start
  let fixtureContext
  window.voiceopsBench = {
    arm(id, mode) { current = { id, mode, events: {}, tools: [], errors: [], state: 'armed' } },
    read() { return current },
    play: null,
  }
  navigator.mediaDevices.getUserMedia = async () => {
    if (fixtureContext) await fixtureContext.close()
    const context = new AudioContext()
    fixtureContext = context
    await context.resume()
    const destination = context.createMediaStreamDestination()
    window.voiceopsBench.play = async () => {
      const bytes = Uint8Array.from(atob(audio[current.id]), letter => letter.charCodeAt(0))
      const offline = new OfflineAudioContext(1, 16000, context.sampleRate)
      const buffer = await offline.decodeAudioData(bytes.buffer)
      const node = context.createBufferSource()
      node.buffer = buffer
      node.connect(destination)
      await new Promise(resolve => {
        node.onended = () => {
          current.events.fixtureEnd = performance.now()
          node.disconnect()
          resolve()
        }
        current.events.fixtureStart = performance.now()
        addAudio.call(node)
      })
    }
    return destination.stream
  }
  const NativeWebSocket = window.WebSocket
  window.WebSocket = class extends NativeWebSocket {
    constructor(...args) {
      super(...args)
      this.addEventListener('message', ({ data }) => {
        if (!current || typeof data !== 'string') return
        let event
        try { event = JSON.parse(data) } catch { return }
        if (event.type === 'state' && event.state === 'recording') current.turn = event.turn_id
        if (event.turn_id && current.turn && current.turn !== event.turn_id) return
        const now = performance.now()
        if (event.type === 'state' && event.state === 'transcribing') {
          current.turn = event.turn_id
          current.events.endpoint = now
          current.state = 'processing'
        }
        if (event.type === 'transcript') { current.transcript = event.text; current.detected = event.language }
        if (event.type === 'tool') current.tools.push({ name: event.name, code: event.result?.code, slots: (event.result?.data?.slots || []).map(slot => ({ department: slot.department, period: slot.period })) })
        if (event.type === 'final') {
          current.answer = event.text
          current.sources = (event.sources || []).map(source => source.filename || source.name)
          current.events.final = now
        }
        if (event.type === 'audio') current.events.firstAudio ??= now
        if (event.type === 'metrics') current.metrics = event.metrics
        if (event.type === 'error') current.errors.push(event.message || event.error || 'Voice socket error')
        if (event.type === 'state' && ['idle', 'listening'].includes(event.state) && (current.events.final || current.errors.length)) {
          current.state = 'completed'
        }
      })
    }
    send(data) {
      if (current && typeof data === 'string') {
        try {
          const command = JSON.parse(data)
          if (command.type === 'record_end') current.events.submit = performance.now()
        } catch { /* Preserve WebSocket behavior for any non-JSON message. */ }
      }
      return super.send(data)
    }
  }
  AudioBufferSourceNode.prototype.start = function (...args) {
    const sample = current
    if (!sample || sample.events.firstRendered != null) return addAudio.apply(this, args)
    const analyser = this.context.createAnalyser()
    analyser.fftSize = 256
    this.connect(analyser)
    const pcm = new Float32Array(analyser.fftSize)
    let ended = false
    this.addEventListener('ended', () => { ended = true; this.disconnect(analyser) }, { once: true })
    const result = addAudio.apply(this, args)
    sample.events.playbackScheduled ??= performance.now()
    const measure = () => {
      if (ended || sample !== current || sample.events.firstRendered != null) return
      analyser.getFloatTimeDomainData(pcm)
      if (pcm.some(value => Math.abs(value) >= 0.001)) sample.events.firstRendered = performance.now()
      else requestAnimationFrame(measure)
    }
    requestAnimationFrame(measure)
    return result
  }
}

function checkTrial(sample, scenario, meta) {
  const times = sample.events
  const submit = scenario.mode === 'ptt' ? times.submit : times.fixtureEnd
  const duration = (from, to) => typeof from === 'number' && typeof to === 'number' && to >= from ? Math.round((to - from) * 10) / 10 : null
  const sources = sample.sources || []
  const answer = sample.answer || ''
  const grounded = sources.includes('dental-fees.md') && /150|١٥٠|one hundred fifty|one hundred and fifty|مئة وخمسين|مائة وخمسين/i.test(answer)
  const tool = sample.tools.some(item => item.name === 'get_available_appointments' && item.code === 'availability' && item.slots.length > 0 && item.slots.every(slot => slot.department === 'dental' && slot.period === 'afternoon'))
  const objective = scenario.group === 'rag' ? grounded : tool
  const latency = duration(submit, times.firstRendered)
  const errors = [...sample.errors]
  if (sample.detected !== scenario.language) errors.push('Speech-language detection differed from the fixture')
  if (!objective) errors.push(scenario.group === 'rag' ? 'Missing expected fee and source citation' : 'Missing successful availability lookup')
  if (latency == null) errors.push('First browser audio render unavailable')
  return {
    ...meta, id: scenario.id, mode: scenario.mode, language: scenario.language, group: scenario.group,
    passed: errors.length === 0, errors, transcript: sample.transcript, answer, sources, tools: sample.tools,
    first_browser_render_ms: latency, first_browser_payload_ms: duration(submit, times.firstAudio),
    browser_render_startup_ms: duration(times.firstAudio, times.firstRendered),
    first_browser_schedule_ms: duration(submit, times.playbackScheduled), endpoint_observed_ms: duration(submit, times.endpoint),
    metrics: sample.metrics || {},
  }
}

function percentiles(values) {
  const sorted = values.filter(Number.isFinite).sort((a, b) => a - b)
  if (!sorted.length) return { n: 0, p50: null, p95: null }
  const percentile = p => {
    const index = (sorted.length - 1) * p
    const whole = Math.floor(index)
    return Math.round((sorted[whole] + (sorted[Math.ceil(index)] - sorted[whole]) * (index - whole)) * 10) / 10
  }
  return { n: sorted.length, p50: percentile(0.5), p95: percentile(0.95) }
}

const fixtureSet = await getFixtures()
if (selectedCases.some(item => fixtureSet.cases.find(fixture => fixture.id === item.id)?.text !== item.text || !fixtureSet.audio[item.id])) {
  throw new Error('Fixture definitions do not match this benchmark. Use a new fixture output path and reuse it for each candidate.')
}
const browser = await chromium.launch({ channel: values.channel === 'bundled' ? undefined : values.channel })
const context = await browser.newContext({ baseURL: url.origin })
const results = []
const contact = 'demo-browser-bench-' + randomUUID().slice(0, 8)
let page, session, activeMode, activeTurn
const stop = async () => {
  if (session) {
    const active = session
    session = undefined
    await context.request.post('/api/conversations/' + active.id + '/end', { data: { token: active.token } })
    await context.request.delete('/api/conversations/' + active.id)
  }
  if (page) { await page.close(); page = undefined }
}
async function begin(mode) {
  activeMode = mode; activeTurn = 0
  page = await context.newPage()
  await page.addInitScript(instrumentBrowser, fixtureSet.audio)
  await page.goto('/studio')
  await page.getByRole('combobox', { name: 'Demo contact', exact: true }).selectOption(contact)
  await page.getByRole('combobox', { name: 'Language', exact: true }).selectOption('auto')
  await page.getByRole('combobox', { name: 'Voice', exact: true }).selectOption('auto')
  await page.getByRole('combobox', { name: 'Listening mode', exact: true }).selectOption(mode)
  if (values.model) await page.getByRole('combobox', { name: 'Model', exact: true }).selectOption(values.model)
  const created = page.waitForResponse(response => response.url().endsWith('/api/conversations') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Start conversation' }).click()
  const response = await created
  if (!response.ok()) throw new Error('Conversation creation failed with HTTP ' + response.status())
  session = await response.json()
  if (mode === 'handsfree') {
    await page.getByRole('button', { name: 'Enable microphone' }).click()
    await page.getByRole('button', { name: 'Stop listening' }).waitFor()
    await page.getByRole('heading', { name: 'Listening', exact: true }).waitFor()
  }
}
try {
  const version = await context.request.get('/openapi.json')
  if (!version.ok() || (await version.json()).info.title !== 'VoiceOps AI') throw new Error('Isolated server is not VoiceOps AI.')
  const added = await context.request.post('/api/contacts', { data: { id: contact, name: 'Browser benchmark fixture', language: 'auto', tags: ['benchmark'] } })
  if (!added.ok()) throw new Error('Benchmark contact setup failed with HTTP ' + added.status())
  for (let index = 0; index < warmups + turns; index += 1) {
    const scenario = selectedCases[(index < warmups ? index : index - warmups) % selectedCases.length]
    const sessionTurn = (index < warmups ? index : index - warmups) % perSession
    const mode = values.mode === 'mixed' ? (Math.floor((index < warmups ? index : index - warmups) / selectedCases.length) % 2 ? 'handsfree' : 'ptt') : values.mode
    const phase = index < warmups ? 'primer' : 'measured'
    let trial
    try {
      if (sessionTurn === 0 || !session || activeMode !== mode) { await stop(); await begin(mode) }
      await page.evaluate(({ id, mode }) => window.voiceopsBench.arm(id, mode), { id: scenario.id, mode })
      if (mode === 'ptt') {
        await page.getByRole('button', { name: 'Record a turn' }).click()
        await page.getByRole('heading', { name: 'Recording', exact: true }).waitFor()
      }
      await page.evaluate(() => window.voiceopsBench.play())
      if (mode === 'ptt') {
        // Give the worklet one complete 20 ms frame after the fixture ended.
        await page.waitForTimeout(30)
        await page.getByRole('button', { name: 'Finish recording' }).click()
      }
      await page.waitForFunction(() => {
        const sample = window.voiceopsBench?.read()
        return sample?.state === 'completed' && (sample.events.firstRendered != null || sample.errors.length)
      }, undefined, { timeout: 180000 })
      const buffered = await page.evaluate(() => window.voiceopsBench.read())
      trial = checkTrial(buffered, { ...scenario, mode }, { index, session_turn: ++activeTurn, phase })
      if (!trial.passed) await stop()
      else await page.getByRole('heading', { name: mode === 'ptt' ? 'Ready for input' : 'Listening', exact: true }).waitFor({ timeout: 60000 })
    } catch (error) {
      trial = { index, id: scenario.id, language: scenario.language, group: scenario.group, mode, phase, passed: false,
        errors: [String(error.message || error).split('\n')[0]] }
      await stop()
    }
    results.push(trial)
    console.log(JSON.stringify(trial))
  }
} finally {
  await stop()
  await browser.close()
}
const measured = results.filter(row => row.phase === 'measured')
const measurements = ['first_browser_render_ms', 'first_browser_payload_ms', 'browser_render_startup_ms', 'endpoint_observed_ms']
const summarize = rows => Object.fromEntries(measurements.map(metric => [metric, percentiles(rows.map(row => row[metric]))]))
const summary = summarize(measured.filter(row => row.passed))
const all_timings = summarize(measured)
const groups = Object.fromEntries([...new Set(measured.map(row => row.language + '/' + row.group + '/' + row.mode))].map(group => {
  const rows = measured.filter(row => row.language + '/' + row.group + '/' + row.mode === group)
  return [group, { turns: rows.length, errors: rows.filter(row => !row.passed).length, first_browser_render_ms: percentiles(rows.filter(row => row.passed).map(row => row.first_browser_render_ms)) }]
}))
await mkdir(dirname(resolve(values.out)), { recursive: true })
await writeFile(values.out, JSON.stringify({ server: url.origin, channel: values.channel, fixtures: values.fixtures, voices: fixtureSet.voices,
  measurement: 'First non-silent Web Audio analyser sample observed in the browser, timed from PTT submit or synthetic hands-free fixture end',
  turns: measured.length, errors: measured.filter(row => !row.passed).length, summary, all_timings, groups, results }, null, 2) + '\n')
if (measured.some(row => !row.passed)) process.exitCode = 1
