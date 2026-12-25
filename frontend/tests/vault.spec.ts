import { expect, test } from '@playwright/test'

test('API Manager protects credentials and requires confirmation for validation and deletion', async ({ page }) => {
  await page.goto('/api-manager')
  await expect(page.getByRole('heading', { name: 'Vault locked' })).toBeVisible()
  await page.getByRole('button', { name: 'Integrations' }).click()
  await expect(page.getByRole('heading', { name: 'Vault locked' })).toBeVisible()

  const fake = 'browser-only-test-value'
  let record: Record<string, unknown> | undefined
  const operations: string[] = []
  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'fixture-key'))
  await page.route('**/api/v1/vault/**', async route => {
    const request = route.request()
    expect(request.headers()['x-trion-memory-key']).toBe('fixture-key')
    const path = new URL(request.url()).pathname.slice('/api/v1/vault'.length)
    const method = request.method()
    if (path === '/providers') return route.fulfill({ json: [{ id: 'nvidia', name: 'NVIDIA NIM / Nemotron', validation: 'remote' }] })
    if (path === '/settings') return route.fulfill({ json: { pending_deletion: 0 } })
    if (path === '/activity') return route.fulfill({ json: [] })
    if (method === 'GET') return route.fulfill({ json: record ? [record] : [] })
    operations.push(method + ' ' + path)
    const fields = request.postDataJSON()
    if (method === 'POST' && path === '/credentials') {
      expect(fields.secret).toBe(fake)
      record = { id: 'test-id', ...fields, secret: undefined, masked: '••••••••', health: 'not_validated' }
    } else if (method === 'POST' && record) {
      expect(fields).toEqual({ confirmed: true })
      record = { ...record, health: 'available', reason: 'catalog_verified' }
    } else if (method === 'PATCH' && record) {
      record = { ...record, ...fields, health: fields.enabled ? 'available' : 'disabled' }
    } else if (method === 'DELETE') {
      expect(fields).toEqual({ confirmed: true })
      record = undefined
    }
    return route.fulfill({ json: record ?? { deleted: true } })
  })

  await page.reload()
  await expect(page.getByText('No credentials saved.')).toBeVisible()
  await page.getByLabel('Credential alias').fill('Test credential')
  const input = page.getByLabel('API key', { exact: true })
  await expect(input).toHaveAttribute('type', 'password')
  await input.fill(fake)
  await page.getByRole('button', { name: 'Save credential' }).click()
  await expect(input).toHaveValue('')
  const card = page.getByRole('article', { name: 'Test credential' })
  await expect(card).toContainText('••••••••')
  await expect(card).not.toContainText(fake)
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain(fake)
  page.once('dialog', dialog => dialog.dismiss())
  await card.getByRole('button', { name: 'Validate' }).click()
  expect(operations).toEqual(['POST /credentials'])
  page.once('dialog', dialog => dialog.accept())
  await card.getByRole('button', { name: 'Validate' }).click()
  await expect(card).toContainText('Catalog verified')
  page.once('dialog', dialog => dialog.accept())
  await card.getByRole('button', { name: 'Disable' }).click()
  await expect(card.getByRole('button', { name: 'Validate' })).toBeDisabled()
  page.once('dialog', dialog => dialog.accept())
  await card.getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('No credentials saved.')).toBeVisible()
})
