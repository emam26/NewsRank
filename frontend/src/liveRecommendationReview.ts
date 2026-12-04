/** Browser-local, explicitly captured relevance judgments; never sends engagement events. */
export const LIVE_REVIEW_KEY = 'newsrank.live-relevance-reviews.v1'
export const MAX_LIVE_REVIEWS = 20
export const LIVE_INTERESTS = {
  world: 'Important international developments and their impact on people.',
  science: 'New scientific discoveries and their practical implications.',
  technology: 'Technology developments, digital tools and their effects on society.',
  health: 'Public health, medicine and evidence about wellbeing.',
} as const
export type LiveInterest = keyof typeof LIVE_INTERESTS
export type LiveLabel = 0 | 1 | 2
export type LiveCandidate = { id: string; title: string; source_name?: string; url?: string }
export type LiveReview = {
  id: string; captured_at: string; interest: LiveInterest
  // Only `candidates` belongs in the blinded labeling UI; mapping is for later analysis.
  candidates: { token: string; title: string; source: string; url: string; relevance: LiveLabel | null }[]
  mapping: { token: string; article_id: string; original_rank: number }[]
}

function safeUrl(value: string): boolean {
  if (!value) return true
  try { return ['http:', 'https:'].includes(new URL(value).protocol) } catch { return false }
}

function shuffle<T>(items: T[], random: () => number): T[] {
  const copy = [...items]
  for (let i = copy.length - 1; i > 0; i--) {
    const value = random()
    if (!Number.isFinite(value) || value < 0 || value >= 1) throw new Error('Invalid random value')
    const j = Math.floor(value * (i + 1)); [copy[i], copy[j]] = [copy[j], copy[i]]
  }
  return copy
}

export function createLiveReview(feed: { source_mode: string; articles: LiveCandidate[] }, interest: LiveInterest,
  random: () => number = Math.random, id: string = crypto.randomUUID()): LiveReview {
  if (!['live', 'live_cached'].includes(feed.source_mode)) throw new Error('A live feed is required')
  if (!Object.prototype.hasOwnProperty.call(LIVE_INTERESTS, interest)) throw new Error('Unknown reader interest')
  const seen = new Set<string>()
  const articles = feed.articles.slice(0, 20).map((article, index) => ({ ...article, rank: index + 1 }))
  for (const article of articles) {
    if (!article.id || article.id.length > 200 || !article.title || article.title.length > 500 || seen.has(article.id)
        || (article.source_name?.length || 0) > 200 || !safeUrl(article.url || '')) throw new Error('Invalid candidate')
    seen.add(article.id)
  }
  if (!articles.length) throw new Error('No candidates to review')
  const ordered = shuffle(articles, random)
  const review: LiveReview = {
    id, captured_at: new Date().toISOString(), interest,
    candidates: ordered.map((article, index) => ({ token: `item-${index + 1}`, title: article.title,
      source: article.source_name || '', url: article.url || '', relevance: null })),
    mapping: ordered.map((article, index) => ({ token: `item-${index + 1}`, article_id: article.id, original_rank: article.rank })),
  }
  return validateReview(review)
}

function validateReview(value: unknown): LiveReview {
  if (!value || typeof value !== 'object') throw new Error('Invalid review')
  const review = value as LiveReview
  if (typeof review.id !== 'string' || !review.id || review.id.length > 100 || typeof review.captured_at !== 'string'
      || !Number.isFinite(Date.parse(review.captured_at)) || !Object.prototype.hasOwnProperty.call(LIVE_INTERESTS, review.interest)
      || !Array.isArray(review.candidates) || !Array.isArray(review.mapping)
      || review.candidates.length < 1 || review.candidates.length > 20 || review.mapping.length !== review.candidates.length) throw new Error('Invalid review')
  const tokens = new Set<string>(); const ids = new Set<string>(); const ranks = new Set<number>()
  const candidates = review.candidates.map(item => {
    if (!item || typeof item.token !== 'string' || !/^item-(?:[1-9]|1\d|20)$/.test(item.token) || tokens.has(item.token)
        || typeof item.title !== 'string' || !item.title || item.title.length > 500 || typeof item.source !== 'string' || item.source.length > 200
        || typeof item.url !== 'string' || item.url.length > 2048 || !safeUrl(item.url)
        || ![null, 0, 1, 2].includes(item.relevance)) throw new Error('Invalid candidate')
    tokens.add(item.token)
    return { token: item.token, title: item.title, source: item.source, url: item.url, relevance: item.relevance }
  })
  const mapping = review.mapping.map(item => {
    if (!item || !tokens.has(item.token) || typeof item.article_id !== 'string' || !item.article_id || item.article_id.length > 200
        || ids.has(item.article_id) || !Number.isInteger(item.original_rank) || item.original_rank < 1
        || item.original_rank > review.candidates.length || ranks.has(item.original_rank)) throw new Error('Invalid mapping')
    ids.add(item.article_id); ranks.add(item.original_rank)
    return { token: item.token, article_id: item.article_id, original_rank: item.original_rank }
  })
  if (new Set(mapping.map(item => item.token)).size !== tokens.size) throw new Error('Invalid mapping')
  return { id: review.id, captured_at: review.captured_at, interest: review.interest, candidates, mapping }
}

export function parseLiveReviewExport(text: string): LiveReview[] {
  if (text.length > 1_048_576) throw new Error('Review export exceeds 1 MiB')
  const value = JSON.parse(text) as { version: number; reviews: unknown[] }
  if (!value || value.version !== 1 || !Array.isArray(value.reviews) || value.reviews.length > MAX_LIVE_REVIEWS) throw new Error('Invalid review export')
  const reviews = value.reviews.map(validateReview)
  if (new Set(reviews.map(review => review.id)).size !== reviews.length) throw new Error('Duplicate review')
  return reviews
}

export function serializeLiveReviews(reviews: LiveReview[]): string {
  const output = JSON.stringify({ version: 1, reviews })
  parseLiveReviewExport(output)
  return output
}

export function loadLiveReviews(storage: Storage = localStorage): LiveReview[] {
  try { return parseLiveReviewExport(storage.getItem(LIVE_REVIEW_KEY) || '{"version":1,"reviews":[]}') } catch { return [] }
}
export function saveLiveReviews(reviews: LiveReview[], storage: Storage = localStorage): void {
  storage.setItem(LIVE_REVIEW_KEY, serializeLiveReviews(reviews.slice(-MAX_LIVE_REVIEWS)))
}
export function clearLiveReviews(storage: Storage = localStorage): void { storage.removeItem(LIVE_REVIEW_KEY) }

export function labelLiveCandidate(review: LiveReview, token: string, relevance: LiveLabel | null): LiveReview {
  if (![null, 0, 1, 2].includes(relevance) || !review.candidates.some(item => item.token === token)) throw new Error('Invalid judgment')
  return validateReview({ ...review, candidates: review.candidates.map(item => item.token === token ? { ...item, relevance } : item) })
}
