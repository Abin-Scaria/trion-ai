import { expect, test } from '@playwright/test'

test('Vision needs separate owner consent and stops its tracks locally', async ({ page }) => {
  await page.addInitScript(() => {
    sessionStorage.setItem('trion-memory-owner', 'fixture-key')
    Object.defineProperty(navigator.mediaDevices, 'getDisplayMedia', { value: () => {
      const canvas = document.createElement('canvas')
      canvas.width = 320
      canvas.height = 160
      canvas.getContext('2d')!.fillRect(0, 0, 320, 160)
      const stream = canvas.captureStream(5)
      const track = stream.getVideoTracks()[0]
      Object.defineProperty(track, 'label', { value: 'Disposable fixture' })
      track.getSettings = () => ({ displaySurface: 'window' })
      const stop = track.stop.bind(track)
      track.stop = () => { document.body.dataset.visionStopped = 'yes'; stop() }
      return Promise.resolve(stream)
    } })
  })
  const target = '12345678-0000-4000-a000-123456789012'
  let phase = 'off'
  let response = ''
  await page.route('**/api/v1/live/**', async route => {
    const request = route.request()
    const fields = request.postDataJSON()
    const action = new URL(request.url()).pathname.split('/').at(-1)
    expect(request.headers()['x-trion-memory-key']).toBe('fixture-key')
    if (action === 'start') expect(fields.microphone).toBe(false)
    if (action === 'authorize') {
      expect(fields).toMatchObject({ approved: true, surface: 'window', cloud_screen_consent: false })
      phase = 'selecting'
    }
    if (action === 'select') {
      expect(fields).toMatchObject({ surface: 'window', target_id: target })
      phase = 'active'
    }
    if (action === 'frame') expect(fields.jpeg).toBeTruthy()
    if (action === 'text') {
      expect(fields).toMatchObject({ text: 'What is on my screen?', visual: true })
      response = 'Local OCR read a disposable fixture.'
    }
    if (action === 'stop') phase = 'off'
    const vision = { phase, target_id: target, fresh: true }
    if (request.url().includes('/vision/'))
      return route.fulfill({ json: { ...vision, lines: action === 'frame' ?
        [[{ text: 'Fixture text', x: 8, y: 6, width: 100, height: 30 }]] : [] } })
    return route.fulfill({ json: { phase: 'ready', response, vision } })
  })
  await page.goto('/live')
  await page.getByRole('button', { name: 'Start Live' }).click()
  await expect(page.getByText('Screen sharing off')).toBeVisible()
  await page.getByRole('button', { name: 'Authorize screen sharing' }).click()
  await page.getByRole('button', { name: 'Choose window' }).click()
  await expect(page.getByText('Screen sharing active', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Inspect frame' }).click()
  await expect(page.getByText('Fixture text')).toBeVisible()
  await page.getByRole('textbox', { name: 'Visual question' }).fill('What is on my screen?')
  await page.getByRole('button', { name: 'Ask about screen' }).click()
  await expect(page.getByText('Local OCR read a disposable fixture.')).toBeVisible()
  await page.getByRole('button', { name: 'Stop sharing' }).click()
  await expect(page.getByText('Screen sharing off')).toBeVisible()
  await expect(page.locator('body')).toHaveAttribute('data-vision-stopped', 'yes')
  await expect(page.getByText('Fixture text')).toHaveCount(0)
})
