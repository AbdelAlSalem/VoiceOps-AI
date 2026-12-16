import { expect, test } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'

const screenshots = process.env.VOICEOPS_SCREENSHOTS ? resolve(process.cwd(), '..', 'docs', 'screenshots') : null

test('desktop navigation, runtime metrics, dark and light, and RTL', async ({ page }) => {
  const exceptions: string[] = []
  page.on('pageerror', (error) => exceptions.push(error.message))
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Overview', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Local runtime' })).toBeVisible()
  await expect(page.getByText('Faster-Whisper', { exact: true })).toBeVisible()
  if (screenshots) {
    await mkdir(screenshots, { recursive: true })
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({ path: resolve(screenshots, 'overview.png'), fullPage: true, animations: 'disabled' })
  }
  await page.getByRole('link', { name: 'Open Voice Studio' }).click()
  await expect(page.getByRole('heading', { name: 'Voice Studio', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start conversation' })).toBeEnabled()
  if (screenshots) await page.screenshot({ path: resolve(screenshots, 'voice-studio.png'), fullPage: true, animations: 'disabled' })
  for (const section of ['AI Agents', 'Knowledge Base', 'Conversations', 'Contacts & Memory', 'Evaluations', 'Analytics', 'Integrations', 'Settings & Audit']) {
    await page.getByRole('navigation').getByRole('link', { name: section, exact: true }).click()
    await expect(page.getByRole('heading', { name: section, exact: true })).toBeVisible()
  }
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.getByRole('button', { name: 'Arabic right-to-left layout' }).click()
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(page.getByRole('link', { name: 'استوديو الصوت' })).toBeVisible()
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  expect(exceptions).toEqual([])
})

test('mobile menu and voice controls fit a small viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await expect(page.getByRole('navigation').getByRole('link', { name: 'Voice Studio', exact: true })).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: 'Voice Studio', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Voice Studio' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Open navigation' })).toHaveAttribute('aria-expanded', 'false')
  const sizes = await page.evaluate(() => ({ body: document.documentElement.scrollWidth, viewport: window.innerWidth }))
  expect(sizes.body).toBeLessThanOrEqual(sizes.viewport)
  await expect(page.getByRole('button', { name: 'Record a turn' })).toBeDisabled()
})

test('agent configuration round trips through the live API', async ({ page, request }) => {
  const name = `UI check ${Date.now()}`
  await page.goto('/agents')
  await page.getByRole('button', { name: 'New agent' }).click()
  await page.getByLabel('Agent name').fill(name)
  await page.getByLabel('System prompt').fill('Speak briefly and request clarification when needed.')
  await page.getByRole('checkbox', { name: 'Get business hours' }).check()
  const created = page.waitForResponse((item) => item.url().endsWith('/api/agents') && item.request().method() === 'POST')
  await page.getByRole('button', { name: 'Save agent' }).click()
  const response = await created
  const agent = await response.json() as { id: string; tools: string[] }
  try {
    expect(response.status()).toBe(201)
    expect(agent.tools).toContain('get_business_hours')
    const row = page.locator('.management-card').filter({ hasText: name })
    await row.getByRole('button', { name: 'Configure' }).click()
    await expect(page.getByRole('checkbox', { name: 'Get business hours' })).toBeChecked()
    await page.getByLabel('Description').fill('Edited in the browser')
    await page.getByRole('button', { name: 'Save agent' }).click()
    await expect(row.getByText('Edited in the browser')).toBeVisible()
  } finally {
    if (agent.id) await request.delete(`/api/agents/${agent.id}`)
  }
})

test('browser microphone worklet and live WebSocket reject silence and close the session', async ({ page, request }) => {
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const context = new AudioContext()
      await context.resume()
      const oscillator = context.createOscillator()
      const silent = context.createGain()
      silent.gain.value = 0
      const destination = context.createMediaStreamDestination()
      oscillator.connect(silent).connect(destination)
      oscillator.start()
      return destination.stream
    }
  })
  await page.goto('/studio')
  const response = page.waitForResponse((item) => item.url().endsWith('/api/conversations') && item.request().method() === 'POST')
  await page.getByRole('button', { name: 'Start conversation' }).click()
  const session = await (await response).json() as { id: string; token: string }
  try {
    await expect(page.getByRole('button', { name: 'Record a turn' })).toBeEnabled()
    await page.getByRole('button', { name: 'Record a turn' }).click()
    await expect(page.getByRole('button', { name: 'Finish recording' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Recording', exact: true })).toBeVisible()
    // Give the AudioWorklet enough time to fill a valid, silent audio turn.
    await page.waitForTimeout(450)
    await page.getByRole('button', { name: 'Finish recording' }).click()
    await expect(page.getByRole('alert')).toContainText(/speech|silent|silence/i)
    await page.getByRole('button', { name: 'End conversation' }).click()
    await expect(page.getByText('Conversation saved. Open Conversations to review the session.')).toBeVisible()
  } finally {
    await request.post(`/api/conversations/${session.id}/end`, { data: { token: session.token } })
    await request.delete(`/api/conversations/${session.id}`)
  }
})
