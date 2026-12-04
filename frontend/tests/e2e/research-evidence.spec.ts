import { expect, test, type Page } from '@playwright/test'

const apiBase = process.env.VITE_API_URL || 'http://127.0.0.1:8001'

// Only ordinary reader endpoints are stubbed. The research endpoint is served by
// the local backend and reads the selected, completed experiment reports.
async function openEvaluations(page: Page, report: unknown) {
  await page.route(`${apiBase}/api/**`, async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/research-evidence') return route.fulfill({ json: report })
    const bodies: Record<string, unknown> = {
      '/api/profiles': [{ id: 'technology', name: 'Technology reader', description: '', history_count: 0 }],
      '/api/feed': { impression_id: 'synthetic-reader', profile_id: 'technology', tab: 'for-you', category: 'all', history_count: 0, fallback: false, source_mode: 'demo', source_message: 'Synthetic reader fixture', articles: [] },
      '/api/history': { entries: [] }, '/api/results': { available: false },
      '/api/health': { status: 'ok', model_loaded: false, live_ranker_enabled: false },
      '/api/metrics': { requests: 0 }, '/api/load-test': { available: false },
      '/api/source-health': { providers: [], recent_checks: [] }, '/api/engagement': { position_funnel: [] },
    }
    await route.fulfill({ json: bodies[path] ?? {} })
  })
  await page.goto('/')
  await page.getByRole('banner').locator('button.studio-link').click()
  if (await page.getByRole('button', { name: 'Open Studio navigation' }).isVisible()) {
    await page.getByRole('button', { name: 'Open Studio navigation' }).click()
  }
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Evaluations' }).click()
}

test('shows actual reports and sorts their measured metrics', async ({ page, request }) => {
  const response = await request.get(`${apiBase}/api/research-evidence`)
  expect(response.ok()).toBeTruthy()
  const evidence = await response.json()
  expect(evidence.ablation.status).toBe('ready')
  expect(evidence.retrieval.status).toBe('ready')
  await openEvaluations(page, evidence)
  const section = page.getByRole('region', { name: 'Research experiment evidence' })
  await expect(section.getByText(evidence.ablation.run_id)).toBeVisible()
  const ablation = section.locator('section.lower-panels').filter({ has: page.getByRole('heading', { name: 'Feature ablation · development validation' }) })
  const combined = ablation.getByRole('row').filter({ hasText: 'combined · research champion' })
  await expect(combined).toContainText(evidence.ablation.models.combined.ndcg_at_10.toFixed(4))
  await ablation.getByRole('button', { name: 'Sort by auc' }).click()
  const sorted = Object.entries(evidence.ablation.models).sort((a, b) => (b[1] as { auc: number }).auc - (a[1] as { auc: number }).auc)
  await expect(ablation.locator('tbody tr').first()).toContainText(sorted[0][0].replace(/_/g, ' '))
  const retrieval = section.locator('section.lower-panels').filter({ has: page.getByRole('heading', { name: 'Candidate retrieval · development validation' }) })
  await expect(retrieval).toContainText(`Candidate budget ${evidence.retrieval.candidate_budget}`)
  await expect(retrieval.getByRole('row').filter({ has: page.getByRole('cell', { name: 'popularity', exact: true }) })).toContainText(evidence.retrieval.models.popularity.micro_recall_at_100_eligible.toFixed(4))
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Serving health' }).click()
  await expect(page.getByRole('heading', { name: 'Serving health' })).toBeVisible()
})

test('shows invalid and missing reports on a mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const evidence = { original: { status: 'invalid' }, expanded: { status: 'missing' }, ablation: { status: 'missing' }, retrieval: { status: 'invalid' } }
  await openEvaluations(page, evidence)
  const section = page.getByRole('region', { name: 'Research experiment evidence' })
  await expect(section.getByText('Report is incomplete or invalid.')).toHaveCount(2)
  await expect(section.getByText('Selected local report is missing.')).toHaveCount(2)
  await expect(section).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
})

test('displays actual report tables on a phone', async ({ page, request }) => {
  const evidence = await (await request.get(`${apiBase}/api/research-evidence`)).json()
  expect(evidence.ablation.status).toBe('ready')
  await page.setViewportSize({ width: 390, height: 844 })
  await openEvaluations(page, evidence)
  const section = page.getByRole('region', { name: 'Research experiment evidence' })
  await expect(section.getByText(evidence.ablation.run_id)).toBeVisible()
  await expect(section.getByRole('heading', { name: 'Candidate retrieval · development validation' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
})
