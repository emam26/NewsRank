export type RelevanceLabel = 0 | 1 | 2
export type EventLabel = 'same_event' | 'different_event' | 'unclear'

export type ReviewStory = {
  id: string
  rank: number
  title: string
  source_name: string
  provider_name: string
  url: string
  published_at: string
  related_ids: string[]
  relevance: RelevanceLabel | null
}

export type ReviewPair = {
  id: string
  left_id: string
  right_id: string
  suggested: boolean
  judgment: EventLabel | null
}

export type SearchReview = {
  id: string
  captured_at: string
  query: string
  profile_id: string
  impression_id: string
  country: string
  timespan: '24h' | '7d'
  provider: string
  source_mode: string
  stories: ReviewStory[]
  pairs: ReviewPair[]
}

export type SearchReviewSource = {
  impression_id: string
  profile_id: string
  country?: string
  timespan?: string
  source_provider?: string | null
  source_mode: string
  articles: {
    id: string
    title: string
    source_name?: string
    provider_name?: string
    url?: string
    published_at?: string
    related_ids?: string[]
  }[]
}

export const MANUAL_REVIEW_STORAGE_KEY = 'newsrank.manual-reviews.v1'
export const MAX_MANUAL_REVIEWS = 40
const TOP_K = 10
const MAX_PAIR_SAMPLE = 5

export function createSearchReview(query: string, result: SearchReviewSource, id = crypto.randomUUID()): SearchReview {
  const stories = result.articles.slice(0, 20).map((story, index) => ({
    id: story.id,
    rank: index + 1,
    title: story.title,
    source_name: story.source_name || 'Publisher not reported',
    provider_name: story.provider_name || result.source_provider || 'Unknown provider',
    url: story.url || '',
    published_at: story.published_at || '',
    related_ids: Array.isArray(story.related_ids) ? story.related_ids : [],
    relevance: null,
  }))
  const ids = new Set(stories.map((story) => story.id))
  const suggested = new Map<string, ReviewPair>()
  for (const story of stories) {
    for (const relatedId of story.related_ids) {
      if (!ids.has(relatedId) || relatedId === story.id) continue
      const [leftId, rightId] = [story.id, relatedId].sort()
      const pairId = `${leftId}::${rightId}`
      suggested.set(pairId, { id: pairId, left_id: leftId, right_id: rightId, suggested: true, judgment: null })
    }
  }

  const candidates: ReviewPair[] = []
  const existing = new Set(suggested.keys())
  for (let left = 0; left < stories.length; left += 1) {
    for (let right = left + 1; right < stories.length; right += 1) {
      const [leftId, rightId] = [stories[left].id, stories[right].id].sort()
      const pairId = `${leftId}::${rightId}`
      if (existing.has(pairId)) continue
      candidates.push({ id: pairId, left_id: leftId, right_id: rightId, suggested: false, judgment: null })
    }
  }
  for (let index = candidates.length - 1; index > 0; index -= 1) {
    const other = Math.floor(Math.random() * (index + 1))
    ;[candidates[index], candidates[other]] = [candidates[other], candidates[index]]
  }

  return {
    id,
    captured_at: new Date().toISOString(),
    query: query.trim(),
    profile_id: result.profile_id,
    impression_id: result.impression_id,
    country: result.country || '',
    timespan: result.timespan === '7d' ? '7d' : '24h',
    provider: result.source_provider || 'Unknown provider',
    source_mode: result.source_mode,
    stories,
    pairs: [...suggested.values(), ...candidates.slice(0, MAX_PAIR_SAMPLE)],
  }
}

function isRelevance(value: unknown): value is RelevanceLabel {
  return value === 0 || value === 1 || value === 2
}

function isEventLabel(value: unknown): value is EventLabel {
  return value === 'same_event' || value === 'different_event' || value === 'unclear'
}

