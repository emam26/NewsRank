import { expect, test, type Page } from '@playwright/test'

const smokeFeed = {
  impression_id: 'playwright-impression',
  profile_id: 'technology',
  tab: 'for-you',
  category: 'all',
  topic_preference_boost: 0.3,
  history_count: 0,
  fallback: false,
  source_mode: 'demo',
  source_message: 'Playwright stub data',
  ranking_mode: 'heuristic',
  articles: [
    {
      id: 'playwright-story-1',
      category: 'Technology',
      title: 'Playwright smoke test story',
      summary: 'Deterministic story content for the browser smoke test.',
      impression_id: 'playwright-impression',
      ranking_score: 0.735,
      ranking_preference_boost: 0.3,
      ranking_features: { recent_popularity: 0.22, content_similarity: 0.31, category_interest: 0.2 },
    },
  ],
}

async function stubApi(page: Page, withMore = false, withExposureFlags = false, allExposed = false) {
  let exposureCount = 0
  const feedRequests: URL[] = []
  const exposureImpressions: string[] = []
  const cursorImpressions: string[] = []
  const eventImpressions: string[] = []
  await page.route('http://127.0.0.1:8001/api/**', async (route) => {
    const { pathname } = new URL(route.request().url())
    const requestUrl = new URL(route.request().url())
    let body: unknown

    switch (pathname) {
      case '/api/feed':
        feedRequests.push(requestUrl)
        const impressionId = `playwright-impression-${feedRequests.length}`
        const country = requestUrl.searchParams.get('country') || undefined
        if (requestUrl.searchParams.has('cursor') && withMore) {
          cursorImpressions.push(impressionId)
          const article = { ...smokeFeed.articles[0], id: 'playwright-story-2', title: 'Second paged story', previously_exposed: withExposureFlags ? false : undefined }
          body = { ...smokeFeed, country, impression_id: impressionId, articles: [{ ...article, impression_id: impressionId }], has_more: false, next_cursor: null }
        } else {
          const articles = withExposureFlags
            ? allExposed
              ? Array.from({ length: 20 }, (_, index) => ({ ...smokeFeed.articles[0], id: `previously-exposed-${index}`, title: `Previously exposed story ${index}`, previously_exposed: true }))
              : [{ ...smokeFeed.articles[0], previously_exposed: true }, { ...smokeFeed.articles[0], id: 'playwright-story-new', title: 'No prior exposure story', previously_exposed: false }]
            : smokeFeed.articles
          body = { ...smokeFeed, country, impression_id: impressionId, articles: articles.map((article) => ({ ...article, impression_id: impressionId })), has_more: withMore, next_cursor: withMore ? 'snapshot:20' : null }
        }
        break
      case '/api/profiles':
        body = [{ id: 'technology', name: 'Technology reader', description: 'Demo profile', history_count: 0 }]
        break
      case '/api/history':
        body = { entries: [] }
        break
      case '/api/results':
        body = {
          available: true,
          status: 'ready',
          dataset: 'MIND-small',
          holdout_impressions: 90,
          models: {
            recent_popularity: { ndcg_at_10: 0.31, mrr: 0.4 },
            tfidf_similarity: { ndcg_at_10: 0.33, mrr: 0.42 },
            lightgbm_lambdarank: { ndcg_at_10: 0.35, mrr: 0.44 },
          },
          delta_vs_recent_popularity: {
            tfidf_similarity: { ndcg_at_10: 0.02, mrr: 0.02 },
            lightgbm_lambdarank: { ndcg_at_10: 0.04, mrr: 0.04 },
          },
          simulations: {
            zero_history: { label: 'simulation', lightgbm_lambdarank: { ndcg_at_10: 0.334, mrr: 0.43 } },
            short_history_at_most_3: { impressions: 12, lightgbm_lambdarank: { ndcg_at_10: 0.32, mrr: 0.4 } },
            impressions_with_at_least_one_clicked_item_unseen_in_training: { impressions: 8, lightgbm_lambdarank: { ndcg_at_10: 0.29, mrr: 0.37 } },
          },
          retrieval: { sampled_impressions: 30, clicked_item_recall_at_100: 0.612, eligible_clicked_items: 60, clicked_items: 70, eligible_fraction: 0.857 },
        }
        break
      case '/api/health':
        body = { status: 'ok', model_loaded: false, live_ranker_enabled: false }
        break
      case '/api/metrics':
        body = { requests: 0, p50_ms: null, p95_ms: null }
        break
      case '/api/load-test':
        body = { available: false, status: 'not_run', message: 'No load-test report attached.' }
        break
      case '/api/source-health':
        body = { providers: [], recent_checks: [], history_scope: 'Test stub.' }
        break
      case '/api/engagement':
        body = { served_items: 1, viewport_exposures: exposureCount, previewed_items: 0, publisher_clicked_items: 0, exposure_rate: 0, note: 'Test stub.', position_funnel: [] }
        break
      case '/api/exposures':
        exposureCount += route.request().method() === 'POST' ? 1 : 0
        if (route.request().method() === 'POST') exposureImpressions.push(route.request().postDataJSON().impression_id)
        body = { ok: true, duplicate: exposureCount > 1 }
        break
      case '/api/events':
        if (route.request().method() === 'POST') eventImpressions.push(route.request().postDataJSON().impression_id)
        body = { ok: true, duplicate: false }
        break
      default:
        body = {}
    }

    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'access-control-allow-origin': '*' },
      body: JSON.stringify(body),
    })
  })
  return { exposureCount: () => exposureCount, feedRequests, exposureImpressions, cursorImpressions, eventImpressions }
}

