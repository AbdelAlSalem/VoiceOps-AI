import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [react()],
    css: { postcss: { plugins: [] } },
    server: {
      host: '127.0.0.1',
      strictPort: true,
      proxy: { '/api': { target: env.VOICEOPS_DEV_BACKEND || 'http://127.0.0.1:8001', ws: true } },
    },
  }
})
