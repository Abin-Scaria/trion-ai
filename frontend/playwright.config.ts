import { defineConfig } from '@playwright/test'

const baseURL = 'http://127.0.0.1:5173'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: {
    baseURL,
    browserName: 'chromium',
    channel: process.env.TRION_BROWSER_CHANNEL ?? (process.platform === 'win32' ? 'msedge' : undefined),
  },
  webServer: {
    command: process.platform === 'win32' ? 'npm.cmd run dev' : 'npm run dev',
    url: baseURL,
    reuseExistingServer: true,
  },
})
