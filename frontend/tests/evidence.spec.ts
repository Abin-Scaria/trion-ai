import { expect, test } from '@playwright/test'
import { intelligenceRoot as root } from '../src/api/integration'

const instant = '2026-12-10T09:00:00Z'
const version = '824942b0-faa3-449c-91ee-ddf5e3ac445e'
const reference = { endpoint: root + '/comparison', available: true, captured_utc: instant, version }
const model = (key: string) => ({
  key, pipeline_available: true, candidate_version: version, preliminary_evaluation: true,
  formally_ready: false, operational_active: false, blockers: ['Coverage remains below the readiness threshold.'],
  horizons: key === 'cpu' ? [{ horizon_seconds: 60, preliminary: true, formally_ready: false, test_forecasts: 12 }] : [],
})

test('evidence integration displays drift counts and gated fresh forecast evaluation', async ({ page }) => {
  await page.route('**' + root + '/unified', route => route.fulfill({ json: {
    as_of_utc: instant, latest: { timestamp_utc: instant }, telemetry_state: 'current',
    dataset: { recorded_samples: 240, coverage_pct: 8.76 }, quality: { valid_samples: 239, gap_count: 4 },
    monitoring: { recorded_runs: 2, unclosed_runs: 1, owner_sessions_returned: 0 },
    readiness: { models: [model('statistical'), model('cpu')] }, limitations: [],
  } }))
  await page.route('**' + root + '/drift', route => route.fulfill({ json: {
    source_model: version, training_rows: 160, recent_rows: 50, recent_from_utc: instant, recent_to_utc: instant,
    owner_labelled_recent: 0, limitations: [],
    columns: [{ feature: 'network_rx_bytes_per_sec', unit: 'B/s', training_valid: 160, recent_valid: 50,
      training_blocks: 12, recent_blocks: 8, training_median: 500, recent_median: 2000, training_iqr: 12,
      recent_iqr: 20, wasserstein: 1500, ks_distance: 0.8, status: 'distribution_shift' }],
  } }))
  await page.route('**' + root + '/comparison', route => route.fulfill({ json: {
    evaluation: { ...reference, available: false }, start_utc: instant, end_utc: instant,
    fresh_rows: 50, cohorts: [], limitations: [],
  } }))
  await page.route('**' + root + '/readiness', route => route.fulfill({ json: { models: [model('cpu')] } }))
  await page.route('**' + root + '/forecast-evaluation', route => route.fulfill({ json: {
    evaluation: reference, start_utc: instant, calibration_end_utc: instant, end_utc: instant, candidate_version: version,
    comparisons: [{ resource: 'cpu', horizon_seconds: 60, unit: 'percent', frozen_algorithm: 'persistence',
      calibration_count: 10, test_count: 12, empirical_radius: null,
      methods: [{ algorithm: 'persistence', metrics: {
        forecasts: 12, mae: 4.11, rmse: 7.2, median_absolute_error: 2, interval_coverage_pct: null,
      } }],
    }],
  } }))
  await page.goto('/intelligence')
  const summary = page.getByRole('region', { name: 'Integrated evidence' })
  await expect(summary.getByText('240 / 239')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Distribution drift' }).getByText('Distribution shift', { exact: true })).toBeVisible()
  await expect(page.getByText('Fresh paired scores are unavailable.')).toBeVisible()
  await summary.getByRole('link', { name: 'Open fresh forecast evaluation' }).click()
  const forecasts = page.getByRole('region', { name: 'Fresh forecast validation' })
  await expect(forecasts.getByText('CPU forecasting · 1 min · 12 test forecasts')).toBeVisible()
  await forecasts.getByText('CPU forecasting · 1 min · 12 test forecasts').click()
  await expect(forecasts.getByText('4.11 pp')).toBeVisible()
  await expect(forecasts.getByText(/empirical radius Unavailable/)).toBeVisible()
})

test('live Day 8 evidence and profile remain read-only with inactive models', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with the local Day 8 evaluation and performance artifacts.')
  const comparisonResponse = page.waitForResponse(item => item.url().endsWith(root + '/comparison') && item.ok())
  const performanceResponse = page.waitForResponse(item => item.url().endsWith(root + '/performance') && item.ok())
  await page.goto('/intelligence')
  const comparison = await (await comparisonResponse).json()
  const performance = await (await performanceResponse).json()
  expect(comparison.fresh_rows).toBeGreaterThan(0)
  expect(performance.run.elapsed_seconds).toBeGreaterThanOrEqual(300)
  await expect(page.getByRole('heading', { name: 'Measured performance' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Integrated evidence' }).getByText(/inactive/).first()).toBeVisible()
  await expect(page.getByRole('region', { name: 'Frozen-model comparison' }).getByText(/fresh observations/)).toBeVisible()
})
