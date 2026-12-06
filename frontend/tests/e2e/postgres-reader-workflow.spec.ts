import { expect, test } from '@playwright/test'

const apiBase = process.env.VITE_API_URL || 'http://127.0.0.1:8001'

test.skip(process.env.NEWSRANK_PG_BROWSER_SMOKE !== 'true', 'Run separately against the isolated PostgreSQL-backed API.')
test.setTimeout(120_000)

// Retain sanitized API failure evidence in CI when an actual browser workflow
// fails. In particular, distinguish rate limiting and authorization from a
// rendering timeout. These tests use disposable synthetic reader sessions.
test.beforeEach(async ({ page }, testInfo) => {
  const failures: string[] = []
  page.on('response', response => {
    const url = new URL(response.url())
    if (url.origin === new URL(apiBase).origin && url.pathname.startsWith('/api/') && response.status() >= 400) {
      failures.push(`${response.request().method()} ${url.pathname} HTTP ${response.status()}`)
      if (failures.length > 100) failures.shift()
    }
  })
  page.on('close', () => {
    if (failures.length) console.log('Sanitized browser API failures:\n' + failures.join('\n'))
  })
  await testInfo.attach('api-failure-log-policy', { body: 'Only API method, path and status are logged on page close.', contentType: 'text/plain' })
})

async function readerState(page: import('@playwright/test').Page) {
  return page.evaluate(async (base) => {
    const profiles = await fetch(`${base}/api/profiles`, { credentials: 'include' }).then((response) => response.json())
    const profile = profiles[0]
    const history = await fetch(`${base}/api/history?profile_id=${encodeURIComponent(profile.id)}`, { credentials: 'include' })
      .then((response) => response.json())
    return { profile, history }
  }, apiBase)
}

