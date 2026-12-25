import { expect, test } from '@playwright/test'
import { assistantRoot as root, type Conversation, type Turn } from '../src/api/assistant'
import { bytes, percent } from '../src/components/format'

test('Settings links to accessible assistant controls and the compact desktop composer', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Manage owner access, retention and export' })).toHaveAttribute('href', '/memory')
  await page.getByRole('link', { name: 'Manage microphone and Windows actions' }).click()
  await expect(page.getByRole('heading', { name: 'Voice and Windows actions' })).toBeFocused()
  await page.goto('/assistant')
  await expect(page.getByRole('textbox', { name: 'Diagnostic message' })).toBeInViewport()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.locator('html').evaluate(node => { node.style.zoom = '1.15' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  expect((await page.getByRole('textbox', { name: 'Diagnostic message' }).boundingBox())?.width).toBeGreaterThan(180)
  await expect(page.getByRole('link', { name: 'Voice and actions' })).toBeVisible()
})

test('HUD respects reduced motion and shows local connection and provider errors', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/health', route => route.abort())
  await page.route('**/api/v1/metrics/latest', route => route.abort())
  await page.route('**' + root + '/config', route => route.fulfill({ json: {
    gemini: 'missing_credentials', model: 'configured-model', local_available: true, research_available: false,
    disclosure: 'External calls require opt-in.',
  } }))
  await page.route('**' + root + '/sessions/**', route => route.abort())
  await page.goto('/assistant')
  await expect(page.getByRole('heading', { name: 'AI Core' })).toBeVisible()
  await expect(page.getByRole('img', { name: 'TRION AI Core ring display' })).toBeVisible()
  expect(await page.locator('.core-orbit').first().evaluate(item => getComputedStyle(item).animationName)).toBe('none')
  await expect(page.getByText('Gemini credentials missing')).toBeVisible()
  await expect(page.getByText('Voice disabled', { exact: true })).toBeVisible()
  await expect(page.locator('a[href="/assistant"]')).toHaveAttribute('aria-current', 'page')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await expect(page.getByRole('alert')).toHaveText(/connection unavailable/i)
  await expect(page.locator('.hud-metric strong').first()).toHaveText('Unavailable')
})

test('HUD renders actual activity events, cancels an active request and clears the conversation', async ({ page }) => {
  const at = '2026-12-10T09:00:00Z'
  let turn: Turn | undefined
  let active: string | null = null
  await page.route('**' + root + '/sessions/**', async route => {
    const match = new URL(route.request().url()).pathname.slice((root + '/sessions/').length)
    const [session, command] = match.split('/')
    if (command === 'messages') {
      const body = route.request().postDataJSON()
      active = body.request_id
      turn = { request_id: body.request_id, user_message: body.message, requested_utc: at, reply: null, error: null,
        events: [{ state: 'calling_tool', at_utc: at, detail: 'Tool running', tool: 'generate_report',
          outcome: 'running', duration_ms: null }] }
    } else if (command === 'cancel' && turn) {
      expect(route.request().postDataJSON().request_id).toBe(active)
      active = null
      turn.events.push({ state: 'cancelled', at_utc: at, detail: 'Request cancelled.', tool: null,
        outcome: null, duration_ms: null })
    } else if (command === 'clear') {
      turn = undefined
    }
    const response: Conversation = { session_id: session, active_request: active, turns: turn ? [turn] : [] }
    return route.fulfill({ json: response })
  })
  await page.goto('/assistant')
  await page.getByRole('button', { name: 'How much storage is available?' }).click()
  const input = page.getByLabel('Diagnostic message')
  await expect(input).toHaveValue('How much storage is available?')
  await input.press('Enter')
  await expect(page.locator('.core-status')).toHaveText('Calling diagnostic tool')
  await page.getByRole('button', { name: 'Cancel request' }).click()
  await expect(page.locator('.core-status')).toHaveText('Cancelled')
  await page.getByRole('button', { name: 'Clear conversation' }).click()
  await expect(page.locator('.core-status')).toHaveText('Standby')
  await expect(page.getByText('What would you like to check?')).toBeVisible()
})

test('live Edge HUD uses real Windows metrics and executes a local diagnostic', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Requires the running Windows collector.')
  const latest = page.waitForResponse(res => res.url().endsWith('/api/v1/metrics/latest') && res.ok())
  await page.goto('/assistant')
  const { sample } = await (await latest).json()
  await expect(page.locator('.hud-metric').filter({ hasText: 'CPU load' }).locator('strong')).toHaveText(percent(sample.cpu_pct))
  await expect(page.locator('.hud-metric').filter({ hasText: 'RAM load' }).locator('strong')).toHaveText(percent(sample.ram_pct))
  await expect(page.locator('.hud-metric').filter({ hasText: 'Storage free' }).locator('strong'))
    .toHaveText(bytes(sample.disk_total_bytes - sample.disk_used_bytes, 'GiB'))
  await page.getByRole('button', { name: 'How much storage is available?' }).click()
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.getByText('Local deterministic assistant', { exact: true })).toBeVisible()
  await expect(page.getByText('Latest completed · generate report')).toBeVisible()
  await page.getByText('Evidence references', { exact: true }).click()
  await expect(page.getByRole('link', { name: 'Latest host sample' })).toBeVisible()
  await expect(page.getByText('Operational models inactive')).toBeVisible()
})
