import { expect, test } from '@playwright/test'
import { baselinePath, type BaselineArtifact, type BaselineComparison } from '../src/api/baselines'

const timestamp = '2026-12-09T13:00:00Z'
const feature = {
  feature: 'cpu_pct', unit: '%', count: 120, median: 18, mad: 2, iqr: 5, p05: 12,
  p95: 32, scale: 3, scale_method: 'mad' as const,
}
const candidate: BaselineArtifact = {
  version: '9325ea75-190c-421b-8962-a86157ea82fb', previous_version: null, created_at_utc: timestamp,
  configuration: { days: 2, threshold: 3.5 }, splits: [
    { split: 'train', rows: 120, complete_rows: 120, first_utc: timestamp, last_utc: timestamp },
    { split: 'validation', rows: 12, complete_rows: 12, first_utc: timestamp, last_utc: timestamp },
    { split: 'test', rows: 0, complete_rows: 0, first_utc: null, last_utc: null },
  ],
  dataset: { coverage_pct: 7.92 },
  session_coverage: {
    known_runs: 1, recorded_starts: 1, recorded_stops: 0, unclosed_runs: 0, expected_samples: 100,
    observed_samples: 95, coverage_pct: 95, unknown_observations: 37, unexpected_gaps: 1,
    between_closed_runs_gaps: 0, unknown_gaps: 2,
  },
  decisions: [{ feature: 'cpu_pct', unit: '%', selected: true, reason: 'Selected from training observations.',
    training_observations: 120, correlated_with: null, correlation: null }],
  profiles: [{ context: 'general', training_rows: 120, train_start_utc: timestamp, train_end_utc: timestamp,
    features: [feature] }],
  evaluations: [],
  operational_active: false, evaluation_ready: false,
  blockers: ['Sampling coverage · 7.92% · minimum 80%'],
}

test('explicit candidate build displays training evidence and keeps live scoring disabled', async ({ page }) => {
  let generated = false
  await page.route(/\/api\/v1\/intelligence\/baselines$/, async route => {
    if (route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toEqual({ days: 2, threshold: 3.5 })
      generated = true
      return route.fulfill({ status: 201, json: candidate })
    }
    await route.fulfill({ json: { pipeline_ready: true, candidate: generated ? candidate : null, operational_active: false } })
  })
  await page.route('**' + baselinePath + '/deviations', route => route.fulfill({ json: {
    version: generated ? candidate.version : null, observation_utc: timestamp, workload: 'coding',
    owner_labelled: true, profile: 'general', profile_source: 'general', operational_active: false,
    explanation: 'Latest readings compared with candidate training ranges. Live deviation scores and alerts are disabled.',
    comparisons: [{ feature: 'cpu_pct', unit: '%', observed: 24, median: 18, variability: 3,
      variability_method: 'mad', p05: 12, p95: 32, score: null, direction: null,
      explanation: 'Range comparison only. Operational scoring is disabled.' }],
  } satisfies BaselineComparison }))
  await page.goto('/intelligence')
  const section = page.getByRole('region', { name: 'Personalized statistical baseline' })
  await expect(section.getByText('No baseline candidate has been built.')).toBeVisible()
  await expect(section.getByText('Operational scoring disabled', { exact: true })).toBeVisible()
  await section.getByRole('button', { name: 'Build baseline candidate' }).click()
  await expect(section.getByText('Preliminary candidate. Evaluation readiness gates are pending.')).toBeVisible()
  await expect(section.getByText(candidate.version)).toBeVisible()
  await expect(section.getByText(/general profile fallback/)).toBeVisible()
  await expect(section.getByRole('region', { name: 'Latest candidate comparisons' })).toContainText('24%')
  await section.getByText('General training statistics', { exact: true }).click()
  await expect(section.getByRole('region', { name: 'General training statistics' })).toContainText('18%')
  expect(await section.getByText(/Unusually high|Unusually low/).count()).toBe(0)
})

test('live personalized baseline renders the real candidate and training-only evidence', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with the Day 5 backend and an explicitly built local baseline.')
  const response = page.waitForResponse(item => item.url().endsWith(baselinePath) && item.ok())
  await page.goto('/intelligence')
  const result = await (await response).json()
  expect(result.candidate.decisions).toHaveLength(105)
  expect(result.operational_active).toBe(false)
  const section = page.getByRole('region', { name: 'Personalized statistical baseline' })
  await expect(section.getByText(result.candidate.version)).toBeVisible()
  await expect(section.getByText('Operational scoring disabled', { exact: true })).toBeVisible()
})
