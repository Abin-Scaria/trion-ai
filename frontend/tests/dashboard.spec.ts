import { expect, test, type Page } from '@playwright/test'
import type { HostSample } from '../src/api/types'
import { bytes, percent, rate } from '../src/components/format'

const routes = ['health', 'api/v1/metrics/latest', 'api/v1/metrics/history', 'api/v1/processes/top']

test('live navigation reaches every primary module with media and actions off', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Requires the running local dashboard.')
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  const nav = page.getByRole('navigation', { name: 'Main navigation' })
  for (const [link, heading] of [
    ['Overview', 'Overview'], ['Performance', 'Performance'], ['Processes', 'Processes'],
    ['Intelligence', 'Data Intelligence'], ['Predictions', 'Predictions'],
    ['System Memory', 'System Memory'], ['API Manager', 'API Manager'],
    ['Settings', 'Settings'], ['AI Assistant', 'AI Core'],
  ]) {
    await nav.getByRole('link', { name: link, exact: true }).click()
    await expect(page.getByRole('heading', { level: 1, name: heading, exact: true })).toBeVisible()
    await expect(nav.locator('[aria-current="page"]')).toHaveText(link)
  }
  await page.getByRole('link', { name: 'TRION Live' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'TRION Live' })).toBeVisible()
  await expect(page.getByLabel('Allow microphone for this session')).not.toBeChecked()
  await expect(page.getByLabel('Authorize registered actions')).not.toBeChecked()
  await expect(page.getByRole('button', { name: 'Start Live' })).toBeDisabled()
})

function fixture(time: string, overrides: Partial<HostSample> = {}): HostSample {
  return {
    timestamp_utc: time, cpu_pct: 28, ram_pct: 49,
    ram_used_bytes: 4 * 2 ** 30, ram_total_bytes: 8 * 2 ** 30,
    disk_volume: 'C:' + String.fromCharCode(92), disk_used_bytes: 50 * 2 ** 30, disk_total_bytes: 100 * 2 ** 30,
    network_rx_bytes_per_sec: 2048, network_tx_bytes_per_sec: 512,
    quality_flags: [], ...overrides,
  }
}

async function mock(page: Page, responses: Record<string, unknown>) {
  await page.route(/\/(?:health|api\/v1\/[^?]+)(?:\?.*)?$/, route => {
    const body = responses[new URL(route.request().url()).pathname.slice(1)]
    if (body === undefined) return route.abort()
    const empty = typeof body === 'object' && body !== null && 'detail' in body
    return route.fulfill({ status: empty ? 503 : 200, json: body })
  })
}

test('first load and empty backend', async ({ page }) => {
  const noSamples = { detail: { code: 'no_samples' } }
  await mock(page, {
    health: { status: 'collecting', last_sample_at_utc: null, sample_interval_seconds: 5 },
    'api/v1/metrics/latest': noSamples,
    'api/v1/metrics/history': { samples: [], truncated: false },
    'api/v1/processes/top': noSamples,
  })
  await page.clock.install()
  await page.goto('/')
  await expect(page.getByText('Loading host telemetry…')).toBeVisible()
  await page.clock.runFor(5_000)
  await expect(page.getByText('Backend connected')).toBeVisible()
  await expect(page.getByText('No host telemetry available yet.')).toBeVisible()
  await expect(page.getByText('No samples in the selected window.')).toBeVisible()
  await expect(page.getByText('No process data available yet.')).toBeVisible()
})

test('backend unavailable and poll recovery', async ({ page }) => {
  const state: Record<string, unknown> = {}
  await mock(page, state)
  await page.goto('/')
  await expect(page.getByText('Backend unavailable')).toBeVisible()
  await expect(page.getByText('Could not load host telemetry.')).toBeVisible()
  const sample = fixture(new Date().toISOString())
  state.health = { status: 'ok', last_sample_at_utc: sample.timestamp_utc, sample_interval_seconds: 5 }
  state['api/v1/metrics/latest'] = { sample, stale: false }
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 8_000 })
  await expect(page.getByText('28.0%')).toBeVisible()
  delete state.health
  delete state['api/v1/metrics/latest']
  await expect(page.getByText('Backend unavailable')).toBeVisible({ timeout: 8_000 })
  await expect(page.getByText('Showing the last received data.').first()).toBeVisible()
  await expect(page.getByText('Last received', { exact: true })).toBeVisible()
  await expect(page.getByText('28.0%')).toBeVisible()
})

