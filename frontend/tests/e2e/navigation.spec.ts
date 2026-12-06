import { expect, test, type Page } from '@playwright/test'

const apiBase = process.env.VITE_API_URL || 'http://127.0.0.1:8001'
import { readFile } from 'node:fs/promises'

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
  const feedbackEvents: string[] = []
  const searchRequests: { url: URL; body: Record<string, unknown> }[] = []
  const searchExposureImpressions: string[] = []
  await page.route(`${apiBase}/api/**`, async (route) => {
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
      case '/api/search': {
        const requestBody = route.request().postDataJSON() as Record<string, unknown>
        searchRequests.push({ url: requestUrl, body: requestBody })
        const searchImpressionId = `playwright-search-impression-${searchRequests.length}`
        body = {
          impression_id: searchImpressionId, profile_id: requestBody.profile_id,
          surface: 'search', source_mode: 'live', source_provider: 'GDELT', source_message: 'Search results from GDELT.',
          country: requestBody.country || undefined, timespan: requestBody.timespan,
          articles: [
            { ...smokeFeed.articles[0], id: 'search-story-1', impression_id: searchImpressionId, title: `Search: ${requestBody.query}`, source_name: 'Example News', provider_name: 'GDELT', url: 'https://example.com/news', related_ids: ['search-story-2'] },
            { ...smokeFeed.articles[0], id: 'search-story-2', impression_id: searchImpressionId, title: 'A related report on the same issue', source_name: 'World Ledger', provider_name: 'GDELT', url: 'https://worldledger.example/report' },
          ],
        }
        break
      }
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
          test_source: 'MINDsmall_dev; final holdout',
          model_labels: {
            random_order: 'Random order', recent_popularity: 'Most Popular', tfidf_similarity: 'TF-IDF similarity',
            hybrid_heuristic: 'Hybrid heuristic', logistic_regression: 'Logistic Regression',
            lightgbm_classifier: 'LightGBM Classifier', lightgbm_lambdarank: 'LightGBM LambdaRank',
            lightgbm_rank_xendcg: 'LightGBM RankXENDCG', xgboost_lambdamart: 'XGBoost LambdaMART',
          },
          models: {
            random_order: { auc: 0.5, ndcg_at_5: 0.12, ndcg_at_10: 0.19, mrr: 0.2 },
            recent_popularity: { auc: 0.61, ndcg_at_5: 0.28, ndcg_at_10: 0.31, mrr: 0.4 },
            tfidf_similarity: { auc: 0.63, ndcg_at_5: 0.3, ndcg_at_10: 0.33, mrr: 0.42 },
            hybrid_heuristic: { auc: 0.64, ndcg_at_5: 0.31, ndcg_at_10: 0.34, mrr: 0.43 },
            logistic_regression: { auc: 0.65, ndcg_at_5: 0.32, ndcg_at_10: 0.34, mrr: 0.43 },
            lightgbm_classifier: { auc: 0.66, ndcg_at_5: 0.33, ndcg_at_10: 0.345, mrr: 0.44 },
            lightgbm_lambdarank: { auc: 0.67, ndcg_at_5: 0.34, ndcg_at_10: 0.35, mrr: 0.44 },
            lightgbm_rank_xendcg: { auc: 0.66, ndcg_at_5: 0.335, ndcg_at_10: 0.348, mrr: 0.44 },
            xgboost_lambdamart: { auc: 0.67, ndcg_at_5: 0.34, ndcg_at_10: 0.351, mrr: 0.45 },
          },
          delta_vs_recent_popularity: {
            tfidf_similarity: { ndcg_at_10: 0.02, mrr: 0.02 },
            lightgbm_lambdarank: { ndcg_at_10: 0.04, mrr: 0.04 },
            xgboost_lambdamart: { ndcg_at_10: 0.041, mrr: 0.05 },
          },
          delta_vs_hybrid_heuristic: {
            random_order: { ndcg_at_10: -0.15 },
            recent_popularity: { ndcg_at_10: -0.03 },
            tfidf_similarity: { ndcg_at_10: -0.01 },
            logistic_regression: { ndcg_at_10: 0.0 },
            lightgbm_classifier: { ndcg_at_10: 0.005 },
            lightgbm_lambdarank: { ndcg_at_10: 0.01 },
            lightgbm_rank_xendcg: { ndcg_at_10: 0.008 },
            xgboost_lambdamart: { ndcg_at_10: 0.011 },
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
        body = {
          served_items: 1, viewport_exposures: exposureCount, previewed_items: 0, publisher_clicked_items: 0,
          feedback_action_counts: { save: 1, unsave: 0, hide: 1, unhide: 0 }, exposure_rate: 0, note: 'Test stub.', position_funnel: [],
          surfaces: {
            for_you: { served_items: 1, viewport_exposures: exposureCount, previewed_items: 0, publisher_clicked_items: 0, feedback_action_counts: { save: 1, unsave: 0, hide: 1, unhide: 0 }, exposure_rate: 0 },
            headlines: { served_items: 0, viewport_exposures: 0, previewed_items: 0, publisher_clicked_items: 0, feedback_action_counts: { save: 0, unsave: 0, hide: 0, unhide: 0 }, exposure_rate: null },
            search: { served_items: 3, viewport_exposures: 2, previewed_items: 1, publisher_clicked_items: 1, feedback_action_counts: { save: 0, unsave: 0, hide: 1, unhide: 0 }, exposure_rate: 0.67 },
          },
        }
        break
      case '/api/exposures':
        exposureCount += route.request().method() === 'POST' ? 1 : 0
        if (route.request().method() === 'POST') {
          const impressionId = route.request().postDataJSON().impression_id
          exposureImpressions.push(impressionId)
          if (String(impressionId).startsWith('playwright-search-impression')) searchExposureImpressions.push(impressionId)
        }
        body = { ok: true, duplicate: exposureCount > 1 }
        break
      case '/api/events':
        if (route.request().method() === 'POST') {
          const event = route.request().postDataJSON()
          eventImpressions.push(event.impression_id)
          if (!['preview_open', 'publisher_click'].includes(event.event_type)) feedbackEvents.push(event.event_type)
        }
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
  return { exposureCount: () => exposureCount, feedRequests, exposureImpressions, cursorImpressions, eventImpressions, feedbackEvents, searchRequests, searchExposureImpressions }
}

test('loads the Reader, opens Model Studio, and returns to the Reader', async ({ page }) => {
  await stubApi(page)
  await page.goto('/reader')

  await expect(page.getByRole('heading', { name: 'Good reading starts here.' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Playwright smoke test story' })).toBeVisible()

  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await expect(page.getByRole('heading', { name: 'Model overview' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Recommendation save and hide actions' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Search activity' })).toBeVisible()

  await page.getByRole('button', { name: 'Reader', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Good reading starts here.' })).toBeVisible()
})

test('filters to stories without a prior viewport exposure', async ({ page }) => {
  await stubApi(page, false, true)
  await page.goto('/reader')

  await expect(page.getByText('Previously in view', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: /No recorded exposure/ }).click()

  await expect(page.getByRole('heading', { name: 'No prior exposure story' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Playwright smoke test story' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /No recorded exposure/ })).toHaveAttribute('aria-pressed', 'true')
})

test('keeps an empty exposure filter from auto-loading pages', async ({ page }) => {
  const tracking = await stubApi(page, true, true, true)
  await page.goto('/reader')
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
  await page.goto('/reader')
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
  await page.goto('/reader')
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
  await page.goto('/reader')

  await expect(page.getByRole('heading', { name: 'Second paged story' })).toBeVisible()
  expect(tracking.feedRequests.some((url) => url.searchParams.has('cursor'))).toBe(true)
})

test('shows scores from the feed and actual evaluation response fields', async ({ page }) => {
  await stubApi(page)
  await page.goto('/reader')
  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Ranking inspector' }).click()
  await expect(page.getByText('0.735', { exact: true })).toBeVisible()
  await expect(page.getByText('0.310', { exact: true })).toBeVisible()
  await expect(page.getByText('0.300', { exact: true }).first()).toBeVisible()

  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Evaluations' }).click()
  await expect(page.getByText('0.612', { exact: true })).toBeVisible()
  await expect(page.getByText('+0.040', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'AUC' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'nDCG@5' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'Δ vs heuristic' })).toBeVisible()
  await expect(page.getByText('XGBoost LambdaMART')).toBeVisible()
  await expect(page.getByText('0.351', { exact: true })).toBeVisible()
  await expect(page.getByText('+0.011', { exact: true })).toBeVisible()
  await expect(page.getByText(/12 impressions/)).toBeVisible()
})

test('starts without an implicit topic boost and follows topics into For You', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/reader')

  await expect.poll(() => tracking.feedRequests.length).toBeGreaterThan(0)
  expect(tracking.feedRequests[0].searchParams.has('preferred_topics')).toBe(false)

  await page.getByRole('button', { name: 'My library' }).click()
  await page.getByRole('button', { name: /Following/ }).click()
  await page.getByRole('button', { name: 'Follow · Sports' }).click()
  await expect.poll(() => tracking.feedRequests.at(-1)?.searchParams.get('preferred_topics')).toBe('sports')
})

test('sends local topic preferences and hidden stories with feed requests', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/reader')
  await page.getByRole('button', { name: 'Reading preferences' }).click()
  await page.getByRole('button', { name: 'Sports', exact: true }).click()
  await expect.poll(() => tracking.feedRequests.some((url) => url.searchParams.get('preferred_topics')?.includes('sports'))).toBe(true)
  expect(tracking.feedRequests.at(-1)?.searchParams.get('preferred_topics')).toContain('sports')

  await page.getByRole('button', { name: 'Back to my feed' }).click()
  await page.getByRole('button', { name: 'Read preview' }).click()
  await page.locator('dialog').getByRole('button', { name: 'Save story' }).click()
  await expect.poll(() => tracking.feedbackEvents).toContain('save')
  await page.getByRole('button', { name: 'Hide from feed' }).click()
  await expect.poll(() => tracking.feedRequests.at(-1)?.searchParams.get('hidden_ids')).toBe('playwright-story-1')
  await expect.poll(() => tracking.feedbackEvents).toContain('hide')
})

test('country selector requests country-focused headlines and shows the active country', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/reader')

  await page.getByLabel('News country').selectOption('BD')

  await expect.poll(() => tracking.feedRequests.some((url) => url.searchParams.get('country') === 'BD')).toBe(true)
  await expect(page.getByText('Country focus · Bangladesh')).toBeVisible()
})

test('search uses a POST body and saved searches reopen from My library', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/reader')
  await page.getByRole('navigation', { name: 'Reader navigation' }).getByRole('button', { name: 'Search' }).click()
  await page.getByLabel('Search query').fill('climate policy')
  await page.getByLabel('Search time range').selectOption('7d')
  await page.locator('form.news-search').getByRole('button', { name: 'Search' }).click()

  await expect(page.getByRole('button', { name: 'Read preview: Search: climate policy' })).toBeVisible()
  await expect(page.getByText('Potentially related coverage', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Read preview: Search: climate policy' }).click()
  await expect(page.getByRole('region', { name: 'Potentially related coverage timeline' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Potentially related coverage timeline' }).getByText('A related report on the same issue', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Close preview' }).click()
  await page.getByTestId('story-card').first().scrollIntoViewIfNeeded()
  await expect.poll(() => tracking.searchExposureImpressions.length).toBeGreaterThan(0)
  expect(tracking.searchRequests).toHaveLength(1)
  expect(tracking.searchRequests[0].url.search).toBe('')
  expect(tracking.searchRequests[0].body).toMatchObject({ query: 'climate policy', timespan: '7d', profile_id: 'technology', country: '' })
  await page.getByRole('button', { name: 'Refresh results' }).click()
  await expect.poll(() => tracking.searchRequests).toHaveLength(2)
  await expect(page.getByRole('button', { name: 'Read preview: Search: climate policy' })).toBeVisible()
  expect(tracking.searchRequests[1].body.refresh).toBe(true)

  await page.getByRole('button', { name: 'Save search' }).click()
  await page.getByRole('button', { name: 'My library' }).click()
  await page.getByRole('button', { name: /Following/ }).click()
  await expect(page.getByRole('button', { name: /climate policy/ })).toBeVisible()
  await page.getByRole('button', { name: /climate policy/ }).click()
  await expect(page.getByRole('button', { name: 'Read preview: Search: climate policy' })).toBeVisible()
  expect(tracking.searchRequests).toHaveLength(3)

  const eventCountBeforeReview = tracking.eventImpressions.length
  await page.getByRole('button', { name: 'Review results' }).click()
  await expect(page.getByRole('heading', { name: 'Evaluation & review' })).toBeVisible()
  const review = page.getByTestId('manual-review-workspace')
  await expect(review.getByText('climate policy', { exact: true })).toBeVisible()
  await review.getByRole('group', { name: 'Relevance for result 1' }).getByRole('button', { name: '2 · Direct' }).click()
  await review.getByRole('group', { name: 'Relevance for result 2' }).getByRole('button', { name: '1 · Partial' }).click()
  await expect(review.getByText('Complete Search queries')).toBeVisible()
  await expect(review.getByText('20.0%', { exact: true })).toBeVisible()
  await review.getByRole('group', { name: 'Same event judgment' }).getByRole('button', { name: 'Same event' }).click()
  await expect(review.getByText('100.0%', { exact: true })).toBeVisible()
  expect(tracking.eventImpressions).toHaveLength(eventCountBeforeReview)

  const downloadPromise = page.waitForEvent('download')
  await review.getByRole('button', { name: 'Export review data' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('newsrank-manual-review.json')

  await page.reload()
  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Evaluations' }).click()
  await expect(page.getByTestId('manual-review-workspace').getByRole('group', { name: 'Relevance for result 1' }).getByRole('button', { name: '2 · Direct' })).toHaveAttribute('aria-pressed', 'true')
})

test('publisher mutes and topic spread are sent with feed requests', async ({ page }) => {
  const tracking = await stubApi(page)
  await page.goto('/reader')
  await page.getByRole('button', { name: 'Reading preferences' }).click()
  await page.getByLabel('Muted publisher names or domains').fill('example.com')
  await page.getByLabel('Topic spread').selectOption('broad')

  await expect.poll(() => tracking.feedRequests.some((url) => url.searchParams.get('muted_publishers') === 'example.com' && url.searchParams.get('category_spread') === 'broad')).toBe(true)
  expect(tracking.feedRequests.at(-1)?.searchParams.get('muted_publishers')).toBe('example.com')
  expect(tracking.feedRequests.at(-1)?.searchParams.get('category_spread')).toBe('broad')
})

test('Reader backup exports only browser-local profile data', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('newsrank.saved.v1', JSON.stringify({ technology: [{ id: 'saved-1', category: 'world', title: 'Saved locally' }] }))
    localStorage.setItem('newsrank.hidden.v1', JSON.stringify({ technology: ['hidden-1'] }))
  })
  await stubApi(page)
  await page.goto('/reader')
  await page.getByRole('button', { name: 'Reading preferences' }).click()
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export JSON' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('newsrank-reader-technology.json')
  const path = await download.path()
  expect(path).toBeTruthy()
  const exported = JSON.parse(await readFile(path!, 'utf8'))
  expect(exported).toMatchObject({ format: 'newsrank-reader-data', version: 1, data: { saved: [{ id: 'saved-1' }], hidden: ['hidden-1'] } })
  expect(exported.data).not.toHaveProperty('history')
})

// These are synthetic API responses for UI behavior, not measured research results.
const evidenceRun = (models: Record<string, unknown>) => ({
  status: 'ready', run_id: '20200101T000000Z_aaaaaaaa', commit: 'a'.repeat(40),
  working_tree_clean: true, scope: 'Synthetic browser fixture', models,
})

async function openResearchEvidence(page: Page, response: Record<string, unknown>) {
  await stubApi(page)
  await page.route(`${apiBase}/api/research-evidence`, route => route.fulfill({
    status: 200, contentType: 'application/json',
    headers: { 'access-control-allow-origin': '*' }, body: JSON.stringify(response),
  }))
  await page.goto('/reader')
  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Evaluations' }).click()
  await expect(page.getByRole('region', { name: 'Research experiment evidence' })).toBeVisible()
}

test('research tables sort independently and keep missing metrics last', async ({ page }) => {
  const metric = (auc: number | null, ndcg: number | null) => ({ auc, mrr: ndcg, ndcg_at_5: ndcg, ndcg_at_10: ndcg })
  const retrievalMetric = (recall: number) => ({
    micro_recall_at_100_eligible: recall, macro_recall_at_100_eligible: recall,
    recall_at_100_all_clicked: recall, eligible_clicked_items: 10, clicked_items: 10, mean_candidates_returned: 100,
  })
  await openResearchEvidence(page, {
    original: evidenceRun({ low: metric(0.9, 0.2), high: metric(0.4, 0.8), unknown: metric(null, null) }),
    expanded: { status: 'missing' },
    ablation: { status: 'invalid' },
    retrieval: { ...evidenceRun({ alpha: retrievalMetric(0.1), beta: retrievalMetric(0.7) }), candidate_budget: 100 },
  })
  const original = page.getByRole('region', { name: 'Original benchmark · dev holdout' })
  const retrieval = page.getByRole('region', { name: 'Candidate retrieval · development validation' })
  const firstCells = (region: ReturnType<Page['getByRole']>) => region.locator('tbody tr td:first-child')
  await expect(firstCells(original)).toHaveText(['high', 'low', 'unknown'])
  await expect(firstCells(retrieval)).toHaveText(['beta', 'alpha'])
  await original.getByRole('button', { name: 'Sort by auc', exact: true }).click()
  await expect(firstCells(original)).toHaveText(['low', 'high', 'unknown'])
  await expect(firstCells(retrieval)).toHaveText(['beta', 'alpha'])
  await expect(original.locator('th[aria-sort="descending"]')).toContainText('auc')
  await original.getByRole('button', { name: 'Sort by auc', exact: true }).click()
  await expect(firstCells(original)).toHaveText(['high', 'low', 'unknown'])
  await expect(original.locator('th[aria-sort="ascending"]')).toContainText('auc')
  await expect(page.getByText('Selected local report is missing.', { exact: true })).toBeVisible()
  await expect(page.getByText('Report is incomplete or invalid.', { exact: true })).toBeVisible()
})

test('research tables remain inside a horizontal scroll container at mobile width', async ({ page }) => {
  await openResearchEvidence(page, {
    original: { status: 'missing' }, expanded: { status: 'missing' },
    ablation: evidenceRun({ combined: {
      auc: 0.51, mrr: 0.27, ndcg_at_5: 0.3, ndcg_at_10: 0.42,
      cohorts: { none: { scored_impressions: 10, ndcg_at_10: 0.2 } },
      interval: { delta: 0.02, ci95: [0.01, 0.03] },
    } }),
    retrieval: { status: 'missing' },
  })
  await page.setViewportSize({ width: 390, height: 844 })
  const region = page.getByRole('region', { name: 'Feature ablation · development validation' })
  await expect(region).toBeVisible()
  await expect(region.getByText('combined · research champion', { exact: true })).toBeVisible()
  await expect(region.getByText('0.0200 [0.0100, 0.0300]', { exact: true })).toBeAttached()
  const table = region.locator('.data-table-wrap')
  const dimensions = await table.evaluate(element => ({
    width: element.clientWidth, contentWidth: element.scrollWidth,
    documentWidth: document.documentElement.scrollWidth, viewport: window.innerWidth,
  }))
  expect(dimensions.contentWidth).toBeGreaterThan(dimensions.width)
  const overflowing = await page.evaluate(() => Array.from(document.querySelectorAll('body *')).flatMap(element => {
    const bounds = element.getBoundingClientRect()
    return bounds.right > window.innerWidth + 1 || bounds.left < -1
      ? [{ tag: element.tagName, className: typeof element.className === 'string' ? element.className : '', left: Math.round(bounds.left), right: Math.round(bounds.right), width: Math.round(bounds.width) }]
      : []
  }).slice(0, 12))
  expect(dimensions.documentWidth, `Horizontal overflow elements: ${JSON.stringify(overflowing)}`).toBeLessThanOrEqual(dimensions.viewport + 1)
})
