import { expect, test } from '@playwright/test'

test('application review binds to the exact task and displays verified results', async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'fixture-key'))
  const id = '056c2b59-64c8-4e5c-b3af-c10ecc092c27'
  const steps = ['First number', 'Plus', 'Second number', 'Result'].map(expected => ({ expected, verified: false }))
  let task: object | null = null
  let approvals = 0
  await page.route('**/api/v1/live/**', async route => {
    const request = route.request()
    const body = request.postDataJSON()
    if (request.url().endsWith('/plan')) {
      expect(body).toMatchObject({ app: 'calculator', value: '12 + 7', operation: 'calculate', inspect: false })
      task = { id, app: body.app, operation: body.operation, value: body.value, phase: 'awaiting_authorization',
        steps, index: 0, identity: {} }
    }
    if (request.url().endsWith('/applications/control')) {
      expect(body).toMatchObject({ task_id: id, operation: 'approve', confirmed: true })
      approvals++
      task = { ...task, phase: 'completed', index: 4, steps: steps.map(step => ({ ...step, verified: true })),
        identity: { title: 'Calculator', executable: 'CalculatorApp.exe' }, result: '19' }
    }
    await route.fulfill({ json: { phase: 'ready', application: task, applications: {
      calculator: true, notepad: true, vscode: true, edge: true, chrome: false,
    } } })
  })
  await page.goto('/live')
  await page.getByRole('button', { name: 'Start Live' }).click()
  const panel = page.getByRole('region', { name: 'Application tasks' })
  await panel.getByLabel('Arithmetic').fill('12 + 7')
  await panel.getByRole('button', { name: 'Review application task' }).click()
  await expect(panel.getByText('12 + 7', { exact: true })).toBeVisible()
  expect(approvals).toBe(0)
  await panel.getByRole('button', { name: 'Approve exact task' }).click()
  await expect(panel.getByText('19', { exact: true })).toBeVisible()
  await expect(panel.getByText(/Verified/)).toHaveCount(4)
  expect(approvals).toBe(1)
})
