import { expect, test } from '@playwright/test'
import type { PreparationSummary, WorkloadSession } from '../src/api/intelligence'

const preparationPath = '/api/v1/intelligence/preparation'
const workloadPath = '/api/v1/workloads'
const stamp = '2026-12-09T10:00:00Z'

test('preparation coverage and feature availability, with owner session controls', async ({ page }) => {
  const fixture: PreparationSummary = {
    schema_version: 'trion-host-v1', state: 'preliminary', start_utc: stamp, end_utc: stamp,
    windows_seconds: [30, 60, 300], valid_timestamps: 50, duplicate_rows: 0, invalid_timestamps: 0,
    owner_labelled_rows: 4, truncated: false, sample_limit: 12000,
    coverage: { known_runs: 2, recorded_starts: 2, recorded_stops: 1, unclosed_runs: 0,
      expected_samples: 25, observed_samples: 20, coverage_pct: 80, unknown_observations: 30,
      unexpected_gaps: 1, between_closed_runs_gaps: 1, unknown_gaps: 2 },
    features: [{ name: 'cpu_pct_mean_30s', unit: '%', available_rows: 45, training_rows: 22 }],
    splits: [{ split: 'train', rows: 50, complete_rows: 30, first_utc: stamp, last_utc: stamp }],
  }
  const session: WorkloadSession = {
    id: '9ccc7380-04a9-4ac8-9eda-05c57ff62987', category: 'coding',
    start_utc: stamp, end_utc: null, note: 'Fixture note',
  }
  let recorded: WorkloadSession | undefined
  await page.route('**' + preparationPath + '?days=*', route => route.fulfill({ json: fixture }))
  await page.route('**' + workloadPath + '**', async route => {
    if (route.request().method() === 'GET') {
      return route.fulfill({ json: { active: recorded?.end_utc === null ? recorded : null, recent: recorded ? [recorded] : [] } })
    }
    if (route.request().url().endsWith('/end')) {
      recorded = { ...session, end_utc: stamp }
      return route.fulfill({ json: recorded })
    }
    expect(route.request().postDataJSON()).toEqual({ category: 'coding', note: 'Fixture note' })
    recorded = session
    return route.fulfill({ status: 201, json: session })
  })
  await page.goto('/intelligence')
  await expect(page.getByText('Preliminary dataset', { exact: true })).toBeVisible()
  await expect(page.getByText('80.0%', { exact: true })).toBeVisible()
  await page.getByText('Show feature availability (1)', { exact: true }).click()
  await expect(page.getByRole('rowheader', { name: 'cpu_pct_mean_30s' })).toBeVisible()
  await page.getByLabel('Workload category').selectOption('coding')
  await page.getByLabel('Optional non-sensitive note').fill('Fixture note')
  await page.getByRole('button', { name: 'Start workload session' }).click()
  await expect(page.getByRole('button', { name: 'End workload session' })).toBeVisible()
  await page.getByRole('button', { name: 'End workload session' }).click()
  await expect(page.getByRole('button', { name: 'Start workload session' })).toBeVisible()
  await page.getByText('Recent workload sessions (1)', { exact: true }).click()
  await expect(page.getByRole('region', { name: 'Workload history' })).toContainText('Fixture note')
})

test('live feature report, collector timings and workload history are visible on loopback', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with the Day 4 local Windows backend.')
  const prep = page.waitForResponse(response => response.url().includes(preparationPath) && response.ok())
  const workload = page.waitForResponse(response => response.url().endsWith(workloadPath) && response.ok())
  await page.goto('/intelligence')
  const data = await (await prep).json()
  await workload
  expect(data.features.length).toBeGreaterThan(0)
  expect(data.coverage.recorded_starts).toBeGreaterThan(0)
  await expect(page.getByText('Show feature availability (' + data.features.length + ')')).toBeVisible()
  await expect(page.getByRole('button', { name: /workload session/ })).toBeVisible()
  await expect(page.getByText('Stage timings', { exact: true })).toBeVisible()
  await page.getByText('Stage timings', { exact: true }).click()
  await expect(page.getByText(/Process enumeration · \d+ observations/)).toBeVisible()
})
