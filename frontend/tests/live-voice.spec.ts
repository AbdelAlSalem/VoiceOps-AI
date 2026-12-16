import { expect, test } from '@playwright/test'
import { execFile } from 'node:child_process'
import { resolve } from 'node:path'
import { promisify } from 'node:util'

const execFileAsync = promisify(execFile)
const root = resolve(process.cwd(), '..')
const enabled = process.env.VOICEOPS_LIVE_BROWSER === '1'
let fixtures: Record<'en' | 'ar', string>

test.describe('local models through browser voice capture and playback', () => {
  test.skip(!enabled, 'Run after the local speech, embedding, and chat models are available.')
  test.describe.configure({ mode: 'serial' })

  test.beforeAll(async () => {
    const python = process.env.VOICEOPS_BROWSER_PYTHON || resolve(root, '.venv-v2', 'Scripts', 'python.exe')
    const code = [
      'import asyncio, base64, json',
      'from scripts.benchmark_voice import PROMPTS, SpeechService, Settings',
      'async def main():',
      '    service = SpeechService(Settings())',
      '    fixtures = {lang: base64.b64encode(await service.synthesize(phrase, lang)).decode() for lang, phrase in PROMPTS.items()}',
      '    print(json.dumps(fixtures))',
      'asyncio.run(main())',
    ].join('\n')
    const { stdout } = await execFileAsync(python, ['-c', code], { cwd: root, maxBuffer: 8 * 1024 * 1024 })
    fixtures = JSON.parse(stdout.trim())
  })

  for (const language of ['en', 'ar'] as const) {
    test(`${language === 'en' ? 'English' : 'Arabic'} microphone input produces a cited, decoded Piper response`, async ({ page, request }) => {
      test.setTimeout(120000)
      await page.addInitScript((fixture) => {
        const browser = window as Window & { playFixture?: () => Promise<void>; decodedReplySamples?: number; replyPlaybackStarts?: number }
        browser.decodedReplySamples = 0
        browser.replyPlaybackStarts = 0
        const originalDecode = AudioContext.prototype.decodeAudioData
        AudioContext.prototype.decodeAudioData = async function (buffer) {
          const result = await originalDecode.call(this, buffer)
          browser.decodedReplySamples = (browser.decodedReplySamples || 0) + result.length
          return result
        }
        const originalStart = AudioBufferSourceNode.prototype.start
        AudioBufferSourceNode.prototype.start = function (...args) {
          browser.replyPlaybackStarts = (browser.replyPlaybackStarts || 0) + 1
          return originalStart.apply(this, args)
        }
        navigator.mediaDevices.getUserMedia = async () => {
          const context = new AudioContext()
          await context.resume()
          const bytes = Uint8Array.from(atob(fixture), (letter) => letter.charCodeAt(0))
          const offline = new OfflineAudioContext(1, 16000, context.sampleRate)
          const buffer = await offline.decodeAudioData(bytes.buffer)
          const destination = context.createMediaStreamDestination()
          browser.playFixture = () => new Promise<void>((resolvePlayback) => {
            const source = context.createBufferSource()
            source.buffer = buffer
            source.connect(destination)
            source.onended = () => resolvePlayback()
            originalStart.call(source)
          })
          return destination.stream
        }
      }, fixtures[language])

      await page.goto('/studio')
      await page.getByRole('combobox', { name: 'Language', exact: true }).selectOption('auto', { timeout: 5000 })
      await page.getByRole('combobox', { name: 'Voice', exact: true }).selectOption('auto', { timeout: 5000 })
      const requestedModel = process.env.VOICEOPS_BROWSER_MODEL
      if (requestedModel) await page.getByRole('combobox', { name: 'Model', exact: true }).selectOption(requestedModel, { timeout: 5000 })
      const started = page.waitForResponse((item) => item.url().endsWith('/api/conversations') && item.request().method() === 'POST')
      await page.getByRole('button', { name: 'Start conversation' }).click()
      const session = await (await started).json() as { id: string; token: string }
      if (process.env.VOICEOPS_KEEP_BROWSER_SESSIONS === '1') console.info(`Retained ${language} session: ${session.id}`)
      try {
        await expect(page.getByRole('button', { name: 'Record a turn' })).toBeEnabled()
        await page.getByRole('button', { name: 'Record a turn' }).click()
        await expect(page.getByRole('heading', { name: 'Recording', exact: true })).toBeVisible()
        await page.evaluate(async () => {
          const browser = window as Window & { playFixture?: () => Promise<void> }
          if (!browser.playFixture) throw new Error('Synthetic microphone is unavailable.')
          await browser.playFixture()
        })
        await page.getByRole('button', { name: 'Finish recording' }).click()
        const transcript = page.locator('.chat-user .message-text')
        await expect(transcript).toContainText(language === 'ar' ? /[\u0600-\u06ff]{3}/ : /dental|consultation/i, { timeout: 30000 })
        await expect(transcript).toHaveCSS('direction', language === 'ar' ? 'rtl' : 'ltr')
        const reply = page.locator('.chat-assistant .message-text').last()
        await expect(reply).toContainText(/150|١٥٠|one hundred fifty|مئة وخمسين|مائة وخمسين/i, { timeout: 60000 })
        await expect(page.locator('.chat-assistant .source').last()).toContainText('dental-fees.md', { timeout: 30000 })
        await expect.poll(() => page.evaluate(() => (window as Window & { decodedReplySamples?: number }).decodedReplySamples), { timeout: 30000 }).toBeGreaterThan(1000)
        await expect.poll(() => page.evaluate(() => (window as Window & { replyPlaybackStarts?: number }).replyPlaybackStarts), { timeout: 10000 }).toBeGreaterThan(0)
        await page.getByRole('button', { name: 'End conversation' }).click()
        await expect(page.getByText('Conversation saved. Open Conversations to review the session.')).toBeVisible()
      } finally {
        await request.post(`/api/conversations/${session.id}/end`, { data: { token: session.token } })
        if (process.env.VOICEOPS_KEEP_BROWSER_SESSIONS !== '1') await request.delete(`/api/conversations/${session.id}`)
      }
    })
  }
})