test('PostgreSQL reader session works on desktop and phone and isolates history', async ({ page, browser }) => {
  await page.goto('/reader')
  const firstStory = page.getByRole('button', { name: /Read preview/ }).first()
  await expect(firstStory).toBeVisible({ timeout: 90_000 })
  const firstProfile = (await readerState(page)).profile.id as string

  const eventResponse = page.waitForResponse((response) => response.url().includes('/api/events') && response.request().method() === 'POST')
  await firstStory.click()
  expect((await eventResponse).status()).toBe(200)
  await expect(page.getByRole('dialog').getByRole('status')).toContainText('Preview opening recorded. This does not mean the article was read.')
  expect((await readerState(page)).history.entries.length).toBeGreaterThan(0)

  await page.getByRole('button', { name: 'Close preview' }).click()
  await page.getByRole('button', { name: 'Reading preferences' }).click()
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: 'Clear history' }).click()
  await expect(page.getByText(/local interactions.*were cleared/)).toBeVisible()
  expect((await readerState(page)).history.entries).toHaveLength(0)

  await page.setViewportSize({ width: 390, height: 844 })
  await page.reload()
  await expect(page.getByRole('button', { name: /Read preview/ }).first()).toBeVisible({ timeout: 90_000 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()

  const secondContext = await browser.newContext()
  const secondPage = await secondContext.newPage()
  await secondPage.setViewportSize({ width: 390, height: 844 })
  await secondPage.goto('/reader')
  await expect(secondPage.getByRole('button', { name: /Read preview/ }).first()).toBeVisible({ timeout: 90_000 })
  const secondState = await readerState(secondPage)
  expect(secondState.profile.id).not.toBe(firstProfile)
  expect(secondState.history.entries).toHaveLength(0)
  expect(await secondPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
  await secondContext.close()

  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Evaluations' }).click()
  const evidence = page.getByRole('region', { name: 'Research experiment evidence' })
  await expect(evidence).toBeVisible()
  await expect(evidence.getByText('Selected local report is missing.').first()).toBeVisible()
})

// Exercise real browser state transitions and HTTP requests against the isolated
// PostgreSQL API. Do not mock application routes or depend on a particular news
// publisher being reachable; the source-mode contract is checked separately.
test('PostgreSQL Reader save, restore, backup, preferences and library round trip', async ({ page }) => {
  const event = (kind: string) => page.waitForResponse((response) => {
    if (!response.url().endsWith('/api/events') || response.request().method() !== 'POST') return false
    return response.request().postDataJSON().event_type === kind
  })
  const navigation = page.getByRole('navigation', { name: 'Reader navigation' })
  const preferences = page.getByRole('button', { name: 'Reading preferences' })
  await page.goto('/reader')
  const lead = page.getByTestId('story-card').first()
  await expect(lead).toBeVisible({ timeout: 90_000 })
  const id = (await lead.getAttribute('data-article-id'))!
  const profile = (await readerState(page)).profile.id
  const savedResponse = event('save')
  await lead.getByRole('button', { name: 'Save story', exact: true }).click()
  expect((await savedResponse).status()).toBe(200)
  await expect(lead.getByRole('button', { name: 'Remove saved story' })).toHaveAttribute('aria-pressed', 'true')
  // Feedback is deliberately separate from ranking interaction history.
  expect((await readerState(page)).history.entries).toHaveLength(0)

  await navigation.getByRole('button', { name: 'My library' }).click()
  await expect(page.getByRole('button', { name: 'Saved (1)', exact: true })).toBeVisible()
  await expect(page.getByTestId('story-card')).toHaveAttribute('data-article-id', id)
  await page.reload()
  await expect(page.getByTestId('story-card').first()).toBeVisible({ timeout: 90_000 })
  expect((await readerState(page)).profile.id).toBe(profile)
  await navigation.getByRole('button', { name: 'My library' }).click()
  await expect(page.getByRole('button', { name: 'Saved (1)', exact: true })).toBeVisible()

  const preview = event('preview_open')
  await page.getByTestId('story-card').first().getByRole('button', { name: /Read preview/ }).click()
  expect((await preview).status()).toBe(200)
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  const hide = event('hide')
  await dialog.getByRole('button', { name: 'Hide from feed' }).click()
  expect((await hide).status()).toBe(200)
  await expect(dialog).toHaveCount(0)

  await preferences.click()
  await expect(page.getByText('1 hidden in this browser for this profile.')).toBeVisible()
  const restore = event('unhide')
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  expect((await restore).status()).toBe(200)
  await expect(page.getByRole('button', { name: 'Restore', exact: true })).toBeDisabled()
  await page.getByRole('switch').click()
  const personalized = await page.getByRole('switch').getAttribute('aria-checked')
  await page.getByLabel('Topic spread').selectOption('balanced')
  await page.getByRole('button', { name: 'Science', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Science', exact: true })).toHaveAttribute('aria-pressed', 'true')

  await navigation.getByRole('button', { name: 'My library' }).click()
  await page.getByRole('button', { name: /^Following \(/ }).click()
  await page.getByRole('button', { name: 'Follow · Science' }).click()
  await expect(page.getByRole('button', { name: 'Following · Science' })).toHaveAttribute('aria-pressed', 'true')
  await preferences.click()
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export JSON' }).click()
  const download = await downloadPromise
  const path = await download.path()
  expect(path).toBeTruthy()
  const { readFile } = await import('node:fs/promises')
  const backup = JSON.parse(await readFile(path!, 'utf8'))
  expect(backup).toMatchObject({
    format: 'newsrank-reader-data', version: 1,
    data: {
      saved: [{ id }], hidden: [],
      preferences: { diversity: 'balanced', topics: ['science'] },
      followedTopics: ['science'],
    },
  })
  expect(backup.data).not.toHaveProperty('history')
  const unsave = event('unsave')
  await page.getByRole('button', { name: 'Clear saved' }).click()
  expect((await unsave).status()).toBe(200)
  await expect(page.getByRole('button', { name: 'Clear saved' })).toBeDisabled()
  await page.getByLabel('Choose Reader data export').setInputFiles(path!)
  await expect(page.getByRole('status')).toContainText('Reader data merged')
  await expect(page.getByRole('button', { name: 'Clear saved' })).toBeEnabled()
  // Imported browser-local data must not fabricate server interaction history.
  expect((await readerState(page)).history.entries).toHaveLength(1)

  await page.reload()
  await expect(page.getByTestId('story-card').first()).toBeVisible({ timeout: 90_000 })
  await preferences.click()
  await expect(page.getByLabel('Topic spread')).toHaveValue('balanced')
  await expect(page.getByRole('switch')).toHaveAttribute('aria-checked', personalized!)
  await expect(page.getByRole('button', { name: 'Science', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await navigation.getByRole('button', { name: 'My library' }).click()
  await page.getByRole('button', { name: /^Saved \(/ }).click()
  await expect(page.getByTestId('story-card')).toHaveAttribute('data-article-id', id)
})

test('PostgreSQL Reader search and every Model Studio page work against the real API', async ({ page }) => {
  await page.goto('/reader')
  await expect(page.getByTestId('story-card').first()).toBeVisible({ timeout: 90_000 })
  const navigation = page.getByRole('navigation', { name: 'Reader navigation' })
  await navigation.getByRole('button', { name: 'Headlines', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Explore the headlines.' })).toBeVisible()
  await expect(page.getByTestId('story-card').first()).toBeVisible({ timeout: 90_000 })
  await navigation.getByRole('button', { name: 'Search', exact: true }).click()
  await page.getByLabel('Search query').fill('science news')
  await page.getByLabel('Search time range').selectOption('7d')
  const searchResponse = page.waitForResponse((response) => response.url().endsWith('/api/search') && response.request().method() === 'POST')
  await page.locator('form.news-search').getByRole('button', { name: 'Search', exact: true }).click()
  const response = await searchResponse
  expect(response.status()).toBe(200)
  expect(response.request().postDataJSON()).toMatchObject({ query: 'science news', timespan: '7d', country: '' })
  const result = await response.json()
  expect(result.surface).toBe('search')
  expect(['live', 'live_cached', 'unavailable']).toContain(result.source_mode)
  if (result.source_mode === 'unavailable') {
    expect(result.articles).toHaveLength(0)
    await expect(page.getByText('Connected search sources are temporarily unavailable. Try again later.')).toBeVisible()
    await expect(page.getByText('No matching headlines', { exact: true })).toBeVisible()
  } else if (result.articles.length) {
    await expect(page.getByTestId('story-card').first()).toBeVisible()
  } else {
    await expect(page.getByText('No matching headlines', { exact: true })).toBeVisible()
  }
  await page.getByRole('button', { name: 'Save search', exact: true }).click()
  await navigation.getByRole('button', { name: 'My library' }).click()
  await page.getByRole('button', { name: /^Following \(/ }).click()
  await expect(page.getByRole('button', { name: /science news/ })).toBeVisible()
  await navigation.getByRole('button', { name: 'For you', exact: true }).click()
  await expect(page.getByTestId('story-card').first()).toBeVisible({ timeout: 90_000 })

  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  const studio = page.getByRole('navigation', { name: 'Model Studio navigation' })
  const pages = [
    ['Overview', 'Model overview'],
    ['Ranking inspector', 'Ranking inspector'],
    ['Evaluations', 'Evaluation & review'],
    ['Data & sources', 'Data & sources'],
    ['Serving health', 'Serving health'],
  ] as const
  for (const [name, heading] of pages) {
    await studio.getByRole('button', { name, exact: true }).click()
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible()
  }
  await expect(page.getByText('postgresql · schema 6', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Refresh evidence' }).click()
  await expect(page.getByText('postgresql · schema 6', { exact: true })).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  for (const [name, heading] of pages) {
    await page.getByRole('button', { name: 'Open Studio navigation' }).click()
    await studio.getByRole('button', { name, exact: true }).click()
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
  }
  await page.getByRole('button', { name: 'Reader', exact: true }).click()
  await expect(navigation.getByRole('button', { name: 'For you' })).toBeVisible()
})
