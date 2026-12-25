import { expect, test } from '@playwright/test'
import { modelsPath, type ModelCandidate } from '../src/api/isolation'

const stamp = '2026-12-09T14:00:00Z'
const version = '7387ae91-8055-4acc-b82d-aabcb634d08d'
const unscored = {
  rows: 16, jointly_scoreable: 14, first_utc: stamp, last_utc: stamp,
  forest_scores: null, statistical_scores: null, forest_crossings: null, statistical_crossings: null,
  forest_only: null, statistical_only: null, both: null, neither: null, inference_per_row_us: null,
  associated_deviations: [], strongest_utc: null, strongest_workload: null, strongest_score: null,
  feature_distributions: {},
}
const candidate: ModelCandidate = {
  version, baseline_version: '22226f30-d615-4ea4-88ad-be46598157d4', created_at_utc: stamp,
  configuration: { seed: 42, estimators: 100, max_samples: 256, contamination: 'auto' },
  artifact_checksum: 'fixture', previous_holdout_cutoff_utc: stamp, examined_through_utc: stamp,
  evaluation_status: 'pending_fresh_data', evaluation_ready: false, operational_active: false,
  features: [{ feature: 'cpu_pct', unit: '%', transformation: 'identity' },
    { feature: 'network_rx_bytes_per_sec', unit: 'B/s', transformation: 'log1p' }],
  profiles: [{ context: 'general', training_rows: 200, first_utc: stamp, last_utc: stamp,
    effective_max_samples: 200, score_threshold: 0.5 }],
  dataset: { recorded_samples: 234, coverage_pct: 9.8 },
  session_coverage: { coverage_pct: 100, observed_samples: 16, expected_samples: 16 },
  baseline_audit: { replay_complete: true, owner_labelled_rows: 0, near_zero_scale_features: [],
    training_correlations: {}, partitions: [] },
  comparisons: [{ context: 'general', validation: { ...unscored, split: 'validation' },
    test: { ...unscored, split: 'test' } }],
  validation_preprocessing: null,
  blockers: ['Each fresh partition needs 100 jointly scoreable rows and 10 sample-supported minutes.'],
}

test('explicit Isolation Forest training keeps insufficient holdouts and alerts gated', async ({ page }) => {
  let built = false
  await page.route('**' + modelsPath, async route => {
    if (route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toEqual(candidate.configuration)
      built = true
      return route.fulfill({ status: 201, json: candidate })
    }
    return route.fulfill({ json: {
      pipeline_ready: true, training_available: true, training_in_progress: false,
      operational_active: false, candidates: built ? [{ version, created_at_utc: stamp }] : [],
      latest: built ? candidate : null,
    } })
  })
  await page.route('**' + modelsPath + '/' + version + '/evidence', route => route.fulfill({ json: {
    observation_utc: stamp, workload: 'unlabelled', profile: 'general', row_complete: true,
    operational_score: null, explanation: 'Operational scoring is disabled.', comparisons: [],
  } }))
  await page.goto('/intelligence')
  const section = page.getByRole('region', { name: 'Isolation Forest' })
  await expect(section.getByText('No Isolation Forest candidate has been trained.')).toBeVisible()
  await expect(section.getByText('Operational alerts disabled', { exact: true })).toBeVisible()
  await section.getByRole('button', { name: 'Train experimental candidate' }).click()
  await expect(section.getByText(version)).toBeVisible()
  await expect(section.getByText('Fresh holdouts insufficient')).toBeVisible()
  await expect(section.getByText('Scores withheld pending sufficient fresh observations.').first()).toBeVisible()
  await section.getByText('Selected features and transforms (2)').click()
  await expect(section.getByText('log1p · B/s', { exact: true })).toBeVisible()
  await expect(section.getByText('Operational alerts disabled', { exact: true })).toBeVisible()
})

test('live Isolation Forest candidate displays real local results without enabling alerts', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with a real explicitly trained Day 6 candidate.')
  const response = page.waitForResponse(item => item.url().endsWith(modelsPath) && item.ok())
  await page.goto('/intelligence')
  const result = await (await response).json()
  expect(result.latest.artifact_checksum).toMatch(/^[a-f0-9]{64}$/)
  expect(result.latest.profiles[0].training_rows).toBeGreaterThanOrEqual(100)
  const section = page.getByRole('region', { name: 'Isolation Forest' })
  await expect(section.getByText(result.latest.version)).toBeVisible()
  await expect(section.getByRole('heading', { name: 'Fresh chronological comparison' })).toBeVisible()
  await expect(section.getByText('Operational alerts disabled', { exact: true })).toBeVisible()
})
