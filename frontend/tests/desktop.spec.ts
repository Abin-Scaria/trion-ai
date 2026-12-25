import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import type { ActionRecord, DesktopStatus } from '../src/api/desktop'

const owner = 'd'.repeat(43)
const time = '2026-12-11T12:00:00Z'
const id = '1be405d1-d877-42e7-8d79-bd47a3a1f115'
const target = { id: 'shutdown', label: 'Shut down this computer', kind: 'shutdown' as const, sensitive: true, available: true }
const base: DesktopStatus = {
  phase: 'disabled', enabled: false, mode: null, expires_utc: null, muted: false, mic_active: false, level: 0,
  providers: { microphones: 1, microphone_names: ['Mock Array'], voices: [{ name: 'Fixture', culture: 'en-US' }],
    recognizers: ['en-US'], probe: 'ready' },
  settings: { voice: null, rate: 0, volume: 65, speak: true, sensitivity: .6 },
  wake_available: false, wake_phrase: 'Hey Trion', capture_id: null, captured_text: null, detail: 'Voice is disabled.',
  result: null, action: { authorized: false, desktop_unlocked: true, expires_utc: null,
    history_persistent: true, targets: [target], pending: null, confirmation_challenge: null },
}

test('assistant shows real event-driven mic state and gates a mocked power countdown', async ({ page }) => {
  const state = structuredClone(base)
  let recorded: ActionRecord | null = null
  let confirmations = 0
  const challenge = 'v'.repeat(32)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.addInitScript(key => sessionStorage.setItem('trion-memory-owner', key), owner)
  await page.route('**/api/v1/desktop/**', async route => {
    const path = new URL(route.request().url()).pathname
    expect(route.request().headers()['x-trion-memory-key']).toBe(owner)
    if (path.endsWith('/voice/enable')) {
      expect(route.request().postDataJSON()).toMatchObject({ mode: 'push_to_talk', consent: true })
      Object.assign(state, { enabled: true, mode: 'push_to_talk', phase: 'standby' })
    } else if (path.endsWith('/voice/capture')) {
      Object.assign(state, { phase: 'listening', mic_active: true, level: .63, detail: 'Listening locally.' })
    } else if (path.endsWith('/voice/stop')) {
      Object.assign(state, { phase: 'standby', mic_active: false, level: 0 })
    } else if (path.endsWith('/actions/arm')) {
      Object.assign(state.action, { authorized: true, expires_utc: time })
    } else if (path.endsWith('/actions/propose')) {
      recorded = { id, target: 'shutdown', label: target.label, kind: 'shutdown', state: 'awaiting_confirmation',
        detail: 'Owner confirmation is required. Save unsaved work first.', requested_utc: time, updated_utc: time,
        confirmation_expires_utc: time, submit_utc: null }
      Object.assign(state.action, { pending: recorded, confirmation_challenge: challenge })
    } else if (path.endsWith('/actions/confirm') && recorded) {
      expect(route.request().postDataJSON()).toMatchObject({ action_id: id, target: 'shutdown', challenge })
      confirmations++
      recorded = { ...recorded, state: 'countdown', submit_utc: new Date(Date.now() + 20_000).toISOString() }
      Object.assign(state.action, { pending: recorded, confirmation_challenge: null })
    } else if (path.endsWith('/actions/cancel') && recorded) {
      recorded = { ...recorded, state: 'cancelled', detail: 'Cancelled before Windows submission.' }
      state.action.pending = null
    }
    return route.fulfill({ json: path.endsWith('/history') ? (recorded ? [recorded] : []) : state })
  })
  await page.goto('/assistant')
  const section = page.getByRole('region', { name: 'Voice and Windows actions' })
  await expect(section.getByRole('button', { name: 'Enable hands-free mode' })).toBeDisabled()
  await section.getByRole('button', { name: 'Enable push-to-talk' }).click()
  await section.getByRole('button', { name: 'Push to talk' }).click()
  await expect(page.locator('.core-status')).toHaveText('Listening')
  await expect.poll(async () => page.locator('.voice-track i').last().evaluate(node => (node as HTMLElement).offsetHeight)).toBeGreaterThan(2)
  expect(await page.locator('.core-orbit').first().evaluate(node => getComputedStyle(node).animationName)).toBe('none')
  await section.getByRole('button', { name: 'Cancel voice activity' }).click()
  await expect(page.locator('.core-status')).not.toHaveText('Listening')
  await section.getByRole('button', { name: /Enable actions/ }).click()
  await section.getByRole('combobox', { name: 'Registered target' }).selectOption('shutdown')
  await section.getByRole('button', { name: 'Request selected action' }).click()
  expect(confirmations).toBe(0)
  await section.getByRole('button', { name: 'Confirm Shut down this computer' }).click()
  await expect.poll(() => confirmations).toBe(1)
  await expect(section.getByText(/Windows submission in/)).toBeVisible()
  await section.getByRole('button', { name: 'Cancel pending action' }).click()
  await expect(section.getByText(/Cancelled before Windows submission/)).toBeVisible()
})

test('live Windows desktop readiness opens with the microphone inactive', async ({ page }) => {
  test.skip(process.env.TRION_VERIFY_LIVE !== '1', 'Requires the live Windows desktop backend.')
  const secret = (await readFile('../data/telemetry.sqlite3.memory.key', 'ascii')).trim()
  await page.addInitScript(key => sessionStorage.setItem('trion-memory-owner', key), secret)
  await page.goto('/assistant')
  const controls = page.getByRole('region', { name: 'Voice and Windows actions' })
  await expect(controls.getByText(/Hey Trion model unavailable/)).toBeVisible()
  await expect(controls.getByRole('button', { name: 'Enable hands-free mode' })).toBeDisabled()
  await expect(page.getByText('Voice disabled', { exact: true })).toBeVisible()
})
