import { expect, test } from '@playwright/test'
import type { IntelligenceReport } from '../src/api/intelligence'

const reportPath = '**/api/v1/intelligence/report?days=*'
const end = '2026-12-09T12:00:00Z'
const start = '2026-12-09T10:00:00Z'
const fixture: IntelligenceReport = {
  dataset: {
    window_start_utc: '2026-11-25T12:00:00Z', window_end_utc: end, recorded_samples: 200,
    row_limit: 250_000, truncated: false, earliest_utc: start, latest_utc: end,
    observation_seconds: 7200, estimated_monitored_seconds: 1000, expected_samples: 1441,
    observed_samples: 200, coverage_pct: 13.88,
  },
  quality: {
    valid_samples: 190, incomplete_samples: 10, invalid_samples: 0, duplicate_timestamps: 0,
    invalid_timestamps: 0, valid_data_pct: 95, chronological: true, acquisition_order_reversals: 0,
    partial_process_samples: 4, quality_flags: { network_warmup: 1 }, configured_interval_seconds: 5,
    gap_threshold_seconds: 7.5, intervals: null, gap_count: 1,
    largest_gaps: [{ start_utc: start, end_utc: end, elapsed_seconds: 7200 }],
    features: [{
      key: 'network_rx_bytes_per_sec', label: 'Network download', unit: 'bytes_per_second',
      valid: 190, missing: 10, invalid: 0, excluded: 0,
      stats: { count: 190, mean: 2048, median: 2048, minimum: 0, maximum: 4096, sample_stddev: 128,
        mad: 256, iqr: 512, p05: 256, p25: 1024, p75: 1536, p95: 3072 },
    }],
  },
  readiness: {
    state: 'preliminary_analysis', criteria: { idle_cpu_max_pct: 10, active_cpu_min_pct: 30 },
    checks: [{ label: 'Sampling coverage', met: false, detail: '13.9% · minimum 80%' }],
    inferred_idle_samples: 10, inferred_active_samples: 1,
  },
}

test('Intelligence is functional, preserves units and requests the selected window', async ({ page }) => {
  await page.route(reportPath, route => route.fulfill({ json: fixture }))
  await page.route('**/api/v1/intelligence/collector', route => route.fulfill({ json: { successful_samples: 0 } }))
  await page.goto('/')
  await page.getByRole('link', { name: 'Intelligence', exact: true }).press('Enter')
  await expect(page.getByRole('heading', { name: 'Data Intelligence' })).toBeVisible()
  await expect(page.getByText('Preliminary analysis available')).toBeVisible()
  await expect(page.getByText('95.0%', { exact: true })).toBeVisible()
  await expect(page.getByText('13.9%', { exact: true })).toBeVisible()
  const row = page.getByRole('region', { name: 'Feature statistics' }).getByRole('row').filter({ hasText: 'Network download' })
  await expect(row.getByRole('cell', { name: 'KiB/s', exact: true })).toBeVisible()
  await expect(row.getByRole('cell', { name: '10', exact: true })).toBeVisible()
  await expect(page.getByRole('list', { name: 'Largest gaps by duration' })).toContainText('2 h')
  await expect(page.getByText('Network warming up')).toBeVisible()
  await expect(page.getByText('No collector measurements since startup.')).toBeVisible()
  const nextReport = page.waitForRequest(request => request.url().includes('/intelligence/report?days=3'))
  await page.getByRole('button', { name: '3d' }).click()
  await nextReport
  await expect(page.getByRole('button', { name: '3d' })).toHaveAttribute('aria-pressed', 'true')
  await page.setViewportSize({ width: 360, height: 780 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360)
})

test('Intelligence shows loading, empty history, unavailable collector, and report errors', async ({ page }) => {
  await page.route('**/api/v1/intelligence/collector', route => route.fulfill({ status: 404 }))
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route(reportPath, async route => {
    await gate
    await route.fulfill({ json: {
      dataset: { ...fixture.dataset, recorded_samples: 0 },
      readiness: { ...fixture.readiness, state: 'insufficient_data' },
    } })
  })
  await page.goto('/intelligence')
  await expect(page.getByText('Loading data intelligence…')).toBeVisible()
  release()
  await expect(page.getByText('No recorded samples in this window.')).toBeVisible()
  await expect(page.getByText('Insufficient data')).toBeVisible()
  await expect(page.getByText('The running backend does not provide collector measurements.')).toBeVisible()
  await page.route(reportPath, route => route.abort())
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByText('Could not load data intelligence.')).toBeVisible()
})

test('real SQLite analysis and measured collector overhead render through Vite', async ({ page, request }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with the Day 3 Windows backend on port 8000.')
  test.setTimeout(60_000)
  // Resolve the real quality report before the dashboard starts concurrent diagnostic reads.
  await expect.poll(async () => (await request.get('/api/v1/intelligence/report?days=14')).status(),
    { timeout: 30_000, intervals: [300, 1_000, 2_000] }).toBe(200)
  const dataReading = page.waitForResponse(response => response.url().includes('/intelligence/report?days=14') && response.ok())
  const perfReading = page.waitForResponse(response => response.url().endsWith('/intelligence/collector') && response.ok())
  await page.goto('/intelligence')
  const data = await (await dataReading).json()
  const perf = await (await perfReading).json()
  expect(data.dataset.recorded_samples).toBeGreaterThan(0)
  const samples = page.getByRole('article').filter({ has: page.getByRole('heading', { name: 'Recorded samples' }) })
  await expect(samples).toContainText(data.dataset.recorded_samples.toLocaleString('en-GB'))
  await expect(page.getByRole('heading', { name: 'Feature quality and statistics' })).toBeVisible()
  expect(perf.successful_samples).toBeGreaterThan(0)
  await expect(page.getByText(new RegExp('^' + perf.successful_samples + ' successful samples'))).toBeVisible()
})
