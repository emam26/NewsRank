/** Browser-local Reader backup format. Server history and credentials are excluded. */
export const READER_EXPORT_FORMAT = 'newsrank-reader-data'
export const READER_EXPORT_VERSION = 1
export const READER_EXPORT_MAX_BYTES = 1_048_576

const MAX_SAVED = 5_000
const MAX_HIDDEN = 20_000
const MAX_TOPICS = 200
const MAX_SEARCHES = 500
const MAX_ID = 256
const MAX_TEXT = 10_000

export type PortableStory = {
  id: string
  category: string
  title: string
  subcategory?: string
  source_name?: string
  provider_name?: string
  url?: string
  image_url?: string
  published_at?: string
  tone?: string
  reason?: string
  impression_id?: string
}

export type SavedSearch = {
  id: string
  query: string
  name?: string
  country?: string
  timespan?: '24h' | '7d'
}

export type PortablePreferences = Record<string, JsonValue>
export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue }

export type LocalReaderData = {
  saved: PortableStory[]
  hidden: string[]
  preferences: PortablePreferences
  followedTopics: string[]
  savedSearches: SavedSearch[]
}

export type ReaderDataExport = {
  format: typeof READER_EXPORT_FORMAT
  version: typeof READER_EXPORT_VERSION
  exportedAt: string
  data: LocalReaderData
}

export type ImportResult = { ok: true; value: ReaderDataExport } | { ok: false; error: string }
export type ImportMode = 'merge' | 'replace'

const emptyData = (): LocalReaderData => ({ saved: [], hidden: [], preferences: {}, followedTopics: [], savedSearches: [] })

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function text(value: unknown, label: string, max = MAX_TEXT): string {
  if (typeof value !== 'string' || !value.trim() || value.trim().length > max) throw new Error(`${label} must be a non-empty string up to ${max} characters.`)
  return value.trim()
}

function optionalText(source: Record<string, unknown>, key: string, max = MAX_TEXT): string | undefined {
  return source[key] === undefined || source[key] === null || source[key] === '' ? undefined : text(source[key], key, max)
}

function safeUrl(value: unknown, label: string): string {
  const raw = text(value, label, 4_096)
  let parsed: URL
  try { parsed = new URL(raw) } catch { throw new Error(`${label} must be an http or https URL.`) }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') throw new Error(`${label} must be an http or https URL.`)
  return parsed.toString()
}

function jsonValue(value: unknown, depth = 0): JsonValue {
  if (depth > 8) throw new Error('Preferences are nested too deeply.')
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return value
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (Array.isArray(value)) {
    if (value.length > 1_000) throw new Error('A preference list is too large.')
    return value.map((item) => jsonValue(item, depth + 1))
  }
  if (!isRecord(value)) throw new Error('Preferences must contain JSON values only.')
  const result: Record<string, JsonValue> = {}
  for (const [key, item] of Object.entries(value)) {
    if (key === '__proto__' || key === 'prototype' || key === 'constructor') throw new Error('Preferences contain an unsupported key.')
    if (!key || key.length > 100) throw new Error('Preference keys must be 1–100 characters.')
    result[key] = jsonValue(item, depth + 1)
  }
  return result
}

function normalizeStory(value: unknown): PortableStory {
  if (!isRecord(value)) throw new Error('Each saved story must be an object.')
  const story: PortableStory = {
    id: text(value.id, 'Story id', MAX_ID),
    category: text(value.category, 'Story category', 80),
    title: text(value.title, 'Story title', 2_000),
  }
  for (const key of ['subcategory', 'source_name', 'provider_name', 'published_at', 'tone', 'reason', 'impression_id'] as const) {
    const item = optionalText(value, key, key === 'reason' ? 2_000 : MAX_ID)
    if (item !== undefined) story[key] = item
  }
  if (value.url !== undefined && value.url !== null && value.url !== '') story.url = safeUrl(value.url, 'Story URL')
  if (value.image_url !== undefined && value.image_url !== null && value.image_url !== '') story.image_url = safeUrl(value.image_url, 'Story image URL')
  return story
}

function normalizeSearch(value: unknown): SavedSearch {
  if (!isRecord(value)) throw new Error('Each saved search must be an object.')
  const savedSearch: SavedSearch = {
    id: text(value.id, 'Search id', MAX_ID),
    query: text(value.query, 'Search query', 120),
  }
  const name = optionalText(value, 'name', 100)
  const country = optionalText(value, 'country', 3)
  if (name) savedSearch.name = name
  if (country) savedSearch.country = country.toUpperCase()
  if (value.timespan !== undefined) {
    if (value.timespan !== '24h' && value.timespan !== '7d') throw new Error('Saved search timespan must be 24h or 7d.')
    savedSearch.timespan = value.timespan
  }
  return savedSearch
}

