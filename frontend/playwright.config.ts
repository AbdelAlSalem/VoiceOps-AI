import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'tests',
  workers: 1,
  use: {
    baseURL: process.env.VOICEOPS_BROWSER_URL || 'http://127.0.0.1:8001',
    channel: process.env.VOICEOPS_BROWSER_CHANNEL === 'bundled' ? undefined : process.env.VOICEOPS_BROWSER_CHANNEL || 'msedge',
    viewport: { width: 1440, height: 1050 },
  },
})
