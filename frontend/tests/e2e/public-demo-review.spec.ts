import { expect, test } from '@playwright/test'

const apiBase = process.env.VITE_API_URL || 'http://127.0.0.1:8001'
const profile = { id: 'guest-test-session', name: 'Private demo reader', description: 'Isolated reader', history_count: 0 }
const articles = Array.from({ length: 25 }, (_, index) => ({
  id: `live-${index}`, title: `Live headline ${index + 1}`, category: 'World', source_name: `Publisher ${index + 1}`,
  provider_name: 'GDELT', url: `https://publisher.example/story-${index + 1}`,
}))

test.skip(process.env.VITE_PUBLIC_DEMO_MODE !== 'true', 'Run with VITE_PUBLIC_DEMO_MODE=true to exercise public session bootstrap.')

test('public demo boots an isolated profile and saves blinded human labels locally', async ({ page }) => {
  let eventPosts = 0
  let sessionPosts = 0
  await page.route(`${apiBase}/api/**`, async (route) => {
    const url = new URL(route.request().url())
    let body: unknown = {}
    switch (url.pathname) {
      case '/api/session': sessionPosts += 1; body = { mode: 'public_demo', profile }; break
      case '/api/feed': body = { impression_id: 'live-impression', profile_id: profile.id, tab: 'for-you', category: 'all',
        history_count: 0, fallback: false, source_mode: 'live', source_message: 'Synthetic Playwright feed',
        ranking_mode: 'content_heuristic', articles, has_more: false, next_cursor: null }; break
      case '/api/history': body = { entries: [] }; break
      case '/api/health': body = { status: 'ok', model_loaded: false, live_ranker_enabled: false }; break
      case '/api/ready': body = { status: 'ready', database: 'postgresql', schema_version: 5, expected_schema_version: 5, public_demo: true }; break
      case '/api/results': body = { available: false, status: 'not_run' }; break
      case '/api/metrics': body = { requests: 0, p50_ms: null, p95_ms: null }; break
      case '/api/load-test': body = { available: false, status: 'not_run' }; break
      case '/api/source-health': body = { providers: [], recent_checks: [], history_scope: 'Synthetic Playwright fixture.' }; break
      case '/api/engagement': body = { served_items: 0, viewport_exposures: 0, previewed_items: 0, publisher_clicked_items: 0, feedback_action_counts: { save: 0, unsave: 0, hide: 0, unhide: 0 }, exposure_rate: null, surfaces: {}, position_funnel: [], note: 'Synthetic Playwright fixture.' }; break
      case '/api/collection-status': body = { categories: [], retention_days: 7, fresh_for_hours: 24 }; break
      case '/api/events': eventPosts += route.request().method() === 'POST' ? 1 : 0; body = { ok: true }; break
      case '/api/exposures': body = { ok: true }; break
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  })

  await page.goto('/reader')
  await expect(page.getByRole('heading', { name: 'Live headline 1' })).toBeVisible()
  expect(sessionPosts).toBe(1)
  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await page.getByRole('button', { name: 'Evaluations', exact: true }).click()
  await expect(page.getByTestId('live-recommendation-review')).toBeVisible()
  await expect(page.getByText('This reviews the active feed only; it does not compare two ranking models.')).toBeVisible()
  await page.getByRole('button', { name: 'Create shuffled review' }).click()
  await expect(page.getByTestId('live-review-candidate')).toHaveCount(20)
  await expect(page.getByTestId('live-review-candidate').first().getByText('Publisher 1')).toHaveCount(0)
  await page.getByRole('group', { name: 'Interest relevance for candidate 1', exact: true }).getByRole('button', { name: '2 · Direct' }).click()
  await expect(page.getByRole('group', { name: 'Interest relevance for candidate 1', exact: true }).getByRole('button', { name: '2 · Direct' })).toHaveAttribute('aria-pressed', 'true')
  expect(eventPosts).toBe(0)

  await page.reload()
  await expect(page.getByRole('heading', { name: 'Live headline 1' })).toBeVisible()
  expect(sessionPosts).toBe(2)
  await page.getByRole('banner').getByRole('button', { name: 'Model Studio' }).click()
  await page.getByRole('button', { name: 'Evaluations', exact: true }).click()
  await expect(page.getByTestId('live-review-candidate')).toHaveCount(20)
  await expect(page.getByRole('group', { name: 'Interest relevance for candidate 1', exact: true }).getByRole('button', { name: '2 · Direct' })).toHaveAttribute('aria-pressed', 'true')
  expect(eventPosts).toBe(0)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Reader', exact: true }).click()
  await expect(page.getByRole('navigation', { name: 'Reader navigation' })).toBeVisible()
})
