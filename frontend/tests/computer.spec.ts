import { expect, test } from '@playwright/test'

test('Computer Use starts disarmed and presents verified outcomes from the scoped backend', async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'fixture-key'))
  const supported = ['click_element', 'focus_element']
  type State = { phase: string; supported: string[]; history: object[]; window_open?: boolean; target_id?: string
    target_title?: string; capture_id?: string; allowed?: string[]; remaining_seconds?: number }
  let state: State = { phase: 'disabled', supported, history: [] }
  await page.route('**/api/v1/live/**', async route => {
    const request = route.request()
    const action = new URL(request.url()).pathname.split('/').at(-1)
    const body = request.postDataJSON()
    if (action === 'prepare') {
      expect(body.approved).toBe(true)
      state = { ...state, phase: 'disabled', window_open: true, target_id: 'fixture-target', target_title: 'Fixture Workbench' }
    }
    if (action === 'authorize') {
      expect(body).toMatchObject({ target_id: 'fixture-target', capture_id: 'fixture-capture', actions: supported })
      state = { ...state, phase: 'ready', allowed: supported, remaining_seconds: 110, capture_id: 'fixture-capture' }
    }
    if (action === 'command') {
      expect(body.instruction).toBe('Click Settings')
      state = { ...state, history: [{ id: 'action', kind: 'click_element', expected: 'Settings panel appears',
        state: 'completed', detail: 'Observed the expected Workbench result.' }] }
    }
    if (action === 'control' && body.operation === 'emergency')
      state = { ...state, phase: 'disabled', window_open: false }
    if (request.url().includes('/computer/')) return route.fulfill({ json: state })
    return route.fulfill({ json: { phase: 'ready', computer: state,
      vision: { phase: 'active', target_id: 'fixture-capture', surface: 'window' } } })
  })
  await page.goto('/live')
  await page.getByRole('button', { name: 'Start Live' }).click()
  await expect(page.getByRole('heading', { name: 'Computer Use' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run command' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Open TRION Workbench' }).click()
  await page.getByRole('button', { name: 'Grant Workbench control' }).click()
  await page.getByRole('textbox', { name: 'Workbench command' }).fill('Click Settings')
  await page.getByRole('button', { name: 'Run command' }).click()
  await expect(page.getByText('Observed the expected Workbench result.', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'Stop computer control now' }).click()
  await expect(page.getByRole('button', { name: 'Open TRION Workbench' })).toBeVisible()
})
