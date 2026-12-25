import { expect, test } from '@playwright/test'

test('owner manages the gateway listener and sees actual control responses', async ({ page }) => {
  const token = 'trion-test-client-placeholder'
  const target = { provider: 'ollama', model: null, credential_id: null, account: null, project: null,
    remote_consent: false, paid_opt_in: false, day_cents: 0, month_cents: 0, day_requests: 100, day_tokens: 250000,
    profiles: ['coding', 'general', 'reasoning'] }
  let running = false
  let clients: { id: string; label: string }[] = []
  let policy = { profile: 'automatic', local_fallback: true, failover: true, cross_provider_context: false,
    free_only: true, max_concurrent: 2, max_context_tokens: 8192, targets: [target] }
  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'fixture-key'))
  await page.route('**/api/v1/vault/**', route => route.fulfill({
    json: route.request().url().endsWith('/settings') ? { pending_deletion: 0 } : [],
  }))
  await page.route('**/api/v1/gateway**', async route => {
    const request = route.request()
    expect(request.headers()['x-trion-memory-key']).toBe('fixture-key')
    const path = new URL(request.url()).pathname.split('/gateway')[1]
    const events = [{ sequence: 1, at_utc: new Date(0).toISOString(), provider: 'ollama', model: 'test-model',
      credential_alias: null, input_tokens: null, output_tokens: null, total_tokens: null, latency_ms: 7,
      status: 'completed', failover_reason: 'provider_connection' }]
    if (!path) return route.fulfill({ json: { running, policy, events, clients, active: [], endpoint: 'http://127.0.0.1:8765/v1',
      providers: [{ provider: 'ollama', status: 'unchecked', checked_model: null }] } })
    if (path === '/start') running = true
    if (path === '/stop') running = false
    if (path === '/policy') policy = request.postDataJSON()
    if (path === '/clients') {
      clients = [{ id: 'fixture', label: request.postDataJSON().label }]
      return route.fulfill({ json: { id: 'fixture', token } })
    }
    if (request.method() === 'DELETE') clients = []
    return route.fulfill({ json: { running } })
  })

  await page.goto('/api-manager')
  await page.getByRole('button', { name: 'Gateway', exact: true }).click()
  await expect(page.getByText('Stopped', { exact: false }).first()).toBeVisible()
  await page.getByRole('button', { name: 'Start gateway' }).click()
  await expect(page.getByRole('button', { name: 'Stop gateway' })).toBeVisible()
  await page.getByLabel('Routing mode').selectOption('local-only')
  await page.getByRole('button', { name: 'Save policy' }).click()
  await expect(page.getByText('Gateway policy saved.')).toBeVisible()
  expect(policy.profile).toBe('local-only')
  await page.getByLabel('Client label').fill('Fixture coding client')
  await page.getByRole('button', { name: 'Create client token' }).click()
  await expect(page.getByLabel('New token shown once')).toHaveValue(token)
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain(token)
  await page.getByRole('button', { name: 'Hide token' }).click()
  await expect(page.getByLabel('New token shown once')).toHaveCount(0)
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Revoke Fixture coding client' }).click()
  await expect(page.getByText('No gateway clients.')).toBeVisible()
  await page.getByRole('button', { name: 'Stop gateway' }).click()
  await expect(page.getByRole('button', { name: 'Start gateway' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Gateway requests' })).toBeVisible()
  await expect(page.getByText(/Usage unknown.*Previous route provider connection/)).toBeVisible()
})
