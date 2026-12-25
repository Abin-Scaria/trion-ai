import { expect, test } from '@playwright/test'
import { diagnosticsRoot as root, type DiagnosticObservation, type DiagnosticReport } from '../src/api/diagnostics'

const stamp = '2026-12-10T09:00:00Z'
const cpu: DiagnosticObservation = { metric: 'cpu', value: 93, unit: 'percent', observed_utc: stamp,
  freshness: 'current', quality: 'valid', flags: [] }
const base: DiagnosticReport = {
  id: 'fa373573-2412-5faa-8d43-2fb0f5921321', created_utc: stamp, scope: 'general',
  assessment: 'no_supported_pressure', observations: [{ ...cpu, value: 20 }], findings: [], evidence: [],
  contributors: [], recommendations: [], processes: { observation_utc: null, freshness: 'unavailable',
    quality: 'unavailable', flags: [], processes: [], limitation: 'No snapshot.' },
  model_readiness: { models: [] }, research_sources: {}, missing_evidence: [], limitations: [],
}

test('diagnostics shows scoped evidence and explicit loading, unavailable, stale, and error states', async ({ page }) => {
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  await page.route('**' + root + '/summary', async route => {
    await pending
    await route.fulfill({ json: base })
  })
  const report: DiagnosticReport = {
    ...base, scope: 'cpu', assessment: 'conditions_observed', observations: [cpu],
    findings: [{ id: 'cpu-high', category: 'cpu', status: 'observed',
      title: 'High CPU utilization at the latest sample', observation: cpu,
      threshold: { operator: 'at_least', value: 85, unit: 'percent', description: 'Host CPU.' },
      history: { start_utc: '2026-12-10T08:58:00Z', end_utc: stamp, valid_samples: 25, expected_samples: 24,
        median: 40, maximum: 93, detail: 'Continuous valid samples.' },
      evidence_ids: ['latest'], limitations: ['A single sample does not establish sustained pressure.'] }],
    evidence: [{ id: 'latest', label: 'Latest host sample', endpoint: '/api/v1/metrics/latest',
      start_utc: null, end_utc: stamp, available: true }],
    contributors: [{ finding_id: 'cpu-high', explanation: 'An aligned process snapshot is unavailable.',
      strength: 'insufficient_evidence', evidence_ids: ['latest'], contradictions: [], alternatives: [],
      missing_information: ['Current process snapshot.'], processes: [] }],
    recommendations: [{ finding_id: 'cpu-high', action: 'Review CPU use in Windows Task Manager.',
      reason: 'The host reading crossed the configured threshold.', expected_benefit: 'Inspect the workload.',
      limitation: 'Save work before closing applications.', manual_action_required: true }],
  }
  await page.route('**' + root + '/resources/cpu', route => route.fulfill({ json: report }))
  await page.route('**' + root + '/resources/telemetry', route => route.fulfill({ json: {
    ...base, scope: 'telemetry', assessment: 'insufficient_evidence',
    observations: [{ ...cpu, freshness: 'stale' }],
  } }))
  await page.route('**' + root + '/resources/memory', route => route.fulfill({ status: 404 }))
  await page.route('**' + root + '/resources/storage', route => route.fulfill({ status: 503 }))
  await page.goto('/intelligence')
  const section = page.getByRole('region', { name: 'Diagnostics' })
  await expect(section.getByText(/Loading diagnostics/)).toBeVisible()
  release()
  await expect(section.getByText('No supported resource pressure observed', { exact: true })).toBeVisible()
  const scope = section.getByLabel('Diagnostic scope')
  await scope.selectOption('cpu')
  await section.locator('summary').filter({ hasText: 'High CPU utilization at the latest sample' }).click()
  await expect(section.getByText(/Threshold ≥ 85.0%/)).toBeVisible()
  await expect(section.getByText(/25 valid \/ 24 expected samples/)).toBeVisible()
  await expect(section.getByRole('link', { name: 'Latest host sample' })).toHaveAttribute('href', '/api/v1/metrics/latest')
  await expect(section.getByText('Review CPU use in Windows Task Manager.')).toBeVisible()
  await expect(section.getByText('An aligned process snapshot is unavailable.')).toBeVisible()
  await scope.selectOption('telemetry')
  await expect(section.getByText(/stale · valid/)).toBeVisible()
  await scope.selectOption('memory')
  await expect(section.getByText('The running backend does not provide diagnostics.')).toBeVisible()
  await scope.selectOption('storage')
  await expect(section.getByText(/Could not load diagnostics/)).toBeVisible()
})

test('live Windows diagnostic readings match their timestamped SQLite evidence', async ({ page, request }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Run with the local Windows collector.')
  const response = page.waitForResponse(item => item.url().endsWith(root + '/summary') && item.ok())
  await page.goto('/intelligence')
  const report: DiagnosticReport = await (await response).json()
  const hostCpu = report.observations.find(item => item.metric === 'cpu')
  expect(hostCpu?.observed_utc).toBeTruthy()
  const start = hostCpu!.observed_utc!
  const end = new Date(Date.parse(start) + 1000).toISOString()
  const evidence = await request.get('/api/v1/metrics/history', { params: { start, end, limit: 5 } })
  expect(evidence.ok()).toBe(true)
  const samples = (await evidence.json()).samples as { timestamp_utc: string; cpu_pct: number | null }[]
  expect(samples.find(item => item.timestamp_utc === start)?.cpu_pct).toBe(hostCpu!.value)
  expect(report.model_readiness.models.every(item => !item.operational_active)).toBe(true)
  const evidenceIds = new Set(report.evidence.map(item => item.id))
  expect(report.findings.every(item => item.evidence_ids.every(id => evidenceIds.has(id)))).toBe(true)
  const section = page.getByRole('region', { name: 'Diagnostics' })
  await expect(section.getByRole('term').filter({ hasText: /^Host CPU$/ })).toBeVisible()
  await section.getByText('Evidence limitations and model readiness').click()
  await expect(section.getByText(/Operational anomaly scoring, predictions, and alerts are disabled/)).toBeVisible()
})