test('loads the Reader, opens Model Studio, and returns to the Reader', async ({ page }) => {
  await stubApi(page)
  await page.goto('/')

  await expect(page.getByRole('heading', { name: 'Good reading starts here.' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Playwright smoke test story' })).toBeVisible()

  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await expect(page.getByRole('heading', { name: 'Model overview' })).toBeVisible()

  await page.getByRole('button', { name: 'Reader', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Good reading starts here.' })).toBeVisible()
})

test('filters to stories without a prior viewport exposure', async ({ page }) => {
  await stubApi(page, false, true)
  await page.goto('/')

  await expect(page.getByText('Previously in view', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: /No recorded exposure/ }).click()

  await expect(page.getByRole('heading', { name: 'No prior exposure story' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Playwright smoke test story' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /No recorded exposure/ })).toHaveAttribute('aria-pressed', 'true')
})

test('keeps an empty exposure filter from auto-loading pages', async ({ page }) => {
  const tracking = await stubApi(page, true, true, true)
  await page.goto('/')
  await page.getByRole('button', { name: /No recorded exposure/ }).click()
  await expect(page.getByText('No stories without recorded exposure', { exact: true })).toBeVisible()
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
  await page.waitForTimeout(300)
  expect(tracking.feedRequests.some((url) => url.searchParams.has('cursor'))).toBe(false)

  await page.getByRole('button', { name: 'Load more stories' }).click()
  await expect(page.getByRole('heading', { name: 'Second paged story' })).toBeVisible()
})

test('records one viewport exposure after a story card remains visible', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/')
  const card = page.getByTestId('story-card').first()
  await card.scrollIntoViewIfNeeded()

  await expect.poll(tracking.exposureCount, { timeout: 5_000 }).toBe(1)
  await page.waitForTimeout(1_200)
  expect(tracking.exposureCount()).toBe(1)

  await page.getByRole('button', { name: 'Refresh feed' }).click()
  await expect.poll(tracking.exposureCount, { timeout: 5_000 }).toBe(2)
  expect(new Set(tracking.exposureImpressions).size).toBe(2)
})

test('loads another page while scrolling and records it against its own impression', async ({ page }) => {
  const tracking = await stubApi(page, true)
  await page.goto('/')
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))

  await expect(page.getByRole('button', { name: 'Read preview: Second paged story' })).toBeVisible()
  expect(tracking.feedRequests.some((url) => url.searchParams.has('cursor'))).toBe(true)
  expect(tracking.cursorImpressions).toHaveLength(1)

  await page.getByRole('button', { name: 'Read preview: Second paged story' }).click()
  await expect(page.getByRole('heading', { name: 'Second paged story' })).toBeVisible()
  await expect.poll(() => tracking.eventImpressions.length).toBe(1)
  expect(tracking.eventImpressions[0]).toBe(tracking.cursorImpressions[0])
})

test('continues scrolling when every story in the first page is hidden', async ({ page }) => {
  const tracking = await stubApi(page, true)
  await page.addInitScript(() => localStorage.setItem('newsrank.hidden.v1', JSON.stringify({ technology: ['playwright-story-1'] })))
  await page.goto('/')

  await expect(page.getByRole('heading', { name: 'Second paged story' })).toBeVisible()
  expect(tracking.feedRequests.some((url) => url.searchParams.has('cursor'))).toBe(true)
})

test('shows scores from the feed and actual evaluation response fields', async ({ page }) => {
  await stubApi(page)
  await page.goto('/')
  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Ranking inspector' }).click()
  await expect(page.getByText('0.735', { exact: true })).toBeVisible()
  await expect(page.getByText('0.310', { exact: true })).toBeVisible()
  await expect(page.getByText('0.300', { exact: true }).first()).toBeVisible()

  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Evaluations' }).click()
  await expect(page.getByText('0.612', { exact: true })).toBeVisible()
  await expect(page.getByText('+0.040', { exact: true }).first()).toBeVisible()
  await expect(page.getByText(/12 impressions/)).toBeVisible()
})

test('sends local topic preferences and hidden stories with feed requests', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'Reading preferences' }).click()
  await page.getByRole('button', { name: 'Sports', exact: true }).click()
  await expect.poll(() => tracking.feedRequests.some((url) => url.searchParams.get('preferred_topics')?.includes('sports'))).toBe(true)
  expect(tracking.feedRequests.at(-1)?.searchParams.get('preferred_topics')).toContain('sports')

  await page.getByRole('button', { name: 'Back to my feed' }).click()
  await page.getByRole('button', { name: 'Read preview' }).click()
  await page.getByRole('button', { name: 'Hide from feed' }).click()
  await expect.poll(() => tracking.feedRequests.at(-1)?.searchParams.get('hidden_ids')).toBe('playwright-story-1')
})

test('country selector requests country-focused headlines and shows the active country', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/')

  await page.getByLabel('News country').selectOption('BD')

  await expect.poll(() => tracking.feedRequests.some((url) => url.searchParams.get('country') === 'BD')).toBe(true)
  await expect(page.getByText('Country focus · Bangladesh')).toBeVisible()
})