test('stale samples, warm-up flags, missing values, units and partial process rows', async ({ page }) => {
  const time = new Date(Date.now() - 60_000).toISOString()
  const sample = fixture(time, {
    cpu_pct: null, ram_pct: null, ram_used_bytes: null, ram_total_bytes: null,
    network_rx_bytes_per_sec: null, network_tx_bytes_per_sec: null,
    quality_flags: ['cpu_warmup', 'network_warmup', 'ram_unavailable'],
  })
  await mock(page, {
    health: { status: 'stale', last_sample_at_utc: time, sample_interval_seconds: 5 },
    'api/v1/metrics/latest': { sample, stale: false },
    'api/v1/metrics/history': { samples: [sample], truncated: false },
    'api/v1/processes/top': { timestamp_utc: time, stale: true, quality_flags: ['process_cpu_partial'], processes: [
      { pid: 10, executable: 'test.exe', cpu_pct: 125, rss_bytes: 2 ** 20 },
      { pid: 20, executable: null, cpu_pct: null, rss_bytes: null },
    ] },
  })
  await page.goto('/')
  await expect(page.getByText('Stale', { exact: true })).toHaveCount(2)
  await expect(page.getByText('Warming up', { exact: true })).toHaveCount(3)
  await expect(page.getByText('Memory unavailable')).toBeVisible()
  await expect(page.getByText('50.0 GiB available')).toBeVisible()
  await expect(page.getByRole('cell', { name: '125.0%' })).toBeVisible()
  await expect(page.getByRole('cell', { name: '1.0 MiB' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Unavailable' })).toHaveCount(2)
  await expect(page.getByText('Partial process CPU measurements')).toBeVisible()
  await expect(page.getByText('0.0%', { exact: true })).toHaveCount(0)
})

test('history requests use bounded UTC windows and plot samples chronologically', async ({ page }) => {
  const first = fixture('2026-12-08T01:00:00Z')
  const second = fixture('2026-12-08T01:00:05Z', { cpu_pct: 31, network_rx_bytes_per_sec: 4096 })
  await mock(page, {
    'api/v1/metrics/history': { samples: [second, first], truncated: true },
  })
  await page.goto('/performance')
  await expect(page.getByText('Truncated · earliest 1,000 samples in this window')).toBeVisible()
  const cpu = page.getByRole('article', { name: 'CPU & memory utilization' })
  await expect(cpu.getByText(/^01:00:\d{2}$/)).toHaveText(['01:00:00', '01:00:05'])
  const cpuChart = cpu.getByRole('application')
  await cpuChart.focus()
  await expect(cpu.getByText('28.00%')).toBeVisible()
  await cpuChart.press('ArrowRight')
  await expect(cpu.getByText('31.00%')).toBeVisible()
  const network = page.getByRole('article', { name: 'Network throughput' })
  await expect(network.getByText('KiB/s · UTC')).toBeVisible()
  await network.getByRole('application').focus()
  await expect(network.getByText('2.00 KiB/s')).toBeVisible()
  await network.getByRole('application').press('ArrowRight')
  await expect(network.getByText('4.00 KiB/s')).toBeVisible()
  const request = page.waitForRequest(req => req.url().includes('/metrics/history'))
  await page.getByRole('button', { name: '60 min' }).click()
  const query = new URL((await request).url()).searchParams
  expect(query.get('limit')).toBe('1000')
  const start = query.get('start') ?? ''
  const end = query.get('end') ?? ''
  expect(start).toMatch(/Z$/)
  expect(end).toMatch(/Z$/)
  expect(Date.parse(end) - Date.parse(start)).toBe(60 * 60_000)
})

test('desktop and mobile navigation remain keyboard accessible', async ({ page }) => {
  await mock(page, {
    'api/v1/metrics/latest': { sample: fixture(new Date().toISOString()), stale: false },
    'api/v1/processes/top': {
      timestamp_utc: new Date().toISOString(), stale: false, quality_flags: [],
      processes: [{ pid: 23, executable: 'test.exe', cpu_pct: 10, rss_bytes: 1024 }],
    },
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('main')).toBeFocused()
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
  const nav = page.getByRole('navigation', { name: 'Main navigation' })
  await expect(nav.getByRole('link')).toHaveCount(9)
  await expect(nav.getByRole('link', { name: 'API Manager' })).toBeVisible()
  await nav.getByRole('link', { name: /AI Assistant/ }).press('Enter')
  await expect(page.getByRole('heading', { name: 'AI Core' })).toBeVisible()
  await expect(page.getByRole('main')).toBeFocused()
  await expect(page.getByRole('img', { name: 'TRION AI Core ring display' })).toBeVisible()
  await page.setViewportSize({ width: 360, height: 780 })
  const open = page.getByRole('button', { name: 'Open navigation' })
  await expect(nav).toBeHidden()
  await open.press('Enter')
  await expect(nav.getByRole('link', { name: /AI Assistant/ })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(open).toBeFocused()
  await open.press('Enter')
  await nav.getByRole('link', { name: 'Processes' }).press('Enter')
  await expect(page.getByRole('heading', { name: 'Processes', exact: true })).toBeVisible()
  await expect(nav).toBeHidden()
  await expect(page.getByRole('region', { name: 'Process measurements' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360)
})

test('changing the range aborts the old batch before starting a new one', async ({ page }) => {
  await page.addInitScript(() => {
    const events: string[] = []
    document.addEventListener('DOMContentLoaded', () => {
      document.body.dataset.pollEvents = events.join(',')
    })
    window.fetch = (input, options) => {
      const path = new URL(String(input), location.origin).pathname
      const record = (type: string) => {
        events.push(type + path)
        document.body.dataset.pollEvents = events.join(',')
      }
      record('start:')
      return new Promise((_resolve, reject) => {
        options?.signal?.addEventListener('abort', () => {
          record('abort:')
          reject(options.signal?.reason)
        }, { once: true })
      })
    }
  })
  await page.goto('/')
  const batch = routes.map(path => 'start:/' + path)
  await expect(page.locator('body')).toHaveAttribute('data-poll-events', batch.join(','))
  await page.getByRole('button', { name: '30 min' }).click()
  const cancelled = routes.map(path => 'abort:/' + path)
  await expect(page.locator('body')).toHaveAttribute('data-poll-events', [...batch, ...cancelled, ...batch].join(','))
})

test('real Windows telemetry passes through the same-origin Vite proxy', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with the local Windows backend listening on port 8000.')
  const responses = routes.map(path => page.waitForResponse(response =>
    new URL(response.url()).pathname === '/' + path && response.ok(),
  ))
  await page.goto('/')
  const [health, latest, history, processes] = await Promise.all(responses.map(async promise => (await promise).json()))
  expect(health.sample_interval_seconds).toBeGreaterThan(0)
  expect(history.samples.length).toBeGreaterThan(0)
  await expect(page.getByText('Backend connected')).toBeVisible()
  await expect(page.getByRole('article').filter({ has: page.getByRole('heading', { name: 'CPU utilization' }) }))
    .toContainText(latest.sample.quality_flags.includes('cpu_warmup') ? 'Warming up' : percent(latest.sample.cpu_pct))
  await expect(page.getByRole('article').filter({ has: page.getByRole('heading', { name: 'Memory', exact: true }) }))
    .toContainText(bytes(latest.sample.ram_total_bytes, 'GiB') + ' total')
  if (!latest.sample.quality_flags.includes('network_warmup')) {
    await expect(page.getByRole('article').filter({ has: page.getByRole('heading', { name: 'Network', exact: true }) }))
      .toContainText(rate(latest.sample.network_rx_bytes_per_sec))
  }
  expect(processes.processes.length).toBeGreaterThan(0)
  await expect(page.getByRole('row').nth(1).getByRole('cell').first()).toHaveText(String(processes.processes[0].pid))
})
