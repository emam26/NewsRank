import { expect, test, type Page } from '@playwright/test'

const apiBase = process.env.VITE_API_URL || 'http://127.0.0.1:8001'
const runId = '20261204T120000Z_abcdef12'

// UI-only fixture: these synthetic numbers test rendering and sorting. They are
// never presented as experiment results or used by the research API.
function syntheticEvidence() {
  const ablationNames = ['combined', 'popularity_only', 'reader_history', 'tfidf', 'minilm', 'hybrid', 'logistic', 'lightgbm', 'nrms']
  const ablationModels = Object.fromEntries(ablationNames.map((name, index) => [name, {
    auc: 0.5 + index / 100,
    mrr: 0.1 + index / 100,
    ndcg_at_5: 0.2 + index / 100,
    ndcg_at_10: 0.3 + index / 100,
  }]))
  const retrievalNames = ['popularity', 'tfidf', 'minilm', 'hybrid', 'recent', 'category']
  const retrievalModels = Object.fromEntries(retrievalNames.map((name, index) => [name, {
    sampled_impressions: 20,
    eligible_clicked_items: 10,
    clicked_items: 10,
    eligible_fraction: 1,
    micro_recall_at_100_eligible: 0.1 + index / 10,
    macro_recall_at_100_eligible: 0.1 + index / 10,
    recall_at_100_all_clicked: 0.1 + index / 10,
    mean_candidates_returned: 100,
  }]))
  return {
    original: { status: 'missing' },
    expanded: { status: 'missing' },
    ablation: { status: 'ready', run_id: runId, models: ablationModels },
    retrieval: { status: 'ready', run_id: '20261204T120100Z_abcdef12', candidate_budget: 100, models: retrievalModels },
  }
}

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
  await page.goto('/reader')
  await page.getByRole('banner').locator('button.studio-link').click()
  if (await page.getByRole('button', { name: 'Open Studio navigation' }).isVisible()) {
    await page.getByRole('button', { name: 'Open Studio navigation' }).click()
  }
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Evaluations' }).click()
}

test('renders and sorts research tables from a deterministic UI fixture', async ({ page }) => {
  const evidence = syntheticEvidence()
  await openEvaluations(page, evidence)
  const section = page.getByRole('region', { name: 'Research experiment evidence' })
  await expect(section.getByText(runId)).toBeVisible()
  const ablation = section.locator('section.lower-panels').filter({ has: page.getByRole('heading', { name: 'Feature ablation · development validation' }) })
  const combined = ablation.getByRole('row').filter({ hasText: 'combined · research champion' })
  await expect(combined).toContainText(evidence.ablation.models.combined.ndcg_at_10.toFixed(4))
  await ablation.getByRole('button', { name: 'Sort by auc' }).click()
  const sorted = Object.entries(evidence.ablation.models).sort((a, b) => b[1].auc - a[1].auc)
  await expect(ablation.locator('tbody tr').first()).toContainText(sorted[0][0].replace(/_/g, ' '))
  const retrieval = section.locator('section.lower-panels').filter({ has: page.getByRole('heading', { name: 'Candidate retrieval · development validation' }) })
  await expect(retrieval).toContainText(`Candidate budget ${evidence.retrieval.candidate_budget}`)
  await expect(retrieval.getByRole('row').filter({ has: page.getByRole('cell', { name: 'popularity', exact: true }) }))
    .toContainText(evidence.retrieval.models.popularity.micro_recall_at_100_eligible.toFixed(4))
  await page.getByRole('navigation', { name: 'Model Studio navigation' }).getByRole('button', { name: 'Serving health' }).click()
  await expect(page.getByRole('heading', { name: 'Serving health' })).toBeVisible()
})

test('renders missing and invalid research evidence without mobile overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const evidence = { original: { status: 'invalid' }, expanded: { status: 'missing' }, ablation: { status: 'missing' }, retrieval: { status: 'invalid' } }
  await openEvaluations(page, evidence)
  const section = page.getByRole('region', { name: 'Research experiment evidence' })
  await expect(section.getByText('Report is incomplete or invalid.')).toHaveCount(2)
  await expect(section.getByText('Selected local report is missing.')).toHaveCount(2)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
})

test('renders research tables on a phone from a deterministic UI fixture', async ({ page }) => {
  const evidence = syntheticEvidence()
  await page.setViewportSize({ width: 390, height: 844 })
  await openEvaluations(page, evidence)
  const section = page.getByRole('region', { name: 'Research experiment evidence' })
  await expect(section.getByText(runId)).toBeVisible()
  await expect(section.getByRole('heading', { name: 'Candidate retrieval · development validation' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
})
