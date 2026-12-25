import { expect, test } from '@playwright/test'

test('Live requires owner access and starts without microphone permission', async ({ page }) => {
  await page.goto('/live')
  await expect(page.getByRole('heading', { name: 'TRION Live' })).toBeVisible()
  await expect(page).toHaveTitle('TRION Live | TRION AI')
  await expect(page.getByRole('banner')).toContainText('TRION Live')
  await expect(page.getByRole('button', { name: 'Start Live' })).toBeDisabled()
  await expect(page.getByLabel('Allow microphone for this session')).not.toBeChecked()

  await page.addInitScript(() => sessionStorage.setItem('trion-memory-owner', 'fixture-key'))
  let phase = 'ready'
  let response = ''
  let session = ''
  await page.route('**/api/v1/live/**', async route => {
    const request = route.request()
    expect(request.headers()['x-trion-memory-key']).toBe('fixture-key')
    const data = request.postDataJSON()
    if (request.url().endsWith('/start')) {
      expect(data).toMatchObject({ microphone: false, microphone_consent: false, actions_consent: false, provider: 'local' })
      session = data.session_id
    } else {
      expect(data.session_id).toBe(session)
      if (request.url().endsWith('/text')) {
        expect(data.text).toBe('Check CPU')
        phase = 'speaking'
        response = 'Fixture diagnostic response'
      }
      if (data.operation === 'interrupt') phase = 'interrupted'
      if (data.operation === 'emergency' || data.operation === 'end') phase = 'ended'
    }
    await route.fulfill({ json: { phase, speaker_active: phase === 'speaking', mic_active: false, response } })
  })
  await page.reload()
  await page.getByRole('button', { name: 'Start Live' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Ready' })).toBeVisible()
  await page.getByRole('textbox', { name: 'Live message' }).fill('Check CPU')
  await page.getByRole('button', { name: 'Send' }).click()
  await expect(page.getByText('Fixture diagnostic response')).toBeVisible()
  await expect(page.getByText('Windows speech active')).toBeVisible()
  await page.getByRole('button', { name: 'Interrupt response' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Interrupted' })).toBeVisible()
  await page.getByRole('button', { name: 'Emergency stop' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Ended' })).toBeVisible()
})
