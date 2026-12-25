import { expect, test } from '@playwright/test'

test('integration review requires approval and activity redacts tokens and config content', async ({ page }) => {
  const endpoint = 'http://127.0.0.1:8765/v1'
  const fakeToken = 'fixture-one-time-token'
  const calls: string[] = []
  let connected = false
  let manual = false
  let disconnect = false
  const openCode = () => ({ id: 'opencode', name: 'OpenCode', installed: true, version: '2.2.1', supported_version: '2.2.1',
    automatic: true, manual: true, instructions: 'Edit only after review.', documentation: null, configuration_found: true,
    state: connected ? 'connection_verified' : 'not_configured', configured: connected, client_id: null,
    revoked: false, has_backup: connected, default_model: connected })
  const cline = () => ({ ...openCode(), id: 'cline', name: 'Cline', automatic: false, configured: manual,
    instructions: 'Select OpenAI Compatible.', state: 'manual_setup_required', has_backup: false })
  const status = () => ({ gateway_running: true, endpoint, model: 'trion-auto', tools: [openCode(), cline()],
    events: [{ sequence: 1, tool: 'opencode', action: 'configuration_backup_created', at_utc: new Date(0).toISOString() }] })

  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'fixture-owner'))
  await page.route('**/api/v1/vault/**', route => route.fulfill({
    json: route.request().url().endsWith('/settings') ? { pending_deletion: 0 } : [],
  }))
  await page.route('**/api/v1/gateway', route => route.fulfill({ json: {
    running: false, endpoint, active: [], policy: {}, events: [], clients: [], providers: [],
  } }))
  await page.route('**/api/v1/integrations**', route => {
    const request = route.request()
    expect(request.headers()['x-trion-memory-key']).toBe('fixture-owner')
    const path = new URL(request.url()).pathname.split('/integrations')[1]
    calls.push(path)
    if (!path || path === '/refresh') return route.fulfill({ json: status() })
    if (path === '/opencode/preview') {
      const fields = request.postDataJSON()
      disconnect = fields.action === 'disconnect'
      if (!disconnect) expect(fields.set_default).toBe(true)
      return route.fulfill({ json: { id: 'fixture', changes: ['Encrypted backup', 'Current-user configuration'],
        scope: 'Current-user OpenCode opencode.jsonc', action: fields.action, expires_in_seconds: 180 } })
    }
    if (path === '/approve/fixture') {
      expect(request.postDataJSON()).toEqual({ approved: true })
      connected = !disconnect
      return route.fulfill({ json: { state: connected ? 'connection_verified' : 'disconnected' } })
    }
    if (path === '/cline/manual') {
      expect(request.postDataJSON()).toEqual({ approved: true })
      manual = true
      return route.fulfill({ json: { token: fakeToken } })
    }
    return route.fulfill({ status: 404, json: {} })
  })
  await page.goto('/api-manager')
  await page.getByRole('button', { name: 'Integrations', exact: true }).click()
  await expect(page.getByText('Gateway running', { exact: false })).toBeVisible()
  await page.getByLabel('Search tools').fill('OpenCode')
  await expect(page.getByRole('article', { name: 'Cline' })).toHaveCount(0)
  await page.getByLabel('Set TRION Auto as global default').check()
  await page.getByRole('button', { name: 'Connect OpenCode' }).click()
  await expect(page.getByRole('region', { name: 'Configuration preview' })).toBeVisible()
  expect(calls).not.toContain('/approve/fixture')
  await page.getByRole('button', { name: 'Approve connect' }).click()
  const card = page.getByRole('article', { name: 'OpenCode' })
  await expect(card.getByText('Connection verified')).toBeVisible()
  await expect(card.getByText(/Live inference unverified/)).toBeVisible()
  await card.getByRole('button', { name: 'Disconnect OpenCode' }).click()
  await page.getByRole('button', { name: 'Approve disconnect' }).click()
  await expect(card.getByText('Not configured')).toBeVisible()
  await page.getByLabel('Search tools').fill('Cline')
  await page.getByRole('button', { name: 'Manual setup for Cline' }).click()
  await expect(page.getByText('Select OpenAI Compatible.')).toBeVisible()
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Create client token' }).click()
  await expect(page.getByRole('button', { name: 'Copy one-time token' })).toBeVisible()
  await expect(page.locator('body')).not.toContainText(fakeToken)
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain(fakeToken)
})
