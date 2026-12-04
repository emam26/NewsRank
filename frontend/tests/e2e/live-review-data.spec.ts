import { expect, test } from '@playwright/test'
import { clearLiveReviews, createLiveReview, labelLiveCandidate, LIVE_REVIEW_KEY, loadLiveReviews,
  MAX_LIVE_REVIEWS, parseLiveReviewExport, saveLiveReviews, serializeLiveReviews } from '../../src/liveRecommendationReview'

const feed = { source_mode: 'live', articles: Array.from({ length: 25 }, (_, i) => ({ id: `id-${i}`, title: `Headline ${i}`, source_name: 'Publisher', url: 'https://example.com' })) }

test('captures a bounded shuffled review with blank judgments and a separate rank mapping', () => {
  const review = createLiveReview(feed, 'science', () => 0, 'review-1')
  expect(review.candidates).toHaveLength(20)
  expect(review.candidates[0].title).not.toBe('Headline 0')
  expect(review.candidates.every(item => item.relevance === null)).toBeTruthy()
  expect(JSON.stringify(review.candidates)).not.toContain('original_rank')
  expect(review.mapping).toHaveLength(20)
  const labeled = labelLiveCandidate(review, review.candidates[0].token, 2)
  expect(labeled.candidates[0].relevance).toBe(2)
  expect(review.candidates[0].relevance).toBeNull()
  expect(parseLiveReviewExport(serializeLiveReviews([labeled]))).toEqual([labeled])
})

test('rejects malformed imports, unsafe URLs, duplicate mappings and demo feeds', () => {
  expect(() => createLiveReview({ ...feed, source_mode: 'demo' }, 'science', () => 0, 'id')).toThrow()
  expect(() => parseLiveReviewExport('{')).toThrow()
  expect(() => parseLiveReviewExport(' '.repeat(1_048_577))).toThrow()
  const review = createLiveReview(feed, 'world', () => 0, 'id')
  review.candidates[0].url = 'javascript:alert(1)'
  expect(() => serializeLiveReviews([review])).toThrow()
  review.candidates[0].url = ''
  review.mapping[1].token = review.mapping[0].token
  expect(() => serializeLiveReviews([review])).toThrow()
})

test('storage is capped and can be cleared independently', () => {
  const values = new Map<string, string>()
  const storage = { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => values.set(key, value), removeItem: (key: string) => values.delete(key) } as Storage
  const reviews = Array.from({ length: 25 }, (_, i) => createLiveReview(feed, 'health', () => 0, `review-${i}`))
  saveLiveReviews(reviews, storage)
  expect(loadLiveReviews(storage)).toHaveLength(MAX_LIVE_REVIEWS)
  expect(loadLiveReviews(storage)[0].id).toBe('review-5')
  expect(values.has(LIVE_REVIEW_KEY)).toBeTruthy()
  clearLiveReviews(storage)
  expect(loadLiveReviews(storage)).toEqual([])
})
