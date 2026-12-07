import { expect, test } from '@playwright/test'

const api = process.env.VITE_API_URL || 'http://127.0.0.1:8001'
const profile = { id: 'technology', name: 'Technology reader', description: 'Test profile', history_count: 0 }
const stories = [
  { id: 'with-photo', title: 'Headline with publisher photo', category: 'Technology', image_url: 'https://images.example/valid.svg' },
  { id: 'broken-photo', title: 'Headline with blocked photo', category: 'World', image_url: 'https://images.example/missing.jpg' },
  { id: 'no-photo', title: 'Headline without photo metadata', category: 'Science', image_url: '' },
].map(story => ({ ...story, source_name: 'Synthetic publisher', provider_name: 'GDELT', tone: 'green', impression_id: 'image-test', url: 'https://publisher.example/' + story.id }))

test('publisher images load and failed or absent images retain artwork in feed and preview', async ({ page }) => {
  test.skip(process.env.VITE_PUBLIC_DEMO_MODE === 'true', 'Local Reader image regression')
  await page.route('https://images.example/**', route => route.request().url().endsWith('/valid.svg')
    ? route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80"><rect width="120" height="80" fill="#24664c"/></svg>'})
    : route.fulfill({status:404, body:'Not found'}))
  await page.route(api + '/api/**', route => {
    const path = new URL(route.request().url()).pathname
    const data = path === '/api/profiles' ? [profile]
      : path === '/api/feed' ? { impression_id:'image-test', profile_id:profile.id, tab:'for-you', category:'all', history_count:0, fallback:false, source_mode:'live', source_message:'Synthetic headlines', articles:stories, has_more:false, next_cursor:null }
      : path === '/api/history' ? {entries:[]} : {ok:true}
    return route.fulfill({json:data})
  })
  await page.goto('/reader')
  const good = page.locator('[data-article-id="with-photo"] .story-image')
  await expect(good).toHaveAttribute('data-image-state','loaded')
  expect(await good.locator('img').evaluate(img => (img as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
  const broken = page.locator('[data-article-id="broken-photo"] .story-image')
  await broken.scrollIntoViewIfNeeded()
  await expect(broken).toHaveAttribute('data-image-state','failed')
  await expect(broken.locator('img')).toHaveCount(0)
  await expect(broken.locator('.image-symbol')).toBeVisible()
  const absent = page.locator('[data-article-id="no-photo"] .story-image')
  await expect(absent).toHaveAttribute('data-image-state','failed')
  await expect(absent.locator('.image-symbol')).toBeVisible()
  await page.getByRole('button', {name:'Read preview: Headline with blocked photo',exact:true}).click()
  const dialog = page.getByRole('dialog').locator('.story-image')
  await expect(dialog).toHaveAttribute('data-image-state','failed')
  await expect(dialog.getByText('Publisher image unavailable')).toBeVisible()
})
