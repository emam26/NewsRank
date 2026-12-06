import { expect, test } from '@playwright/test'

test('approved V3 landing has all public sections, no embedded product, and real Reader links', async ({ page }) => {
  const apiRequests: string[] = []
  page.on('request', request => {
    if (new URL(request.url()).pathname.startsWith('/api/')) apiRequests.push(request.url())
  })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(/Good reading\s*starts here\./)
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
  for (const title of ['Make room for', 'News, on', 'Read. Discover.', 'Read with more']) {
    await expect(page.getByRole('heading', { name: new RegExp(title.replaceAll('.', '\\.')) })).toBeVisible()
  }
  await expect(page.getByRole('navigation', { name: 'Footer navigation' })).toBeVisible()
  await expect(page.getByText(/Model Studio|model evaluations|Homepage design prototype/i)).toHaveCount(0)
  await expect(page.getByRole('navigation', { name: 'Reader navigation' })).toHaveCount(0)
  await expect(page.getByTestId('story-card')).toHaveCount(0)
  await expect(page.locator('a[href="/reader"]')).toHaveCount(4)
  expect(apiRequests).toEqual([])
  await page.getByRole('link', { name: 'Explore the Reader' }).click()
  await expect(page).toHaveURL(/\/reader$/)
  await expect(page.getByRole('navigation', { name: 'Reader navigation' })).toBeVisible()
})

test('reading-benefit tabs preserve the original content and keyboard controls', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  const tabs = page.getByRole('tablist', { name: 'Reading benefits' })
  const panel = page.getByRole('tabpanel')
  await expect(panel).toContainText('A little more of what you love.')
  await tabs.getByRole('tab', { name: /Broaden your perspective/ }).click()
  await expect(panel).toContainText('The world is bigger than one headline.')
  await expect(tabs.getByRole('tab', { name: /Broaden your perspective/ })).toHaveAttribute('aria-selected', 'true')
  await page.keyboard.press('End')
  await expect(panel).toContainText('Good stories are worth keeping.')
  await page.keyboard.press('Home')
  await expect(panel).toContainText('A little more of what you love.')
  await page.keyboard.press('ArrowUp')
  await expect(panel).toContainText('Good stories are worth keeping.')
})

for (const width of [320, 390]) {
  test('landing mobile navigation and layout at ' + width + 'px', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/')
    const menu = page.getByRole('button', { name: 'Open navigation' })
    const nav = page.getByRole('navigation', { name: 'Main navigation' })
    await expect(menu).toBeVisible()
    await expect(nav).toBeHidden()
    await menu.click()
    await expect(nav).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(nav).toBeHidden()
    await expect(menu).toBeFocused()
    await menu.click()
    await nav.getByRole('link', { name: 'Your experience' }).click()
    await expect(page).toHaveURL(/#experience$/)
    await expect(nav).toBeHidden()
    await page.getByRole('tab', { name: /Return to what matters/ }).click()
    await expect(page.getByRole('tabpanel')).toContainText('Good stories are worth keeping.')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
    await expect(page.getByRole('link', { name: 'Open NewsRank' })).toHaveAttribute('href', '/reader')
  })
}
