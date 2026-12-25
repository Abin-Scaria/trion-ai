import { expect, test } from '@playwright/test'

test('workflow preview requires approval and shows actual step results', async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'fixture-key'))
  let task: object | null = null
  const steps = [{ kind: 'click_element', expected: 'Settings panel appears', outcome: 'pending' },
    { kind: 'select_element', expected: 'Details tab is selected', outcome: 'pending' }]
  await page.route('**/api/v1/live/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/automation/create')) {
      expect(route.request().postDataJSON().objective).toBe('Open settings and select details')
      task = { id: 'fixture', label: 'Settings and Details', phase: 'awaiting_authorization', steps, index: 0 }
    }
    if (path.endsWith('/automation/control')) {
      expect(route.request().postDataJSON()).toMatchObject({ task_id: 'fixture', operation: 'approve', confirmed: true })
      task = { id: 'fixture', label: 'Settings and Details', phase: 'partially_completed', index: 1,
        steps: [{ ...steps[0], outcome: 'verified' }, { ...steps[1], outcome: 'unverified' }] }
    }
    await route.fulfill({ json: { phase: 'ready', automation: task } })
  })
  await page.goto('/live')
  await page.getByRole('button', { name: 'Start Live' }).click()
  const workflows = page.getByRole('region', { name: 'Workbench workflows' })
  await workflows.getByRole('textbox', { name: 'Workflow objective' }).fill('Open settings and select details')
  await workflows.getByRole('button', { name: 'Review plan' }).click()
  await expect(workflows.getByText('Settings panel appears', { exact: false })).toBeVisible()
  await workflows.getByRole('button', { name: 'Authorize and run' }).click()
  await expect(workflows.getByText('partially completed', { exact: false })).toBeVisible()
  await expect(workflows.getByText('unverified', { exact: true })).toBeVisible()
})
