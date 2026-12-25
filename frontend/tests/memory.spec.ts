import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import { memoryRoot, type MemoryRecord, type MemorySummary } from '../src/api/memory'

const instant = '2026-12-10T10:00:00Z'
const id = 'c26c611f-7143-47ab-8bd6-48d796a38d01'
const owner = 's'.repeat(43)
const observation = { metric: 'cpu', value: 82, unit: 'percent' as const, observed_utc: instant,
  freshness: 'current' as const, quality: 'valid' as const, flags: [] }
const base: MemoryRecord = {
  id, category: 'cpu', kind: 'incident', status: 'open', title: 'CPU workload review', notes: 'Original owner note',
  created_utc: instant, updated_utc: instant, captured_utc: instant, expires_utc: '2027-01-10T10:00:00Z',
  relevance: ['Same resource category'], has_improved_outcome: false,
  snapshot: { source_report_id: id, captured_utc: instant, scope: 'cpu', assessment: 'conditions_observed',
    observed: [observation], findings: [], inferred: [], evidence: [{ id: 'latest', label: 'Latest host sample', end_utc: instant }],
    recommendations: [{ finding_id: 'cpu-high', action: 'Review CPU use', reason: 'Observed pressure', limitation: 'Manual review' }],
    limitations: ['Historical report.'], readiness: [] },
  evidence_availability: [{ evidence_id: 'latest', state: 'expired_or_missing' }], outcomes: [],
}

test('owner unlock, search, immutable evidence, outcome, local export and deletion', async ({ page }) => {
  let record: MemoryRecord | null = structuredClone(base)
  let keyword = ''
  await page.route('**' + memoryRoot + '/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.headers()['x-trion-memory-key'] !== owner)
      return route.fulfill({ status: 403, json: { detail: { message: 'Owner key rejected.' } } })
    if (url.pathname.endsWith('/summary')) {
      const summary: MemorySummary = { total: record ? 1 : 0, diagnostics: 0, incidents: record ? 1 : 0,
        open_incidents: record?.status === 'open' ? 1 : 0, resolved_incidents: record?.status === 'resolved' ? 1 : 0,
        payload_bytes: record ? 360 : 0, record_limit: 500, search_mode: 'fts5',
        settings: { retention_days: 90, response_detail: 'standard' } }
      return route.fulfill({ json: summary })
    }
    if (url.pathname.endsWith('/records')) {
      keyword = url.searchParams.get('q') ?? ''
      return route.fulfill({ json: record ? [record] : [] })
    }
    if (url.pathname.endsWith('/export')) return route.fulfill({ json: { records: record ? [record] : [] } })
    if (url.pathname.endsWith('/delete')) {
      expect(request.postDataJSON().confirmation).toBe('DELETE')
      record = null
      return route.fulfill({ json: { deleted: true } })
    }
    if (url.pathname.endsWith('/outcomes') && record) {
      const input = request.postDataJSON()
      expect(input.status).toBe('improved')
      record = { ...record, outcomes: [{ ...input, recorded_utc: instant, updated_utc: instant, after: null }] }
      return route.fulfill({ json: record })
    }
    if (request.method() === 'PATCH' && record) record = { ...record, ...request.postDataJSON() }
    return route.fulfill({ json: record })
  })
  await page.goto('/memory')
  await expect(page.getByRole('heading', { name: 'Owner access required' })).toBeVisible()
  await page.getByLabel('System Memory owner key').fill('invalid')
  await page.getByRole('button', { name: 'Unlock System Memory' }).click()
  await expect(page.getByRole('alert')).toHaveText('Owner key rejected.')
  await page.getByLabel('System Memory owner key').fill(owner)
  await page.getByRole('button', { name: 'Unlock System Memory' }).click()
  await page.getByLabel('Search saved memory').fill('workload')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect.poll(() => keyword).toBe('workload')
  await page.getByRole('button', { name: /CPU workload review/ }).click()
  await expect(page.getByText('82.0%')).toBeVisible()
  await page.getByText('Evidence provenance', { exact: true }).click()
  await expect(page.getByText(/expired or missing/)).toBeVisible()
  await page.getByRole('region', { name: 'Saved memory details' }).getByRole('combobox').first().selectOption('resolved')
  await page.getByRole('textbox', { name: 'Notes', exact: true }).fill('Owner follow-up')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByText('Saved changes locally.')).toBeVisible()
  await expect(page.getByText('82.0%')).toBeVisible()
  await page.getByText('Review CPU use', { exact: true }).click()
  await page.getByLabel('I attempted this recommendation').check()
  await page.getByRole('combobox', { name: 'Reported outcome', exact: true }).selectOption('improved')
  await page.getByRole('button', { name: 'Save owner outcome' }).click()
  await expect(page.getByText('Owner-reported outcome', { exact: true })).toBeVisible()
  await page.getByLabel('Select for export: CPU workload review').check()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export selected (1)' }).click()
  expect((await download).suggestedFilename()).toBe('trion-system-memory.json')
  await page.getByRole('button', { name: 'Delete this record' }).click()
  await page.getByRole('button', { name: 'Confirm deletion' }).click()
  await expect(page.getByRole('heading', { name: 'No saved memories yet' })).toBeVisible()
})

test('a diagnostic only saves its server report reference after owner confirmation', async ({ page }) => {
  let saves = 0
  await page.addInitScript(value => sessionStorage.setItem('trion-memory-owner', value), owner)
  await page.route('**/api/v1/diagnostics/summary', route => route.fulfill({ json: {
    id, scope: 'cpu', assessment: 'conditions_observed', created_utc: instant,
    observations: [observation], findings: [], evidence: [], contributors: [], recommendations: [],
    missing_evidence: [], limitations: [], model_readiness: { models: [] },
  } }))
  await page.route('**' + memoryRoot + '/records', async route => {
    saves += 1
    const input = route.request().postDataJSON()
    expect(input.report_id).toBe(id)
    expect(Object.keys(input).sort()).toEqual(['kind', 'notes', 'report_id', 'title'])
    await route.fulfill({ status: 201, json: base })
  })
  await page.goto('/intelligence')
  await page.locator('summary').filter({ hasText: 'Save to System Memory' }).press('Enter')
  await expect(page.getByRole('button', { name: 'Confirm local save' })).toBeVisible()
  expect(saves).toBe(0)
  await page.getByRole('button', { name: 'Confirm local save' }).click()
  await expect(page.getByRole('link', { name: 'View saved record' })).toBeVisible()
  expect(saves).toBe(1)
})

test('live archive loads the actual local record count without creating records', async ({ page, request }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Requires the running Windows memory-enabled backend.')
  const key = (await readFile('../data/telemetry.sqlite3.memory.key', 'ascii')).trim()
  const authorization = { 'X-TRION-Memory-Key': key }
  const actual = await request.get(memoryRoot + '/summary', { headers: authorization })
  expect(actual.ok()).toBe(true)
  await page.goto('/memory')
  await page.getByLabel('System Memory owner key').fill(key)
  await page.getByRole('button', { name: 'Unlock System Memory' }).click()
  const count = (await actual.json()).total
  await expect(page.locator('.memory-stat').filter({ hasText: 'Saved records' }).locator('strong')).toHaveText(String(count))
  await expect(page.getByRole('heading', { name: 'Diagnostic timeline' })).toBeVisible()
  if (!count) await expect(page.getByRole('heading', { name: 'No saved memories yet' })).toBeVisible()
})