function uniqueStrings(value: unknown, label: string, limit: number): string[] {
  if (value === undefined) return []
  if (!Array.isArray(value) || value.length > limit) throw new Error(`${label} must be a list of at most ${limit} items.`)
  const values = value.map((item) => text(item, label, MAX_ID))
  return [...new Set(values)]
}

function normalizeData(value: unknown): LocalReaderData {
  if (!isRecord(value)) throw new Error('Export data must be an object.')
  const saved = value.saved === undefined ? [] : value.saved
  const savedSearches = value.savedSearches === undefined ? [] : value.savedSearches
  if (!Array.isArray(saved) || saved.length > MAX_SAVED) throw new Error(`Saved stories must be a list of at most ${MAX_SAVED} items.`)
  if (!Array.isArray(savedSearches) || savedSearches.length > MAX_SEARCHES) throw new Error(`Saved searches must be a list of at most ${MAX_SEARCHES} items.`)
  if (!isRecord(value.preferences ?? {})) throw new Error('Preferences must be an object.')
  const preferences = jsonValue(value.preferences ?? {}) as PortablePreferences
  return {
    saved: saved.map(normalizeStory),
    hidden: uniqueStrings(value.hidden, 'Hidden story id', MAX_HIDDEN),
    preferences,
    followedTopics: uniqueStrings(value.followedTopics, 'Followed topic', MAX_TOPICS),
    savedSearches: savedSearches.map(normalizeSearch),
  }
}

/** Serialize selected-profile local data. Pass exportedAt explicitly for reproducible output. */
export function serializeReaderData(data: LocalReaderData, exportedAt = new Date().toISOString()): string {
  const timestamp = text(exportedAt, 'Export timestamp', 64)
  if (!Number.isFinite(Date.parse(timestamp))) throw new Error('Export timestamp must be a valid date.')
  const envelope: ReaderDataExport = {
    format: READER_EXPORT_FORMAT,
    version: READER_EXPORT_VERSION,
    exportedAt: timestamp,
    data: normalizeData(data),
  }
  const serialized = JSON.stringify(envelope, null, 2)
  if (new TextEncoder().encode(serialized).byteLength > READER_EXPORT_MAX_BYTES) throw new Error('Reader export is larger than 1 MiB.')
  return serialized
}

/** Validate a selected-profile export before any localStorage writes occur. */
export function parseReaderDataExport(input: string): ImportResult {
  if (new TextEncoder().encode(input).byteLength > READER_EXPORT_MAX_BYTES) return { ok: false, error: 'Import file is larger than 1 MiB.' }
  let parsed: unknown
  try { parsed = JSON.parse(input) } catch { return { ok: false, error: 'Import file is not valid JSON.' } }
  try {
    if (!isRecord(parsed) || parsed.format !== READER_EXPORT_FORMAT) throw new Error('This is not a NewsRank Reader export.')
    if (parsed.version !== READER_EXPORT_VERSION) throw new Error(`Unsupported Reader export version: ${String(parsed.version)}.`)
    const exportedAt = text(parsed.exportedAt, 'Export timestamp', 64)
    if (!Number.isFinite(Date.parse(exportedAt))) throw new Error('Export timestamp must be a valid date.')
    return { ok: true, value: { format: READER_EXPORT_FORMAT, version: READER_EXPORT_VERSION, exportedAt, data: normalizeData(parsed.data) } }
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : 'Import file is invalid.' }
  }
}

/** Combine state for one explicitly selected profile; search and follow lists stay local. */
export function combineReaderData(current: LocalReaderData, incoming: LocalReaderData, mode: ImportMode): LocalReaderData {
  const imported = normalizeData(incoming)
  if (mode === 'replace') return imported
  const existing = normalizeData(current)
  const saved = new Map(existing.saved.map((story) => [story.id, story]))
  for (const story of imported.saved) saved.set(story.id, story)
  const searches = new Map(existing.savedSearches.map((search) => [search.id, search]))
  for (const search of imported.savedSearches) searches.set(search.id, search)
  return {
    saved: [...saved.values()],
    hidden: [...new Set([...existing.hidden, ...imported.hidden])],
    preferences: { ...existing.preferences, ...imported.preferences },
    followedTopics: [...new Set([...existing.followedTopics, ...imported.followedTopics])],
    savedSearches: [...searches.values()],
  }
}

export function emptyReaderData(): LocalReaderData { return emptyData() }
