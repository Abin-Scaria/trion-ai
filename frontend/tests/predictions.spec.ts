import { expect, test } from '@playwright/test'
import { forecastsPath, type ForecastCandidate, type ForecastHistory } from '../src/api/forecasts'

const stamp = '2026-12-09T15:00:00Z'
const history: ForecastHistory = {
  start_utc: '2026-12-09T14:00:00Z', end_utc: stamp, truncated: false,
  resources: [{
    resource: 'cpu', unit: 'percent', bucket_seconds: 30, observed_utc: stamp, observed_value: 27,
    capacity_bytes: null, available_bytes: null, volume: null, missing_readings: 1, gap_count: 2,
    points: [{ timestamp_utc: stamp, value: 24, observations: 6, segment: 2 }],
  }],
}
const trend = { window_seconds: 86400, observed_span_seconds: 0, buckets: 1,
  linear_bytes_per_day: null, robust_bytes_per_day: null, direction: 'unavailable' }
const candidate: ForecastCandidate = {
  version: 'm-forecast-fixture', previous_version: null, created_at_utc: stamp, examined_through_utc: stamp,
  previous_holdout_cutoff_utc: stamp, operational_active: false, history,
  dataset: { recorded_samples: 120, coverage_pct: 10 },
  forecasts: [{
    resource: 'cpu', horizon_seconds: 60, unit: 'percent', algorithm: 'persistence',
    selection_reason: 'Insufficient paired validation support.', training_first_utc: stamp, training_last_utc: stamp,
    training_buckets: 12, origin_utc: stamp, target_utc: '2026-12-09T15:01:00Z', observed_value: 27,
    forecast_value: 24, interval: null, configured_threshold: 90, saturation: 'below_threshold',
    supporting_trend: 'Observed buckets were below the configured threshold.', status: 'preliminary',
    evaluation_ready: false, operational_ready: false, evaluation: [],
    limitations: ['Overall history and coverage requirements remain unmet.'],
  }],
  storage: {
    observation_utc: stamp, used_bytes: 50 * 1024 ** 3, available_bytes: 50 * 1024 ** 3, capacity_bytes: 100 * 1024 ** 3,
    volume: 'C:', short_trend: trend, long_trend: { ...trend, window_seconds: 7 * 86400 },
    threshold: { threshold_pct: 90, status: 'unavailable', estimated_utc: null,
      scenario_early_utc: null, scenario_late_utc: null, reason: 'A validated growth trend is required.' },
    exhaustion: { threshold_pct: 100, status: 'unavailable', estimated_utc: null,
      scenario_early_utc: null, scenario_late_utc: null, reason: 'A validated growth trend is required.' },
  },
  limitations: ['Operational alerts disabled.'],
}

test('Predictions uses an explicit build and explains unavailable dates and intervals', async ({ page }) => {
  let built = false
  await page.route('**' + forecastsPath, async route => {
    if (route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toEqual({
        history_days: 7, utilization_bucket_seconds: 30, storage_bucket_minutes: 60, storage_threshold_pct: 90,
      })
      built = true
      return route.fulfill({ status: 201, json: candidate })
    }
    return route.fulfill({ json: {
      pipeline_ready: true, build_in_progress: false, latest: built ? candidate : null, operational_active: false,
    } })
  })
  await page.route('**' + forecastsPath + '/history', route => route.fulfill({ json: history }))
  await page.goto('/')
  await page.getByRole('link', { name: 'Predictions' }).click()
  const region = page.getByRole('region', { name: 'Predictions', exact: true })
  await expect(region.getByText('No forecast candidate has been built.')).toBeVisible()
  await expect(region.getByText(/27.0%/)).toBeVisible()
  await region.getByRole('button', { name: 'Build forecast candidate' }).click()
  await expect(region.getByText(candidate.version)).toBeVisible()
  await expect(region.getByText('Operational predictions and alerts disabled', { exact: true })).toBeVisible()
  await expect(region.getByText('Storage trend and threshold outlook')).toBeVisible()
  await expect(region.getByText('A validated growth trend is required.', { exact: false })).toHaveCount(2)
  await expect(region.getByRole('img', { name: /resource history and candidate forecast horizons/ })).toBeVisible()
  await region.getByText(/1 min · 24.0%/).click()
  await expect(region.getByText('Empirical interval', { exact: true })).toBeVisible()
  await expect(region.getByText('Overall history and coverage requirements remain unmet.')).toBeVisible()
})

test('live Predictions renders the stored Windows candidate without enabling alerts', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with a real explicitly built Day 7 candidate.')
  const response = page.waitForResponse(item => item.url().endsWith(forecastsPath) && item.ok())
  await page.goto('/predictions')
  const data = await (await response).json()
  expect(data.latest.artifact_checksum).toMatch(/^[a-f0-9]{64}$/)
  expect(data.latest.dataset.recorded_samples).toBeGreaterThan(0)
  expect(data.latest.forecasts.every((entry: { operational_ready: boolean }) => !entry.operational_ready)).toBe(true)
  const region = page.getByRole('region', { name: 'Predictions', exact: true })
  await expect(region.getByText(data.latest.version, { exact: true })).toBeVisible()
  await expect(region.getByRole('heading', { name: 'Latest observed resources' })).toBeVisible()
  await expect(region.getByText('Operational predictions and alerts disabled', { exact: true })).toBeVisible()
})
