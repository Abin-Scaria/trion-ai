import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import type { Evaluation, FeedbackRecord } from '../src/api/feedback'

const key = 'r'.repeat(43)
const instant = '2026-12-10T12:00:00Z'
const reportId = '437f4bbe-b7d0-449e-a8f6-e4a56931f204'
const feedbackId = '47e29f31-eb86-4412-8036-cfeada15b4ec'
const sessionPath = '**/api/v1/assistant/sessions/**'
const memorySummary = { total: 0, diagnostics: 0, incidents: 0, open_incidents: 0, resolved_incidents: 0, payload_bytes: 0,
  record_limit: 500, search_mode: 'fts5', settings: { retention_days: 90, response_detail: 'standard' } }
const evaluation: Evaluation = { before_report_id: reportId, after_report_id: feedbackId, before_window: null,
  after_window: null, state: 'insufficient_evidence', limitations: ['Observe matching workloads before comparing.'],
  changes: [{ metric: 'cpu', unit: 'percent', before: 94, after: 40, delta: -54, comparable: false, direction: 'lower', note: null }] }
const record: FeedbackRecord = { id: feedbackId, report_id: reportId, target: 'recommendation', scope: 'cpu',
  memory_id: '12c62fcb-befc-49fe-baa2-dfe54fcd5b39', recommendation_id: 'cpu-sustained', rating: 'helpful',
  attempted: true, outcome: 'persists', created_utc: instant, updated_utc: instant, evidence_utc: instant, notes: 'Owner fixture.',
  evaluation, evaluation_state: 'insufficient_evidence' }

test('assistant response rating requires explicit owner confirmation', async ({ page }) => {
  let posts = 0
  await page.addInitScript(value => sessionStorage.setItem('trion-memory-owner', value), key)
  await page.route(sessionPath, route => route.fulfill({ json: {
    session_id: feedbackId, active_request: null, turns: [{ request_id: feedbackId, user_message: 'Check CPU',
      requested_utc: instant, events: [], error: null, reply: {
        provider: 'local', summary: 'CPU inspected.', observations: [], contributors: [], recommendations: [],
        missing: [], model_limits: [], evidence: [], save_report_id: reportId, save_scope: 'cpu',
      } }],
  } }))
  await page.route('**/api/v1/feedback/records', async route => {
    posts++
    expect(route.request().headers()['x-trion-memory-key']).toBe(key)
    expect(route.request().postDataJSON()).toMatchObject({ report_id: reportId, target: 'response', rating: 'not_helpful',
      attempted: null, outcome: 'pending' })
    await route.fulfill({ status: 201, json: { ...record, target: 'response', rating: 'not_helpful', attempted: null,
      outcome: 'pending', memory_id: null, recommendation_id: null } })
  })
  await page.goto('/assistant')
  await page.getByRole('button', { name: 'Not helpful', exact: true }).click()
  expect(posts).toBe(0)
  await page.getByRole('button', { name: 'Confirm owner feedback' }).click()
  await expect(page.getByText('Owner feedback saved locally.')).toBeVisible()
  expect(posts).toBe(1)
})

test('memory feedback exposes comparison limitations and supports correction, export and confirmed deletion', async ({ page }) => {
  let active: FeedbackRecord | null = structuredClone(record)
  await page.addInitScript(value => sessionStorage.setItem('trion-memory-owner', value), key)
  await page.route('**/api/v1/memory/summary', route => route.fulfill({ json: memorySummary }))
  await page.route('**/api/v1/memory/records?*', route => route.fulfill({ json: [] }))
  await page.route('**/api/v1/feedback/**', async route => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/history')) return route.fulfill({ json: active ? [active] : [] })
    if (url.pathname.endsWith('/outcomes')) return route.fulfill({ json: [] })
    if (url.pathname.endsWith('/readiness')) return route.fulfill({ json: {
      version: 'trion-feedback-v1', rows: active ? 1 : 0, response_rows: 0, attempted_rows: active ? 1 : 0,
      comparable_labelled_reports: 0, state: 'insufficient_feedback', limitations: ['Owner labels are not anomaly labels.'],
    } })
    if (url.pathname.endsWith('/export')) return route.fulfill({ json: { rows: active ? [active] : [], next_offset: null } })
    if (url.pathname.endsWith('/delete')) {
      expect(route.request().postDataJSON().confirmation).toBe('DELETE')
      active = null
      return route.fulfill({ json: { deleted: true } })
    }
    if (route.request().method() === 'PATCH') {
      expect(route.request().postDataJSON().rating).toBe('partially_helpful')
      active = { ...record, ...route.request().postDataJSON() }
    }
    return route.fulfill({ json: active })
  })
  await page.goto('/memory')
  const history = page.getByRole('region', { name: 'Feedback history' })
  await expect(history.getByText('Insufficient feedback for learning')).toBeVisible()
  await history.getByRole('button', { name: /Helpful.*cpu/ }).click()
  await expect(history.getByRole('region', { name: 'Before-and-after evidence' }).getByText('Not comparable')).toBeVisible()
  await expect(history.getByText('Observe matching workloads before comparing.')).toBeVisible()
  await history.getByLabel('Rating').selectOption('partially_helpful')
  await history.getByRole('button', { name: 'Confirm owner feedback' }).click()
  await expect(history.getByText('Owner feedback saved locally.')).toBeVisible()
  const download = page.waitForEvent('download')
  await history.getByRole('button', { name: 'Export feedback dataset' }).click()
  expect((await download).suggestedFilename()).toBe('trion-feedback.json')
  await history.getByRole('button', { name: 'Delete this feedback' }).click()
  await history.getByRole('button', { name: 'Confirm feedback deletion' }).click()
  await expect(history.getByText(/No owner feedback is saved/)).toBeVisible()
})

test('live feedback readiness and owner archive are unmodified by verification', async ({ page, request }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Requires the local Windows backend.')
  const owner = (await readFile('../data/telemetry.sqlite3.memory.key', 'ascii')).trim()
  const live = await request.get('/api/v1/feedback/readiness', { headers: { 'X-TRION-Memory-Key': owner } })
  expect(live.ok()).toBe(true)
  const { rows } = await live.json()
  await page.goto('/memory')
  await page.getByLabel('System Memory owner key').fill(owner)
  await page.getByRole('button', { name: 'Unlock System Memory' }).click()
  const history = page.getByRole('region', { name: 'Feedback history' })
  await expect(history.getByText(new RegExp('^' + rows + ' saved ·'))).toBeVisible()
  if (!rows) await expect(history.getByText(/No owner feedback is saved/)).toBeVisible()
})
