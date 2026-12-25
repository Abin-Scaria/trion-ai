'use strict'
const { chromium } = require('playwright')
const { createInterface } = require('node:readline')
const { basename } = require('node:path')

const [executablePath, mode] = process.argv.slice(2)
const fixture = mode === 'fixture'
const pages = new Set(['https://www.python.org/', 'https://www.microsoft.com/', 'https://www.wikipedia.org/'])
const reply = data => process.stdout.write(JSON.stringify(data) + '\n')

async function main() {
  if (!['chrome.exe', 'msedge.exe'].includes(basename(executablePath).toLowerCase())) throw Error('Unsupported browser')
  const browser = await chromium.launch({ executablePath, headless: fixture })
  const input = createInterface({ input: process.stdin, crlfDelay: Infinity })
  input.on('close', () => { void browser.close() })
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', acceptDownloads: false, javaScriptEnabled: false })
    const page = await context.newPage()
    let approved = ''
    await context.route('**/*', route => {
      const request = route.request()
      if (request.url() !== approved || request.method() !== 'GET' || !request.isNavigationRequest() ||
          request.frame() !== page.mainFrame() || request.redirectedFrom()) return route.abort()
      if (fixture) return route.fulfill({ contentType: 'text/html', body: '<title>TRION fixture</title><p>Local browser fixture</p>' })
      return route.continue()
    })
    reply({ verified: true, ready: true, version: browser.version() })
    for await (const line of input) {
      const { operation, url } = JSON.parse(line)
      const requested = new URL(url)
      const search = requested.origin === 'https://www.google.com' && requested.pathname === '/search' &&
        requested.searchParams.size === 1 && /^[a-zA-Z0-9 ._-]{1,80}$/.test(requested.searchParams.get('q') || '')
      if ((!pages.has(url) && !search) || requested.username || requested.password || requested.hash ||
          context.pages().length !== 1 || page.isClosed()) throw Error('Invalid scope')
      const start = performance.now()
      if (operation === 'navigate' && page.url() === 'about:blank') {
        approved = url
        const result = await page.goto(url, { timeout: 8000, waitUntil: 'domcontentloaded' })
        if (!result?.ok() || page.url() !== approved || result.request().redirectedFrom()) throw Error('Unverified navigation')
        reply({ verified: true, total_ms: Math.round(performance.now() - start) })
      } else if (operation === 'read' && approved === url && page.url() === approved) {
        const text = await page.locator('body').innerText({ timeout: 2000 })
        if (!text.trim() || page.url() !== approved || /password|sign.in|credential|payment|token/i.test(text)) throw Error('Protected content')
        reply({ verified: true, result: text.trim().slice(0, 600), total_ms: Math.round(performance.now() - start) })
      } else throw Error('Unapproved operation')
    }
  } finally {
    input.close()
    await browser.close()
  }
}
main().catch(() => { reply({ verified: false }); process.exitCode = 1 })