function isSearchReview(value: unknown): value is SearchReview {
  if (!value || typeof value !== 'object') return false
  const run = value as Partial<SearchReview>
  return typeof run.id === 'string' && typeof run.query === 'string' &&
    typeof run.captured_at === 'string' && Array.isArray(run.stories) && Array.isArray(run.pairs) &&
    run.stories.every((story) => story && typeof story.id === 'string' && typeof story.title === 'string' &&
      (story.relevance === null || isRelevance(story.relevance))) &&
    run.pairs.every((pair) => pair && typeof pair.id === 'string' && typeof pair.left_id === 'string' &&
      typeof pair.right_id === 'string' && typeof pair.suggested === 'boolean' &&
      (pair.judgment === null || isEventLabel(pair.judgment)))
}

export function loadSearchReviews(): SearchReview[] {
  try {
    const value = localStorage.getItem(MANUAL_REVIEW_STORAGE_KEY)
    if (!value) return []
    const parsed: unknown = JSON.parse(value)
    return Array.isArray(parsed) ? parsed.filter(isSearchReview).slice(0, MAX_MANUAL_REVIEWS) : []
  } catch {
    return []
  }
}

export function reviewRunMetrics(run: SearchReview) {
  const top = run.stories.slice(0, TOP_K)
  const complete = top.length > 0 && top.every((story) => story.relevance !== null)
  if (!complete) return { complete: false, precisionAt10: null as number | null, ndcgAt10: null as number | null }
  const labels = top.map((story) => story.relevance as RelevanceLabel)
  const precisionAt10 = labels.filter((label) => label > 0).length / TOP_K
  const gain = (label: number) => (2 ** label) - 1
  const dcg = labels.reduce<number>((sum, label, index) => sum + gain(label) / Math.log2(index + 2), 0)
  const ideal = [...labels].sort((left, right) => right - left)
    .reduce<number>((sum, label, index) => sum + gain(label) / Math.log2(index + 2), 0)
  return { complete: true, precisionAt10, ndcgAt10: ideal > 0 ? dcg / ideal : null }
}

export function searchReviewSummary(reviews: SearchReview[]) {
  const runs = reviews.map((run) => reviewRunMetrics(run)).filter((metric) => metric.complete)
  const ndcg = runs.map((metric) => metric.ndcgAt10).filter((value): value is number => value !== null)
  const suggestedPairs = reviews.flatMap((run) => run.pairs.filter((pair) => pair.suggested && pair.judgment !== null))
  const classifiable = suggestedPairs.filter((pair) => pair.judgment !== 'unclear')
  const missedSample = reviews.flatMap((run) => run.pairs.filter((pair) => !pair.suggested && pair.judgment === 'same_event'))
  return {
    completeSearches: runs.length,
    precisionAt10: runs.length ? runs.reduce((sum, metric) => sum + (metric.precisionAt10 || 0), 0) / runs.length : null,
    ndcgAt10: ndcg.length ? ndcg.reduce((sum, value) => sum + value, 0) / ndcg.length : null,
    ndcgSearches: ndcg.length,
    suggestedPairs: suggestedPairs.length,
    suggestionPrecision: classifiable.length ? classifiable.filter((pair) => pair.judgment === 'same_event').length / classifiable.length : null,
    unclearSuggestions: suggestedPairs.filter((pair) => pair.judgment === 'unclear').length,
    sampledMisses: missedSample.length,
    sampledUnmatchedPairs: reviews.flatMap((run) => run.pairs.filter((pair) => !pair.suggested && pair.judgment !== null)).length,
  }
}

export function updateSearchReviewStory(reviews: SearchReview[], runId: string, storyId: string, relevance: RelevanceLabel): SearchReview[] {
  return reviews.map((run) => run.id !== runId ? run : {
    ...run,
    stories: run.stories.map((story) => story.id === storyId ? { ...story, relevance } : story),
  })
}

export function updateSearchReviewPair(reviews: SearchReview[], runId: string, pairId: string, judgment: EventLabel): SearchReview[] {
  return reviews.map((run) => run.id !== runId ? run : {
    ...run,
    pairs: run.pairs.map((pair) => pair.id === pairId ? { ...pair, judgment } : pair),
  })
}

export function exportSearchReviews(reviews: SearchReview[]): string {
  return JSON.stringify({
    format: 'newsrank-manual-review', version: 1, exported_at: new Date().toISOString(),
    summary: searchReviewSummary(reviews), reviews,
  }, null, 2)
}
