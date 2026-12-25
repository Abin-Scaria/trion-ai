import { expect, test } from '@playwright/test'

test('Activity polls incrementally, handles pause, and sends explicit history confirmations', async ({ page }) => {
  const time = new Date().toISOString()
  const base = { sequence: 1, at_utc: time, schema_version: 1, category: 'system', event_type: 'collector_started',
    description: 'Collector started', status: 'recorded', severity: 'info', credential_id: null, integration_id: null,
    client_id: null, request_id: null, model: null, provider: null, from_provider: null, policy: null, reason: null,
    compatibility: null, duration_ms: null, total_tokens: null, legacy: 0 }
  let records = [base]
  const calls: string[] = []
  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'activity-test-owner'))
  await page.route('**/api/v1/vault/**', route => route.fulfill({ json: route.request().url().endsWith('/settings')
    ? { pending_deletion: 0 } : [] }))
  await page.route('**/api/v1/activity/**', route => {
    const request = route.request()
    expect(request.headers()['x-trion-memory-key']).toBe('activity-test-owner')
    const url = new URL(request.url())
    if (url.pathname.endsWith('/events')) {
      const after = url.searchParams.get('after')
      calls.push(after === null ? 'initial' : after)
      return route.fulfill({ json: { events: after === null ? records : records.filter(row => row.sequence > Number(after)),
        watermark: Math.max(0, ...records.map(event => event.sequence)), cursor: null, more: false, as_of_utc: time, history_revision: 0 } })
    }
    if (url.pathname.endsWith('/analytics')) return route.fulfill({ json: {
      requests: { events: 0, completed: 0, failed: 0, cancelled: 0, unknown: 0 },
      usage: { input_tokens: null, output_tokens: null, total_tokens: null, routing_attempts: 0,
        upstream_attempts: 0, unknown_attempts: 0, total_reports: 0, rate_limits: 0, quota_events: 0, budget_blocks: 0 },
      latency: { measured: 0, average_ms: null, median_ms: null, p95_ms: null }, provider_switches: 0,
      active_clients: 0, clients: [], providers: [], provider_totals: [], series: [], estimated_cost_cents: null,
      pricing_available: false, retention_days: 30, free_only: true, running: false, health: [], holds: [], limits: [],
    } })
    if (url.pathname.endsWith('/delete')) {
      expect(request.postDataJSON()).toEqual({ ids: [2], confirm: 'DELETE SELECTED' })
      records = records.filter(record => record.sequence !== 2)
      return route.fulfill({ json: { deleted: 1 } })
    }
    return route.fulfill({ json: {} })
  })
  await page.goto('/api-manager')
  await page.getByRole('button', { name: 'Activity', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Collector started' })).toBeVisible()
  await expect(page.getByText('No gateway usage in this range.')).toBeVisible()
  const started = Date.now()
  records = [...records, { ...base, sequence: 2, description: 'Provider switch completed', event_type: 'provider_switch',
    category: 'gateway', status: 'completed', from_provider: null }]
  await expect(page.getByRole('button', { name: 'Provider switch completed' })).toBeVisible({ timeout: 9000 })
  console.log('Synthetic visible Activity poll latency ms', Date.now() - started)
  expect(calls).toContain('1')
  await expect(page.getByRole('button', { name: 'Collector started' })).toHaveCount(1)
  await page.getByRole('button', { name: 'Pause live updates' }).click()
  await expect(page.getByText(/Live updates paused/)).toBeVisible()
  await page.getByRole('button', { name: 'Provider switch completed' }).click()
  await expect(page.getByRole('region', { name: 'Event detail' })).toBeVisible()
  await page.getByRole('checkbox', { name: 'Select event 2' }).check()
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Delete selected' }).click()
  await expect(page.getByText('Selected activity deleted.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Provider switch completed' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Switching History', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Switching History' })).toBeVisible()
})
