import { expect, test } from '@playwright/test'
import {
  combineReaderData,
  emptyReaderData,
  parseReaderDataExport,
  serializeReaderData,
  type LocalReaderData,
} from '../../src/localReaderData'

const sample: LocalReaderData = {
  saved: [{ id: 'story-1', category: 'world', title: 'A saved headline', url: 'https://example.com/story' }],
  hidden: ['story-2'],
  preferences: { personalized: true, topics: ['science'], country: 'BD' },
  followedTopics: ['Science'],
  savedSearches: [{ id: 'search-1', query: 'climate', country: 'BD', timespan: '7d' }],
}

test('local Reader data exports round-trip with stable, readable JSON', () => {
  const first = serializeReaderData(sample, '2026-12-02T12:00:00.000Z')
  const second = serializeReaderData(sample, '2026-12-02T12:00:00.000Z')
  expect(first).toBe(second)
  const parsed = parseReaderDataExport(first)
  expect(parsed.ok).toBe(true)
  if (parsed.ok) expect(parsed.value.data).toEqual(sample)
})

test('imports reject unsupported versions, malformed JSON, and unsafe URLs', () => {
  expect(parseReaderDataExport('{')).toMatchObject({ ok: false })
  const wrongVersion = serializeReaderData(sample, '2026-12-02T12:00:00.000Z').replace('"version": 1', '"version": 2')
  expect(parseReaderDataExport(wrongVersion)).toMatchObject({ ok: false, error: expect.stringContaining('Unsupported') })

  const unsafe = JSON.parse(serializeReaderData(sample, '2026-12-02T12:00:00.000Z')) as { data: LocalReaderData }
  unsafe.data.saved[0].url = 'javascript:alert(1)'
  expect(parseReaderDataExport(JSON.stringify(unsafe))).toMatchObject({ ok: false, error: expect.stringContaining('http or https') })
})

test('imports over the size cap fail before parsing', () => {
  expect(parseReaderDataExport(' '.repeat(1_048_577))).toMatchObject({ ok: false, error: expect.stringContaining('1 MiB') })
})

test('merge preserves current entries and adds imported data; replace uses only the import', () => {
  const current = emptyReaderData()
  current.saved = [{ id: 'existing', category: 'world', title: 'Existing story' }]
  current.hidden = ['hidden-a']
  current.preferences = { country: 'US', personalized: false }
  current.followedTopics = ['World']

  const incoming: LocalReaderData = {
    ...sample,
    saved: [{ id: 'story-1', category: 'world', title: 'Updated headline', url: 'https://example.com/story' }],
    hidden: ['hidden-b'],
    preferences: { country: 'BD' },
    followedTopics: ['Science'],
  }
  const merged = combineReaderData(current, incoming, 'merge')
  expect(merged.saved.map((story) => story.id)).toEqual(['existing', 'story-1'])
  expect(merged.saved[1].title).toBe('Updated headline')
  expect(merged.hidden).toEqual(['hidden-a', 'hidden-b'])
  expect(merged.preferences).toEqual({ country: 'BD', personalized: false })
  expect(merged.followedTopics).toEqual(['World', 'Science'])
  expect(combineReaderData(current, incoming, 'replace')).toEqual(incoming)
})
