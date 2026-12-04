import { expect, test } from '@playwright/test'

const apiBase = process.env.VITE_API_URL || 'http://127.0.0.1:8001'

test.skip(process.env.NEWSRANK_PG_BROWSER_SMOKE !== 'true', 'Run separately against the isolated PostgreSQL-backed API.')
test.setTimeout(120_000)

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
  await page.goto('/')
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
  await secondPage.goto('/')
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
