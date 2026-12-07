import { useCallback, useEffect, useRef, useState, type Dispatch, type ReactNode, type RefObject, type SetStateAction } from 'react'
import {
  Activity, ArrowDownRight, ArrowRight, BarChart3, BookOpen,
  Bookmark, ChevronRight, Clock3, Cpu, Database,
  ExternalLink, Eye, FlaskConical, Home, Info, Layers, LoaderCircle, Menu,
  RefreshCw, Search, ShieldCheck, SlidersHorizontal, Sparkles, X,
} from 'lucide-react'
import { combineReaderData, parseReaderDataExport, serializeReaderData, type LocalReaderData } from './localReaderData'
import ResearchEvidence from './ResearchEvidence'
import {
  createSearchReview, exportSearchReviews, loadSearchReviews, MAX_MANUAL_REVIEWS,
  searchReviewSummary, updateSearchReviewPair, updateSearchReviewStory,
  type EventLabel, type RelevanceLabel, type SearchReview,
} from './manualEvaluation'
import {
  clearLiveReviews, createLiveReview, labelLiveCandidate, loadLiveReviews, LIVE_INTERESTS,
  MAX_LIVE_REVIEWS, saveLiveReviews, serializeLiveReviews,
  type LiveInterest, type LiveLabel, type LiveReview,
} from './liveRecommendationReview'

const API = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8001'
const PUBLIC_DEMO = import.meta.env.VITE_PUBLIC_DEMO_MODE === 'true'
const API_CREDENTIALS: RequestCredentials = PUBLIC_DEMO ? 'include' : 'same-origin'
const categories = ['all', 'world', 'business', 'technology', 'science', 'health', 'sports', 'entertainment'] as const
type Category = (typeof categories)[number]
type ReaderTab = 'for-you' | 'headlines'
type ReaderPage = 'feed' | 'search' | 'library' | 'preferences'
type StudioPage = 'overview' | 'ranking' | 'evaluations' | 'sources' | 'serving'
type Workspace = 'reader' | 'studio'
type LoadStatus = 'loading' | 'ready' | 'error'
const countryOptions = [
  ['BD', 'Bangladesh'], ['US', 'United States'], ['GB', 'United Kingdom'], ['IN', 'India'], ['PK', 'Pakistan'],
  ['CA', 'Canada'], ['AU', 'Australia'], ['NZ', 'New Zealand'], ['SG', 'Singapore'], ['ZA', 'South Africa'],
  ['NG', 'Nigeria'], ['KE', 'Kenya'], ['IE', 'Ireland'], ['AE', 'United Arab Emirates'], ['FR', 'France'],
  ['DE', 'Germany'], ['IT', 'Italy'], ['ES', 'Spain'], ['JP', 'Japan'], ['BR', 'Brazil'], ['MY', 'Malaysia'],
  ['PH', 'Philippines'], ['ID', 'Indonesia'], ['TH', 'Thailand'], ['EG', 'Egypt'], ['SA', 'Saudi Arabia'],
  ['UA', 'Ukraine'], ['IL', 'Israel'], ['KR', 'South Korea'], ['MX', 'Mexico'],
] as const
type Story = {
  id: string; category: string; subcategory?: string; title: string; summary?: string
  impression_id?: string
  byline?: string; minutes?: number; tone?: string; reason?: string
  source_name?: string; provider_name?: string; url?: string; image_url?: string; published_at?: string
  related_ids?: string[]
  previously_exposed?: boolean
  ranking_score?: number | null; ranking_features?: Record<string, number> | null; ranking_preference_boost?: number
}
type Profile = { id: string; name: string; description: string; history_count: number }
type Feed = {
  impression_id: string; served_at?: string; profile_id: string; tab: string; category: string; country?: string
  history_count: number; fallback: boolean; source_mode: 'live' | 'live_cached' | 'demo' | 'unavailable'
  source_message: string; ranking_mode?: string; ranker_fallback?: boolean
  ranking_fallback_reason?: string | null; feature_contract_version?: string; preferred_topics?: string[]; topic_preference_boost?: number; articles: Story[]
  has_more?: boolean; next_cursor?: string | null
}
type HistoryEntry = { article: Story; event_type: string; happened_at: string; impression_id?: string | null }
type RankingMetrics = {
  impressions?: number; positive_impressions?: number; no_click_impressions?: number; auc_impressions?: number
  auc?: number | null; ndcg_at_5?: number | null; ndcg_at_10: number | null; mrr: number | null
}
type Results = {
  available: boolean; status?: 'not_run' | 'error' | 'ready'; dataset?: string
  holdout_impressions?: number; test_source?: string; model_labels?: Record<string, string>
  models?: Record<string, RankingMetrics>
  delta_vs_recent_popularity?: Record<string, Partial<RankingMetrics>>
  delta_vs_hybrid_heuristic?: Record<string, Partial<RankingMetrics>>
  simulations?: Record<string, { impressions?: number; label?: string; lightgbm_lambdarank?: { ndcg_at_10: number | null; mrr: number | null } }>
  retrieval?: { sampled_impressions?: number; clicked_item_recall_at_100?: number | null; eligible_clicked_items?: number; clicked_items?: number; eligible_fraction?: number | null }
  message?: string
}
type Health = {
  status?: string; model_loaded?: boolean; live_ranker_enabled?: boolean
  feature_contract_version?: string; model?: { status?: string; reason?: string | null; artifact_id?: string | null; live_ranker_enabled?: boolean; live_ranker_reason?: string }
}
type Readiness = { status?: string; database?: string; schema_version?: number; public_demo?: boolean }
type Metrics = { requests?: number; p50_ms?: number | null; p95_ms?: number | null }
type LoadTest = {
  available: boolean; status?: string; requests?: number; concurrency?: number; duration_seconds?: number
  request_rate_per_second?: number | null; p50_latency_ms?: number | null; p95_latency_ms?: number | null
  error_rate?: number | null; measurement?: string; message?: string
}
type ProviderCheck = {
  provider: string; configured: boolean; feed_count?: number | null; checks: number; success_rate: number | null
  p50_latency_ms: number | null; category?: string; checked_at?: string; latency_ms?: number
  status?: 'ok' | 'empty' | 'error'; error_type?: string | null; article_count?: number; newest_story_at?: string | null
}
type SourceHealth = { providers: ProviderCheck[]; recent_checks: ProviderCheck[]; history_scope: string }
type CollectionStatus = { categories: { category: string; status: string; article_count: number; cached_at?: string | null; last_success?: string | null }[]; retention_days: number; fresh_for_hours: number; schedule?: { enabled: boolean; interval_seconds: number | null } }
type SurfaceEngagement = {
  served_items: number; viewport_exposures: number; previewed_items: number; publisher_clicked_items: number
  feedback_action_counts: { save: number; unsave: number; hide: number; unhide: number }
  exposure_rate: number | null
}
type Engagement = {
  served_items: number; viewport_exposures: number; previewed_items: number; publisher_clicked_items: number
  feedback_action_counts?: { save: number; unsave: number; hide: number; unhide: number }
  surfaces?: Record<string, SurfaceEngagement>
  exposure_rate: number | null; note: string
  position_funnel: { position: number; served: number; exposed: number; previewed: number; publisher_clicked: number }[]
}
type Preferences = {
  personalized: boolean; topics: string[]; country?: string
  mutedPublishers?: string[]; mutedKeywords?: string[]; diversity?: 'focused' | 'balanced' | 'broad'
}
type SavedSearch = { id: string; query: string; country: string; timespan: '24h' | '7d'; saved_at?: string }
type SearchResponse = Pick<Feed, 'impression_id' | 'profile_id' | 'source_mode' | 'source_message' | 'articles'> & {
  surface?: 'search'; country?: string; timespan?: string; served_at?: string; source_provider?: string | null
}
type HistoryResponse = { entries: HistoryEntry[] }

const navItems: { id: StudioPage; label: string; icon: typeof Activity }[] = [
  { id: 'overview', label: 'Overview', icon: Home },
  { id: 'ranking', label: 'Ranking inspector', icon: Layers },
  { id: 'evaluations', label: 'Evaluations', icon: BarChart3 },
  { id: 'sources', label: 'Data & sources', icon: Database },
  { id: 'serving', label: 'Serving health', icon: Activity },
]

function readLocal<T>(key: string, fallback: T): T {
  try { const value = localStorage.getItem(key); return value ? JSON.parse(value) as T : fallback }
  catch { return fallback }
}

function parsePreferenceList(value: string) {
  return [...new Set(value.split(',').map((item) => item.trim().slice(0, 60)).filter(Boolean))].slice(0, 8)
}

function importedPreferences(value: Record<string, unknown>): Preferences {
  const validCountries = new Set<string>(countryOptions.map(([code]) => code))
  const validTopics = new Set<string>(categories.slice(1))
  const list = (item: unknown) => Array.isArray(item) ? item.filter((entry): entry is string => typeof entry === 'string').slice(0, 8) : []
  const topics = Array.isArray(value.topics) ? value.topics.filter((topic): topic is string => typeof topic === 'string' && validTopics.has(topic)) : []
  const diversity = value.diversity === 'focused' || value.diversity === 'broad' || value.diversity === 'balanced' ? value.diversity : 'focused'
  return {
    personalized: value.personalized !== false,
    topics,
    country: typeof value.country === 'string' && validCountries.has(value.country) ? value.country : '',
    mutedPublishers: list(value.mutedPublishers),
    mutedKeywords: list(value.mutedKeywords),
    diversity,
  }
}

function storedStory(story: Story, impressionId?: string): Story {
  const { id, category, subcategory, title, source_name, provider_name, url, image_url, published_at, tone, reason } = story
  return { id, category, subcategory, title, source_name, provider_name, url, image_url, published_at, tone, reason, impression_id: impressionId || story.impression_id }
}

function attachImpression(feed: Feed): Feed {
  return { ...feed, articles: feed.articles.map((story) => ({ ...story, impression_id: story.impression_id || feed.impression_id })) }
}

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [studioRestricted, setStudioRestricted] = useState(PUBLIC_DEMO)
  const [profileId, setProfileId] = useState(PUBLIC_DEMO ? '' : 'technology')
  const [tab, setTab] = useState<ReaderTab>('for-you')
  const [readerPage, setReaderPage] = useState<ReaderPage>('feed')
  const [libraryTab, setLibraryTab] = useState<'saved' | 'history' | 'following'>('saved')
  const [category, setCategory] = useState<Category>('all')
  const [feed, setFeed] = useState<Feed | null>(null)
  const [history, setHistory] = useState<HistoryEntry[]>([])
  const [historyStatus, setHistoryStatus] = useState<LoadStatus>('loading')
  const [savedByProfile, setSavedByProfile] = useState<Record<string, Story[]>>(() => readLocal('newsrank.saved.v1', {}))
  const [hiddenByProfile, setHiddenByProfile] = useState<Record<string, string[]>>(() => readLocal('newsrank.hidden.v1', {}))
  const [hiddenImpressionsByProfile, setHiddenImpressionsByProfile] = useState<Record<string, Record<string, string>>>(() => readLocal('newsrank.hidden-impressions.v1', {}))
  const [preferencesByProfile, setPreferencesByProfile] = useState<Record<string, Preferences>>(() => readLocal('newsrank.preferences.v1', {}))
  const [savedSearchesByProfile, setSavedSearchesByProfile] = useState<Record<string, SavedSearch[]>>(() => readLocal('newsrank.searches.v1', {}))
  const [followedTopicsByProfile, setFollowedTopicsByProfile] = useState<Record<string, string[]>>(() => readLocal('newsrank.followed-topics.v1', {}))
  const [manualReviews, setManualReviews] = useState<SearchReview[]>(() => loadSearchReviews())
  const [liveReviews, setLiveReviews] = useState<LiveReview[]>(() => loadLiveReviews())
  const [results, setResults] = useState<Results | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [readiness, setReadiness] = useState<Readiness | null>(null)
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const [loadTest, setLoadTest] = useState<LoadTest | null>(null)
  const [sourceHealth, setSourceHealth] = useState<SourceHealth | null>(null)
  const [collectionStatus, setCollectionStatus] = useState<CollectionStatus | null>(null)
  const [engagement, setEngagement] = useState<Engagement | null>(null)
  const [resultsStatus, setResultsStatus] = useState<LoadStatus>('loading')
  const [healthStatus, setHealthStatus] = useState<LoadStatus>('loading')
  const [readinessStatus, setReadinessStatus] = useState<LoadStatus>('loading')
  const [metricsStatus, setMetricsStatus] = useState<LoadStatus>('loading')
  const [refreshing, setRefreshing] = useState(false)
  const [refreshingFeed, setRefreshingFeed] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loadMoreError, setLoadMoreError] = useState('')
  const [feedExposureFilter, setFeedExposureFilter] = useState<'all' | 'unexposed'>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [searchTimespan, setSearchTimespan] = useState<'24h' | '7d'>('24h')
  const [searchResults, setSearchResults] = useState<SearchResponse | null>(null)
  const [searchResultsQuery, setSearchResultsQuery] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selected, setSelected] = useState<Story | null>(null)
  const [selectedImpressionId, setSelectedImpressionId] = useState('')
  const [workspace, setWorkspace] = useState<Workspace>('reader')
  const [studioPage, setStudioPage] = useState<StudioPage>('overview')
  const [studioMenuOpen, setStudioMenuOpen] = useState(false)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const loadMoreSentinelRef = useRef<HTMLDivElement>(null)
  const loadingMoreRef = useRef(false)
  const requestCount = useRef(0)
  const feedRef = useRef<Feed | null>(null)
  const previousRoute = useRef('reader-feed')
  // Strict Mode replays mount effects; share the in-flight cookie bootstrap.
  const publicSessionRef = useRef<Promise<{ profile: Profile; privateStudio: boolean }> | null>(null)

  const preferences = preferencesByProfile[profileId] || { personalized: true, topics: [], country: '' }
  const saved = savedByProfile[profileId] || []
  const hidden = hiddenByProfile[profileId] || []
  const savedSearches = savedSearchesByProfile[profileId] || []
  const followedTopics = followedTopicsByProfile[profileId] || []
  const profile = profiles.find((item) => item.id === profileId)
  const stories = (feed?.articles || []).filter((story) => !hidden.includes(story.id))
  const noExposureCount = stories.filter((story) => !story.previously_exposed).length
  const visibleStories = feedExposureFilter === 'unexposed' ? stories.filter((story) => !story.previously_exposed) : stories
  feedRef.current = feed
  const routeKey = workspace === 'studio' ? `studio-${studioPage}` : `reader-${readerPage}`

  const loadFeed = useCallback(async (options: { forceRefresh?: boolean; previousIds?: Set<string> } = {}) => {
    if (!profileId) return
    const { forceRefresh = false, previousIds = new Set<string>() } = options
    const requestId = ++requestCount.current
    loadingMoreRef.current = false; setLoadingMore(false); setLoadMoreError('')
    setBusy(!forceRefresh); setRefreshingFeed(forceRefresh); setError('')
    setNotice(forceRefresh ? 'Checking connected news sources for new headlines…' : '')
    const apiTab = tab === 'headlines' || preferencesByProfile[profileId]?.personalized === false ? 'trending' : 'for-you'
    try {
      const params = new URLSearchParams({ profile_id: profileId, tab: apiTab, category, limit: '20' })
      if (preferencesByProfile[profileId]?.country) params.set('country', preferencesByProfile[profileId].country!)
      for (const publisher of preferencesByProfile[profileId]?.mutedPublishers || []) params.append('muted_publishers', publisher)
      for (const phrase of preferencesByProfile[profileId]?.mutedKeywords || []) params.append('muted_title_phrases', phrase)
      params.set('category_spread', apiTab === 'for-you' ? preferencesByProfile[profileId]?.diversity || 'focused' : 'focused')
      if (forceRefresh) params.set('refresh', 'true')
      const preferredTopics = apiTab === 'for-you'
        ? [...new Set([...(preferencesByProfile[profileId]?.topics || []), ...(followedTopicsByProfile[profileId] || [])])]
        : []
      if (preferredTopics.length) params.set('preferred_topics', preferredTopics.join(','))
      const hiddenIds = hiddenByProfile[profileId] || []
      if (hiddenIds.length) params.set('hidden_ids', hiddenIds.join(','))
      const response = await fetch(`${API}/api/feed?${params}`, { cache: forceRefresh ? 'no-store' : 'default', credentials: API_CREDENTIALS })
      if (!response.ok) throw new Error('Could not load the feed.')
      const nextFeed = attachImpression(await response.json() as Feed)
      if (requestId === requestCount.current) {
        setFeed(nextFeed)
        setLoadMoreError('')
        if (forceRefresh) {
          const newCount = nextFeed.articles.filter((article) => !previousIds.has(article.id)).length
          const message = nextFeed.source_mode !== 'live'
            ? nextFeed.source_message
            : newCount
              ? `Feed refreshed with ${newCount} new headline${newCount === 1 ? '' : 's'}.`
              : 'News sources checked. No new headlines were returned.'
          setNotice(message)
        }
      }
    } catch {
      if (requestId === requestCount.current) {
        if (forceRefresh && feedRef.current) setNotice('Could not refresh the news sources; showing the previous feed.')
        else setError('The NewsRank API is not responding. Start the backend and try again.')
      }
    } finally { if (requestId === requestCount.current) { setBusy(false); setRefreshingFeed(false) } }
  }, [profileId, tab, category, preferencesByProfile, followedTopicsByProfile, hiddenByProfile])

  const loadMore = useCallback(async () => {
    const currentFeed = feedRef.current
    if (!currentFeed?.has_more || !currentFeed.next_cursor || loadingMoreRef.current) return
    const requestId = ++requestCount.current
    loadingMoreRef.current = true; setLoadingMore(true); setLoadMoreError('')
    try {
      const apiTab = tab === 'headlines' || preferencesByProfile[profileId]?.personalized === false ? 'trending' : 'for-you'
      const params = new URLSearchParams({ profile_id: profileId, tab: apiTab, category, limit: '20', cursor: currentFeed.next_cursor })
      if (preferencesByProfile[profileId]?.country) params.set('country', preferencesByProfile[profileId].country!)
      for (const publisher of preferencesByProfile[profileId]?.mutedPublishers || []) params.append('muted_publishers', publisher)
      for (const phrase of preferencesByProfile[profileId]?.mutedKeywords || []) params.append('muted_title_phrases', phrase)
      params.set('category_spread', apiTab === 'for-you' ? preferencesByProfile[profileId]?.diversity || 'focused' : 'focused')
      const preferredTopics = apiTab === 'for-you'
        ? [...new Set([...(preferencesByProfile[profileId]?.topics || []), ...(followedTopicsByProfile[profileId] || [])])]
        : []
      if (preferredTopics.length) params.set('preferred_topics', preferredTopics.join(','))
      const hiddenIds = hiddenByProfile[profileId] || []
      if (hiddenIds.length) params.set('hidden_ids', hiddenIds.join(','))
      const response = await fetch(`${API}/api/feed?${params}`, { cache: 'no-store', credentials: API_CREDENTIALS })
      if (!response.ok) {
        if (response.status === 410) throw new Error('This feed expired. Refresh the feed to continue.')
        throw new Error('Could not load more headlines. Try again.')
      }
      const nextPage = attachImpression(await response.json() as Feed)
      if (requestId === requestCount.current) {
        const latestFeed = feedRef.current
        if (!latestFeed) return
        const existingIds = new Set(latestFeed.articles.map((story) => story.id))
        const newStories = nextPage.articles.filter((story) => !existingIds.has(story.id))
        setFeed({ ...latestFeed, articles: [...latestFeed.articles, ...newStories], has_more: nextPage.has_more, next_cursor: nextPage.next_cursor })
      }
    } catch (loadError) {
      if (requestId === requestCount.current) setLoadMoreError(loadError instanceof Error ? loadError.message : 'Could not load more headlines. Try again.')
    } finally {
      if (requestId === requestCount.current) { loadingMoreRef.current = false; setLoadingMore(false) }
    }
  }, [profileId, tab, category, preferencesByProfile, followedTopicsByProfile, hiddenByProfile])

  const loadHistory = useCallback(async () => {
    if (!profileId) return
    setHistoryStatus('loading')
    try {
      const result = await fetchJson<HistoryResponse>(`/api/history?profile_id=${profileId}`)
      setHistory(result.entries || []); setHistoryStatus('ready')
    } catch { setHistory([]); setHistoryStatus('error') }
  }, [profileId])

  const refreshEvidence = useCallback(async () => {
    setRefreshing(true)
    setResultsStatus('loading'); setHealthStatus('loading'); setReadinessStatus('loading'); setMetricsStatus('loading')
    const [r, h, ready, m, l, s, e, c] = await Promise.allSettled([
      fetchJson<Results>('/api/results'), fetchJson<Health>('/api/health'), fetchJson<Readiness>('/api/ready'), fetchJson<Metrics>('/api/metrics'),
      fetchJson<LoadTest>('/api/load-test'), fetchJson<SourceHealth>('/api/source-health'), fetchJson<Engagement>('/api/engagement'),
      fetchJson<CollectionStatus>('/api/collection-status'),
    ])
    if (r.status === 'fulfilled') { setResults(r.value); setResultsStatus('ready') } else { setResults(null); setResultsStatus('error') }
    if (h.status === 'fulfilled') { setHealth(h.value); setHealthStatus('ready') } else { setHealth(null); setHealthStatus('error') }
    if (ready.status === 'fulfilled') { setReadiness(ready.value); setReadinessStatus('ready') } else { setReadiness(null); setReadinessStatus('error') }
    if (m.status === 'fulfilled') { setMetrics(m.value); setMetricsStatus('ready') } else { setMetrics(null); setMetricsStatus('error') }
    if (l.status === 'fulfilled') setLoadTest(l.value)
    if (s.status === 'fulfilled') setSourceHealth(s.value)
    if (e.status === 'fulfilled') setEngagement(e.value)
    if (c.status === 'fulfilled') setCollectionStatus(c.value)
    setRefreshing(false)
  }, [])

  useEffect(() => {
    localStorage.setItem('newsrank.saved.v1', JSON.stringify(savedByProfile))
    localStorage.setItem('newsrank.hidden.v1', JSON.stringify(hiddenByProfile))
    localStorage.setItem('newsrank.hidden-impressions.v1', JSON.stringify(hiddenImpressionsByProfile))
    localStorage.setItem('newsrank.preferences.v1', JSON.stringify(preferencesByProfile))
    localStorage.setItem('newsrank.searches.v1', JSON.stringify(savedSearchesByProfile))
    localStorage.setItem('newsrank.followed-topics.v1', JSON.stringify(followedTopicsByProfile))
  }, [savedByProfile, hiddenByProfile, hiddenImpressionsByProfile, preferencesByProfile, savedSearchesByProfile, followedTopicsByProfile])
  useEffect(() => {
    localStorage.setItem('newsrank.manual-reviews.v1', JSON.stringify(manualReviews.slice(0, MAX_MANUAL_REVIEWS)))
  }, [manualReviews])
  useEffect(() => { saveLiveReviews(liveReviews) }, [liveReviews])
  useEffect(() => {
    let active = true
    const initializeReader = async () => {
      try {
        if (PUBLIC_DEMO) {
          if (!publicSessionRef.current) {
            publicSessionRef.current = (async () => {
              const response = await fetch(`${API}/api/session`, { method: 'POST', credentials: API_CREDENTIALS })
              const body = await response.json()
              if (!response.ok || body.mode !== 'public_demo' || !body.profile?.id) throw new Error('Public reader session unavailable')
              return { profile: body.profile as Profile, privateStudio: body.private_studio === true }
            })()
          }
          const { profile, privateStudio } = await publicSessionRef.current
          if (!active) return
          setStudioRestricted(privateStudio)
          setProfiles([profile])
          setProfileId(profile.id)
          if (!privateStudio) void refreshEvidence()
        } else {
          const response = await fetch(`${API}/api/profiles`, { credentials: API_CREDENTIALS })
          if (!response.ok) throw new Error('Profiles unavailable')
          const availableProfiles = await response.json()
          if (active) setProfiles(availableProfiles)
        }
      } catch {
        if (active) setError('The NewsRank API is not responding. Start the backend and try again.')
      }
    }
    void initializeReader()
    if (!PUBLIC_DEMO) void refreshEvidence()
    return () => { active = false }
  }, [refreshEvidence])
  useEffect(() => { void loadFeed() }, [loadFeed])
  useEffect(() => { void loadHistory() }, [loadHistory])
  useEffect(() => {
    const target = loadMoreSentinelRef.current
    if (feedExposureFilter === 'unexposed' && stories.length > 0 && visibleStories.length === 0) return
    if (!target || busy || refreshingFeed || loadingMore || loadMoreError || error || !feed?.has_more) return
    const observer = new IntersectionObserver(([entry]) => { if (entry.isIntersecting) void loadMore() }, { rootMargin: '700px 0px' })
    observer.observe(target)
    return () => observer.disconnect()
  }, [feed?.has_more, feed?.next_cursor, busy, refreshingFeed, loadingMore, loadMoreError, error, feedExposureFilter, stories.length, visibleStories.length, loadMore])
  useEffect(() => { if (selected && dialogRef.current && !dialogRef.current.open) dialogRef.current.showModal() }, [selected])
  useEffect(() => {
    if (previousRoute.current !== routeKey) headingRef.current?.focus()
    previousRoute.current = routeKey
  }, [routeKey])

  function updatePreferences(patch: Partial<Preferences>) {
    setPreferencesByProfile((current) => ({ ...current, [profileId]: { ...(current[profileId] || { personalized: true, topics: [], mutedPublishers: [], mutedKeywords: [], diversity: 'focused' }), ...patch } }))
  }
  function setRoute(next: ReaderPage) { setWorkspace('reader'); setReaderPage(next); setNotice('') }
  async function performSearch(query = searchQuery, country = preferences.country || '', timespan = searchTimespan, forceRefresh = false) {
    const normalizedQuery = query.trim()
    if (normalizedQuery.length < 2 || normalizedQuery.length > 120) {
      setSearchError('Enter a search between 2 and 120 characters.')
      return
    }
    setSearchQuery(normalizedQuery); setSearchTimespan(timespan); setSearching(true); setSearchError(''); setSearchResults(null); setSearchResultsQuery('')
    try {
      const response = await fetch(`${API}/api/search`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: API_CREDENTIALS,
        body: JSON.stringify({ query: normalizedQuery, profile_id: profileId, country: country || '', timespan, refresh: forceRefresh }),
        cache: 'no-store',
      })
      const body = await response.json()
      if (!response.ok) throw new Error(body.detail || 'News search is unavailable. Try again.')
      setSearchResultsQuery(normalizedQuery)
      setSearchResults({ ...body, articles: (body.articles || []).map((story: Story) => ({ ...story, impression_id: story.impression_id || body.impression_id })) })
    } catch (searchFailure) {
      setSearchError(searchFailure instanceof Error ? searchFailure.message : 'News search is unavailable. Try again.')
    } finally { setSearching(false) }
  }
  function toggleSavedSearch(search: Omit<SavedSearch, 'id' | 'saved_at'>) {
    const normalized = search.query.trim().toLowerCase()
    const existing = savedSearches.find((item) => item.query.toLowerCase() === normalized && item.country === search.country && item.timespan === search.timespan)
    setSavedSearchesByProfile((current) => ({ ...current, [profileId]: existing
      ? (current[profileId] || []).filter((item) => item.id !== existing.id)
      : [{ ...search, id: crypto.randomUUID(), saved_at: new Date().toISOString() }, ...(current[profileId] || [])] }))
  }
  function recordEvent(articleId: string, eventType: 'preview_open' | 'publisher_click', impressionId = selectedImpressionId) {
    if (!impressionId) return Promise.reject(new Error('No feed impression is available.'))
    return fetch(`${API}/api/events`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: API_CREDENTIALS,
      body: JSON.stringify({ event_id: crypto.randomUUID(), impression_id: impressionId, profile_id: profileId, article_id: articleId, event_type: eventType }),
      keepalive: eventType === 'publisher_click',
    })
  }
  function recordFeedback(articleId: string, eventType: 'save' | 'unsave' | 'hide' | 'unhide', impressionId?: string) {
    if (!impressionId) return
    void fetch(`${API}/api/events`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: API_CREDENTIALS,
      body: JSON.stringify({ event_id: crypto.randomUUID(), impression_id: impressionId, profile_id: profileId, article_id: articleId, event_type: eventType }),
    }).catch(() => undefined)
  }
  function recordExposure(articleId: string, impressionId: string) {
    if (!impressionId) return
    void fetch(`${API}/api/exposures`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: API_CREDENTIALS,
      body: JSON.stringify({ event_id: crypto.randomUUID(), impression_id: impressionId, profile_id: profileId, article_id: articleId }),
      keepalive: true,
    }).catch(() => undefined)
  }
  async function openStory(story: Story, impressionId = story.impression_id || feed?.impression_id || '') {
    setSelectedImpressionId(impressionId); setSelected(story); setNotice('')
    if (!impressionId) return
    try {
      const response = await recordEvent(story.id, 'preview_open', impressionId)
      if (!response.ok) throw new Error()
      setNotice('Preview opening recorded. This does not mean the article was read.')
      void loadHistory(); void fetch(`${API}/api/profiles`, { credentials: API_CREDENTIALS }).then((r) => r.json()).then(setProfiles)
    } catch { setNotice('Preview is available, but the history update could not be recorded.') }
  }
  function toggleSaved(story: Story, impressionId = story.impression_id || feed?.impression_id) {
    const isSaved = saved.some((item) => item.id === story.id)
    const actionImpression = isSaved ? saved.find((item) => item.id === story.id)?.impression_id || impressionId : impressionId
    setSavedByProfile((current) => ({ ...current, [profileId]: isSaved ? (current[profileId] || []).filter((item) => item.id !== story.id) : [storedStory(story, impressionId), ...(current[profileId] || [])] }))
    recordFeedback(story.id, isSaved ? 'unsave' : 'save', actionImpression)
    setNotice(isSaved ? 'Removed from this browser’s saved stories.' : 'Saved in this browser for this demo profile.')
  }
  function hideStory(story: Story) {
    setHiddenByProfile((current) => ({ ...current, [profileId]: [...new Set([...(current[profileId] || []), story.id])]}))
    setHiddenImpressionsByProfile((current) => ({ ...current, [profileId]: { ...(current[profileId] || {}), [story.id]: selectedImpressionId } }))
    recordFeedback(story.id, 'hide', selectedImpressionId)
    setSelected(null); setNotice('Story hidden from this browser’s feed for this profile.')
  }
  async function clearHistory() {
    try {
      const response = await fetch(`${API}/api/history?profile_id=${profileId}`, { method: 'DELETE', credentials: API_CREDENTIALS })
      if (!response.ok) throw new Error()
      await loadHistory()
      const updated = await fetch(`${API}/api/profiles`, { credentials: API_CREDENTIALS }).then((r) => r.json())
      setProfiles(updated); setNotice('This profile’s local interactions, save/hide feedback, and viewport exposure records were cleared.')
    } catch { setNotice('History could not be cleared. Check that the API is available.') }
  }
  function clearSaved() { saved.forEach((story) => recordFeedback(story.id, 'unsave', story.impression_id)); setSavedByProfile((current) => ({ ...current, [profileId]: [] })); setNotice('Saved stories cleared from this browser.') }
  function restoreHidden() {
    for (const [articleId, impressionId] of Object.entries(hiddenImpressionsByProfile[profileId] || {})) recordFeedback(articleId, 'unhide', impressionId)
    setHiddenByProfile((current) => ({ ...current, [profileId]: [] }))
    setHiddenImpressionsByProfile((current) => ({ ...current, [profileId]: {} }))
    setNotice('Hidden stories restored to this browser’s feed.')
  }
  function exportLocalReaderData() {
    const data: LocalReaderData = {
      saved, hidden, preferences: JSON.parse(JSON.stringify(preferences)), followedTopics, savedSearches,
    }
    const blob = new Blob([serializeReaderData(data)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url; link.download = `newsrank-reader-${profileId}.json`; link.click()
    URL.revokeObjectURL(url)
    setNotice('Browser-local Reader data exported. Server interaction history is excluded.')
  }
  async function importLocalReaderData(file: File, mode: 'merge' | 'replace') {
    if (file.size > 1_048_576) { setNotice('Import file is larger than 1 MiB.'); return }
    if (mode === 'replace' && !window.confirm(`Replace this browser’s saved stories, hidden stories, preferences, followed topics, and saved searches for ${profile?.name || profileId}?`)) return
    const parsed = parseReaderDataExport(await file.text())
    if (!parsed.ok) { setNotice(parsed.error); return }
    try {
      const current: LocalReaderData = { saved, hidden, preferences: JSON.parse(JSON.stringify(preferences)), followedTopics, savedSearches }
      const combined = combineReaderData(current, parsed.value.data, mode)
      setSavedByProfile((value) => ({ ...value, [profileId]: combined.saved }))
      setHiddenByProfile((value) => ({ ...value, [profileId]: combined.hidden }))
      setPreferencesByProfile((value) => ({ ...value, [profileId]: importedPreferences(combined.preferences) }))
      setFollowedTopicsByProfile((value) => ({ ...value, [profileId]: combined.followedTopics }))
      setSavedSearchesByProfile((value) => ({ ...value, [profileId]: combined.savedSearches.map((item) => ({ id: item.id, query: item.query, country: countryOptions.some(([code]) => code === item.country) ? item.country! : '', timespan: item.timespan === '7d' ? '7d' : '24h' })) }))
      setNotice(`Reader data ${mode === 'merge' ? 'merged' : 'replaced'} for this browser profile. Server interaction history was not imported.`)
    } catch (failure) { setNotice(failure instanceof Error ? failure.message : 'Reader data could not be imported.') }
  }

  function captureSearchForReview() {
    if (studioRestricted || !searchResults || !searchResultsQuery || !searchResults.articles.length) return
    const review = createSearchReview(searchResultsQuery, searchResults)
    setManualReviews((current) => [review, ...current].slice(0, MAX_MANUAL_REVIEWS))
    setStudioPage('evaluations')
    setWorkspace('studio')
  }

  function exportManualReviews() {
    if (!manualReviews.length) return
    const blob = new Blob([exportSearchReviews(manualReviews)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url; link.download = 'newsrank-manual-review.json'; link.click()
    URL.revokeObjectURL(url)
  }

  function clearManualReviews() {
    if (manualReviews.length && window.confirm('Delete all locally saved Search and related-coverage review snapshots?')) setManualReviews([])
  }

  function exportLiveReviews() {
    if (!liveReviews.length) return
    const blob = new Blob([serializeLiveReviews(liveReviews)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url; link.download = 'newsrank-live-relevance-review.json'; link.click()
    URL.revokeObjectURL(url)
  }

  function clearLiveReviewData() {
    if (liveReviews.length && window.confirm('Delete all browser-local live relevance review snapshots?')) {
      setLiveReviews([]); clearLiveReviews()
    }
  }

  if (!studioRestricted && workspace === 'studio') return <ModelStudio
    page={studioPage} setPage={(page) => { setStudioPage(page); setStudioMenuOpen(false) }} menuOpen={studioMenuOpen}
    setMenuOpen={setStudioMenuOpen} onOpenReader={() => setWorkspace('reader')} onRefresh={() => { void refreshEvidence() }}
    onRefreshFeed={() => { void loadFeed({ forceRefresh: true }); void refreshEvidence() }} refreshing={refreshing} headingRef={headingRef}
    feed={feed} results={results} resultsStatus={resultsStatus} health={health} healthStatus={healthStatus}
    readiness={readiness} readinessStatus={readinessStatus} metrics={metrics} metricsStatus={metricsStatus} loadTest={loadTest} sourceHealth={sourceHealth} collectionStatus={collectionStatus} engagement={engagement}
    manualReviews={manualReviews} setManualReviews={setManualReviews} onExportManualReviews={exportManualReviews} onClearManualReviews={clearManualReviews}
    liveReviews={liveReviews} setLiveReviews={setLiveReviews} onExportLiveReviews={exportLiveReviews} onClearLiveReviews={clearLiveReviewData}
  />

  const pageTitle = readerPage === 'preferences' ? 'Reading preferences' : readerPage === 'search' ? 'Search news.' : readerPage === 'library' ? 'My library' : tab === 'headlines' ? 'Explore the headlines.' : 'Good reading starts here.'
  return <div className="reader-app">
    {!studioRestricted && <PrototypeNote>LOCAL DEMO · Live headlines · Learned ranker not deployed</PrototypeNote>}
    <ReaderHeader tab={tab} setTab={(next) => { setTab(next); setRoute('feed') }} page={readerPage} setRoute={(next) => { setRoute(next); if (next === 'search' && !searchResults) setSearchError('') }}
      openStudio={studioRestricted ? undefined : () => setWorkspace('studio')} accountMode={studioRestricted && !!profileId} signedIn={profileId.startsWith('account-')} />

    {readerPage === 'preferences' ? <PreferencesPage
      headingRef={headingRef} profile={profile} profileId={profileId} setProfileId={setProfileId} profiles={profiles}
      preferences={preferences} updatePreferences={updatePreferences} setCategory={setCategory}
      historyCount={profile?.history_count || 0} savedCount={saved.length} hiddenCount={hidden.length}
      onClearHistory={() => void clearHistory()} onRestoreHidden={restoreHidden} onClearSaved={clearSaved}
      onBack={() => setRoute('feed')} notice={notice} openStudio={studioRestricted ? undefined : () => setWorkspace('studio')}
      onExportLocalData={exportLocalReaderData} onImportLocalData={(file, mode) => void importLocalReaderData(file, mode)}
    /> : <>
      <main className="reader-main" id="main-content">
        {readerPage === 'feed' ? <>
          <section className="reader-intro">
            <div><div className="eyebrow">YOUR NEWS EXPERIENCE</div><h1 ref={headingRef} tabIndex={-1}>{pageTitle}</h1>
              <p>{tab === 'headlines' ? 'Browse publisher headlines by topic, with each story linked to its original source.' : 'A quieter, more relevant way to discover stories.'}</p>
            </div>
            <button className="button secondary refresh-button" onClick={() => void loadFeed({ forceRefresh: true, previousIds: new Set(feed?.articles.map((article) => article.id) || []) })} disabled={busy || refreshingFeed}><RefreshCw size={16} className={busy || refreshingFeed ? 'spin' : ''} />{busy || refreshingFeed ? 'Checking sources…' : 'Refresh feed'}</button>
          </section>
      <CategoryNav category={category} setCategory={setCategory} country={preferences.country || ''} setCountry={(country) => updatePreferences({ country })} />
          <SourceBar feed={feed} count={stories.length} personalized={preferences.personalized} />
          {feed?.country && <div className="country-note" role="note">{feed.source_message}</div>}
          {!busy && stories.length > 0 && <div className="exposure-filter" role="group" aria-label="Filter stories by prior exposure">
            <button className={feedExposureFilter === 'all' ? 'active' : ''} aria-pressed={feedExposureFilter === 'all'} onClick={() => setFeedExposureFilter('all')}>All ({stories.length})</button>
            <button className={feedExposureFilter === 'unexposed' ? 'active' : ''} aria-pressed={feedExposureFilter === 'unexposed'} onClick={() => setFeedExposureFilter('unexposed')}>No recorded exposure ({noExposureCount})</button>
            <span>Previously in view means a card was at least half visible for one second; it does not mean it was read.</span>
          </div>}
          {notice && <div className="notice-box reader-notice" role="status">{notice}</div>}
          {error && <StateCard title="Feed unavailable" message={error} action="Try again" onAction={() => void loadFeed({ forceRefresh: true, previousIds: new Set(feed?.articles.map((article) => article.id) || []) })} error />}
          {busy && !error && <StateCard title="Gathering your stories" message="Checking connected news sources and your local profile." loading />}
          {!busy && !error && !stories.length && <StateCard title={feed?.has_more ? loadMoreError ? 'More stories could not load' : 'Looking for more stories' : 'No stories in this view'} message={feed?.has_more ? loadMoreError || 'Checking the next page of current headlines.' : hidden.length ? 'All current stories are hidden for this profile.' : 'There are no articles available for this category yet.'} loading={feed?.has_more && !loadMoreError} />}
          {!busy && !error && stories.length > 0 && visibleStories.length === 0 && <StateCard title="No stories without recorded exposure" message={feed?.has_more ? 'Load another page below to check for stories that have not been in view for this profile.' : 'Every currently available story has a recorded viewport exposure. This does not mean it was read.'} action={!feed?.has_more ? 'Show all stories' : undefined} onAction={() => setFeedExposureFilter('all')} />}
          {!busy && !error && visibleStories.length > 0 && <div className="reader-grid">
            <section className="feed-column" aria-label="News feed">
              <LeadStory story={visibleStories[0]} relatedStories={stories} onOpenRelated={(story) => void openStory(story)} saved={saved.some((item) => item.id === visibleStories[0].id)} onOpen={() => void openStory(visibleStories[0])} onSave={() => toggleSaved(visibleStories[0])} profileId={profileId} impressionId={visibleStories[0].impression_id || feed?.impression_id || ''} onExposure={recordExposure} />
              <div className="list-title"><h2>More {tab === 'headlines' ? 'headlines' : 'to explore'}</h2><span>{Math.max(0, visibleStories.length - 1)} stories</span></div>
              <div className="story-list">{visibleStories.slice(1).map((story) => <StoryRow key={story.id} story={story} relatedStories={stories} onOpenRelated={(related) => void openStory(related)} saved={saved.some((item) => item.id === story.id)} onOpen={() => void openStory(story)} onSave={() => toggleSaved(story)} profileId={profileId} impressionId={story.impression_id || feed?.impression_id || ''} onExposure={recordExposure} />)}</div>
              <div className="feed-footer"><Sparkles size={19} /><div><strong>Your feed adapts to your interactions.</strong><span>Viewport exposure, preview openings, and publisher clicks are separate signals. None means the article was read.</span></div><span>{profile?.history_count || 0} INTERACTIONS <ArrowDownRight size={14} /></span></div>
            </section>
          </div>}
          {!busy && !error && <div ref={loadMoreSentinelRef} className="feed-pagination" role="status" aria-live="polite">
            {loadingMore ? <span><LoaderCircle size={15} className="spin" /> Gathering more headlines…</span>
              : loadMoreError ? <><span>{loadMoreError}</span><button className="button secondary" onClick={() => loadMoreError.startsWith('This feed expired') ? void loadFeed({ forceRefresh: true }) : void loadMore()}>{loadMoreError.startsWith('This feed expired') ? 'Refresh feed' : 'Try again'}</button></>
              : feed?.has_more ? <button className="button secondary" onClick={() => void loadMore()}>Load more stories</button>
              : stories.length > 0 ? <span>{feedExposureFilter === 'unexposed' && !visibleStories.length ? 'No further stories without recorded exposure are available.' : feed?.source_mode === 'live' || feed?.source_mode === 'live_cached' ? 'You’re caught up with the current headlines from these sources.' : 'You’re caught up with the stories in this demo feed.'}</span>
              : null}
          </div>}
        </> : readerPage === 'search' ? <>
          <section className="reader-intro"><div><div className="eyebrow">SEARCH THE NEWS</div><h1 ref={headingRef} tabIndex={-1}>{pageTitle}</h1><p>Search recent publisher headlines. Results are separate from your recommendation feed.</p></div></section>
          <form className="news-search" onSubmit={(event) => { event.preventDefault(); void performSearch() }}>
            <label className="search-input"><Search size={19} /><span className="sr-only">Search query</span><input aria-label="Search query" value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder="Search topics, events, or phrases" maxLength={120} /></label>
            <label>Time range<select aria-label="Search time range" value={searchTimespan} onChange={(event) => setSearchTimespan(event.target.value as '24h' | '7d')}><option value="24h">Past 24 hours</option><option value="7d">Past 7 days</option></select></label>
            <label>Country<select aria-label="Search country" value={preferences.country || ''} onChange={(event) => updatePreferences({ country: event.target.value })}><option value="">Global</option>{countryOptions.map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select></label>
            <button className="button primary" type="submit" disabled={searching || searchQuery.trim().length < 2}>{searching ? <LoaderCircle size={15} className="spin" /> : <Search size={15} />}{searching ? 'Searching…' : 'Search'}</button>
          </form>
          <p className="search-privacy">Your query goes to GDELT first; if it errors, configured GNews or FreeNewsApi may also receive it. NewsRank stores it only when you save the search or explicitly capture a review, in this browser. Headlines are not independently verified.</p>
          {searchError && <StateCard title="Search unavailable" message={searchError} error />}
          {searchResults && <>
            <div className="search-result-head"><div><span className="source-badge badge-live"><i />{sourceName(searchResults.source_mode)}</span><span className="source-detail">{searchResults.source_provider ? `via ${searchResults.source_provider} · ` : ''}{searchResults.articles.length} results · {searchResults.timespan === '7d' ? 'Past 7 days' : 'Past 24 hours'}{searchResults.country ? ` · ${countryOptions.find(([code]) => code === searchResults.country)?.[1] || searchResults.country}` : ''}</span></div>
              <div className="search-result-actions"><button className="button secondary" onClick={() => void performSearch(searchResultsQuery, searchResults.country || '', searchResults.timespan === '7d' ? '7d' : '24h', true)} disabled={searching}><RefreshCw size={15} className={searching ? 'spin' : ''} />Refresh results</button>
                <button className="button secondary" onClick={() => toggleSavedSearch({ query: searchResultsQuery, country: searchResults.country || '', timespan: searchResults.timespan === '7d' ? '7d' : '24h' })}>
                  <Bookmark size={15} />{savedSearches.some((item) => item.query.toLowerCase() === searchResultsQuery.trim().toLowerCase() && item.country === (searchResults.country || '') && item.timespan === (searchResults.timespan === '7d' ? '7d' : '24h')) ? 'Saved search' : 'Save search'}
                </button>
                {!studioRestricted && searchResults.articles.length > 0 && <button className="button secondary" onClick={captureSearchForReview}><FlaskConical size={15} />Review results</button>}
              </div></div>
            {searchResults.source_message && <p className="search-source-message">{searchResults.source_message}</p>}
            {searchResults.articles.length ? <div className="search-results story-list">{searchResults.articles.map((story) => <StoryRow key={story.id} story={story} relatedStories={searchResults.articles} onOpenRelated={(related) => void openStory(related, related.impression_id || searchResults.impression_id)} saved={saved.some((item) => item.id === story.id)} onOpen={() => void openStory(story, story.impression_id || searchResults.impression_id)} onSave={() => toggleSaved(story, story.impression_id || searchResults.impression_id)} profileId={profileId} impressionId={story.impression_id || searchResults.impression_id} onExposure={recordExposure} />)}</div>
              : <StateCard title="No matching headlines" message="Try a shorter query or a wider time range. NewsRank does not fill search results with demo stories." />}
          </>}
        </> : <LibraryPage
          headingRef={headingRef} libraryTab={libraryTab} setLibraryTab={setLibraryTab} saved={saved} history={history}
          historyStatus={historyStatus} historyCount={profile?.history_count || 0} savedSearches={savedSearches} followedTopics={followedTopics}
          onToggleFollow={(topic) => setFollowedTopicsByProfile((current) => ({ ...current, [profileId]: (current[profileId] || []).includes(topic) ? (current[profileId] || []).filter((item) => item !== topic) : [...(current[profileId] || []), topic] }))}
          onRemoveSearch={(id) => setSavedSearchesByProfile((current) => ({ ...current, [profileId]: (current[profileId] || []).filter((item) => item.id !== id) }))}
          onExploreTopic={(topic) => { setCategory(topic as Category); setTab('headlines'); setRoute('feed') }}
          onRunSearch={(search) => { setSearchQuery(search.query); setSearchTimespan(search.timespan); setRoute('search'); void performSearch(search.query, search.country, search.timespan) }}
          onOpen={(story, impressionId) => void openStory(story, impressionId)} onSave={(story) => toggleSaved(story)} setRoute={setRoute}
        />}
      </main>
      <ReaderFooter openStudio={studioRestricted ? undefined : () => setWorkspace('studio')} />
    </>}

    {selected && <dialog ref={dialogRef} className="story-dialog" aria-labelledby="story-dialog-title"
      onCancel={(event) => { event.preventDefault(); setSelected(null) }} onClick={(event) => event.target === event.currentTarget && setSelected(null)}>
      <header className="dialog-head"><span className="source-badge">{selected.source_name || 'Original sample story'}</span><span>NewsRank preview</span><button className="icon-button" aria-label="Close preview" onClick={() => setSelected(null)}><X size={19} /></button></header>
      <StoryImage story={selected} className="dialog-image" />
      <div className="dialog-content">
        <div className="story-meta"><strong>{selected.category}</strong><span>·</span><span>{selected.source_name || selected.subcategory || 'Sample story'}</span><span>·</span><time title={selected.provider_name === 'GDELT' ? 'First seen by GDELT; shown in your local time' : 'Publisher-reported time; shown in your local time'} dateTime={selected.published_at || undefined}>{formatPublishedAt(selected.published_at, selected.provider_name)}</time></div>
        <h2 id="story-dialog-title">{selected.title}</h2>
        {selected.summary && <p className="dialog-summary">{selected.summary}</p>}
        {isPersonalizedReason(selected.reason) && <div className="reason-box"><Sparkles size={17} /><span>{selected.reason}. This is a feed explanation, not a model score.</span></div>}
        <p className="source-explainer">{selected.url
          ? `This publisher headline was supplied through ${selected.provider_name || 'a news provider'}. NewsRank links to the publisher’s original report and does not independently fact-check it.`
          : 'This is original sample copy from the NewsRank repository, not a real publisher article.'}</p>
        <CoverageTimeline story={selected} stories={searchResults?.articles.some((item) => item.id === selected.id) ? searchResults.articles : stories}
          onPublisherClick={(item) => void recordEvent(item.id, 'publisher_click', item.impression_id || selectedImpressionId)} />
        {notice && <div className="notice-box" role="status">{notice}</div>}
        <div className="dialog-actions"><button className="button primary" onClick={() => toggleSaved(selected)}><Bookmark size={15} />{saved.some((item) => item.id === selected.id) ? 'Saved' : 'Save story'}</button>
          <button className="button secondary" onClick={() => hideStory(selected)}><Eye size={15} />Hide from feed</button>
          {selected.url ? <a className="button text-action" href={selected.url} target="_blank" rel="noopener noreferrer" onClick={() => { void recordEvent(selected.id, 'publisher_click') }}>Open original article <ExternalLink size={14} /></a> : <button className="button text-action" onClick={() => setSelected(null)}>Back to feed</button>}
        </div>
        <p className="dialog-footnote">Preview openings and publisher clicks are recorded separately. Neither proves the article was read.</p>
      </div>
    </dialog>}
  </div>
}

function PrototypeNote({ children }: { children: string }) { return <div className="prototype-note">{children}</div> }

function ReaderHeader({ tab, setTab, page, setRoute, openStudio, accountMode, signedIn }: {
  tab: ReaderTab; setTab: (tab: ReaderTab) => void; page: ReaderPage; setRoute: (page: ReaderPage) => void
  openStudio?: () => void; accountMode: boolean; signedIn: boolean
}) {
  return <header className="reader-header"><div className="reader-header-inner">
    <a className="brand" href="#top" onClick={(event) => { event.preventDefault(); setRoute('feed') }}><span className="brand-mark">N</span><span>NewsRank<span className="brand-period">.</span></span></a>
    <nav className="reader-nav" aria-label="Reader navigation">
      <button className={page === 'feed' && tab === 'for-you' ? 'active' : ''} aria-current={page === 'feed' && tab === 'for-you' ? 'page' : undefined} onClick={() => setTab('for-you')}>For you</button>
      <button className={page === 'feed' && tab === 'headlines' ? 'active' : ''} aria-current={page === 'feed' && tab === 'headlines' ? 'page' : undefined} onClick={() => setTab('headlines')}>Headlines</button>
      <button className={page === 'search' ? 'active' : ''} aria-current={page === 'search' ? 'page' : undefined} onClick={() => setRoute('search')}>Search</button>
      <button className={page === 'library' ? 'active' : ''} aria-current={page === 'library' ? 'page' : undefined} onClick={() => setRoute('library')}>My library</button>
    </nav>
    <div className="reader-actions"><button className="button icon-control" aria-label="Reading preferences" title="Reading preferences" onClick={() => setRoute('preferences')}><SlidersHorizontal size={17} /></button>
      {openStudio && <button className="button secondary studio-link" onClick={openStudio}><FlaskConical size={16} /><span>Model Studio</span><ExternalLink size={14} /></button>}
      {accountMode && (signedIn ? <form method="post" action={API.replace(/\/$/, '') + '/api/auth/logout'}><button type="submit" className="button secondary">Log out</button></form> : <a className="button secondary" href="/login">Log in</a>)}
    </div>
  </div></header>
}

function CategoryNav({ category, setCategory, country, setCountry }: {
  category: Category; setCategory: (category: Category) => void; country: string; setCountry: (country: string) => void
}) {
  return <nav className="category-nav" aria-label="News categories">
    {categories.map((item) => <button key={item} className={category === item ? 'active' : ''} aria-pressed={category === item} onClick={() => setCategory(item)}>{item === 'all' ? 'All' : capitalize(item)}</button>)}
    <label className="country-filter">News from <select aria-label="News country" value={country} onChange={(event) => setCountry(event.target.value)}>
      <option value="">Global</option>{countryOptions.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
    </select></label>
  </nav>
}

function SourceBar({ feed, count, personalized }: { feed: Feed | null; count: number; personalized: boolean }) {
  const source = feed?.source_mode || 'unavailable'
  const ordering = feed?.ranking_mode === 'provider_order' ? 'Provider ordering' : feed?.ranking_mode === 'topic_preference' ? 'Topic preference ordering' : feed?.preferred_topics?.length ? 'Profile + topic preferences' : personalized ? 'Local profile ordering' : 'Provider ordering'
  const countryName = countryOptions.find(([code]) => code === feed?.country)?.[1]
  return <div className="source-bar"><span className={`source-badge badge-${source}`}><i />{sourceName(source)}</span><span className="source-detail">{countryName ? `Country focus · ${countryName}` : feed?.source_mode === 'demo' || feed?.source_mode === 'unavailable' ? 'Original sample catalog' : ordering}</span><span className="story-count">{count} stories loaded</span></div>
}

function StoryImage({ story, className = '' }: { story: Story; className?: string }) {
  // Reset image state when an article is refreshed with a different image URL.
  return <StoryImageContent key={story.id + ':' + (story.image_url || '')} story={story} className={className} />
}

function StoryImageContent({ story, className }: { story: Story; className: string }) {
  const [state, setState] = useState<'loading' | 'loaded' | 'failed'>(story.image_url ? 'loading' : 'failed')
  const loaded = state === 'loaded'
  return <span className={`story-image tone-${story.tone || 'green'} ${className}${loaded ? ' has-image' : ''}`} data-image-state={state} aria-hidden="true">
    {!loaded && <>
      <span className="image-orbit" />
      <span className="image-symbol">{story.category.toLowerCase().includes('sport') ? '◉' : story.category.toLowerCase().includes('science') ? '✳' : '◈'}</span>
      {state === 'failed' && <span className="image-fallback-label">{story.source_name ? 'Publisher image unavailable' : 'NewsRank illustration'}</span>}
    </>}
    {story.image_url && state !== 'failed' && <img
      src={story.image_url} alt="" loading="lazy" decoding="async"
      referrerPolicy="strict-origin-when-cross-origin"
      onLoad={(event) => setState(event.currentTarget.naturalWidth > 0 ? 'loaded' : 'failed')}
      onError={() => setState('failed')} />}
  </span>
}

function useViewportExposure(articleId: string, impressionId: string, profileId: string, onExposure?: (articleId: string, impressionId: string) => void) {
  const targetRef = useRef<HTMLElement>(null)
  const sentImpressionRef = useRef('')
  const callbackRef = useRef(onExposure)
  useEffect(() => { callbackRef.current = onExposure }, [onExposure])
  useEffect(() => {
    const target = targetRef.current
    if (!target || !impressionId || typeof IntersectionObserver === 'undefined' || sentImpressionRef.current === impressionId) return
    let timer: number | undefined
    let inViewport = false
    const scheduleExposure = () => {
      if (timer !== undefined) window.clearTimeout(timer)
      if (inViewport && document.visibilityState === 'visible') {
        timer = window.setTimeout(() => {
          sentImpressionRef.current = impressionId
          callbackRef.current?.(articleId, impressionId)
        }, 1000)
      }
    }
    const observer = new IntersectionObserver(([entry]) => {
      inViewport = entry.isIntersecting && entry.intersectionRatio >= 0.5
      scheduleExposure()
    }, { threshold: [0.5] })
    observer.observe(target)
    document.addEventListener('visibilitychange', scheduleExposure)
    return () => { if (timer !== undefined) window.clearTimeout(timer); document.removeEventListener('visibilitychange', scheduleExposure); observer.disconnect() }
  }, [articleId, impressionId, profileId])
  return targetRef
}

function LeadStory({ story, saved, onOpen, onSave, profileId = '', impressionId = '', onExposure, relatedStories = [], onOpenRelated }: { story: Story; saved: boolean; onOpen: () => void; onSave: () => void; profileId?: string; impressionId?: string; onExposure?: (articleId: string, impressionId: string) => void; relatedStories?: Story[]; onOpenRelated?: (story: Story) => void }) {
  const exposureRef = useViewportExposure(story.id, impressionId, profileId, onExposure)
  return <article ref={exposureRef} data-testid="story-card" data-article-id={story.id} className="lead-card"><StoryImage story={story} className="lead-image" /><div className="lead-copy">
    <div className="story-meta"><strong>{story.category}</strong><span>·</span><span>{story.source_name || story.subcategory || 'Sample story'}</span><span>·</span><time title={story.provider_name === 'GDELT' ? 'First seen by GDELT; shown in your local time' : 'Publisher-reported time; shown in your local time'} dateTime={story.published_at || undefined}>{formatPublishedAt(story.published_at, story.provider_name)}</time>{story.previously_exposed && <span className="exposure-badge">Previously in view</span>}</div>
    {!story.source_name && <div className="lead-source">ORIGINAL NEWSRANK SAMPLE</div>}
    <h2>{story.title}</h2>{story.summary && <p>{story.summary}</p>}
    {isPersonalizedReason(story.reason) && <div className="lead-reason"><Sparkles size={16} />{story.reason}</div>}
    <RelatedCoverage story={story} stories={relatedStories} onOpen={onOpenRelated} />
    <div className="lead-actions"><button className="button primary" onClick={onOpen}>Read preview <ArrowRight size={15} /></button><button className="button icon-control" aria-label={saved ? 'Remove saved story' : 'Save story'} aria-pressed={saved} onClick={onSave}><Bookmark size={17} fill={saved ? 'currentColor' : 'none'} /></button></div>
  </div></article>
}

function StoryRow({ story, saved, onOpen, onSave, profileId = '', impressionId = '', onExposure, relatedStories = [], onOpenRelated }: { story: Story; saved: boolean; onOpen: () => void; onSave: () => void; profileId?: string; impressionId?: string; onExposure?: (articleId: string, impressionId: string) => void; relatedStories?: Story[]; onOpenRelated?: (story: Story) => void }) {
  const exposureRef = useViewportExposure(story.id, impressionId, profileId, onExposure)
  return <article ref={exposureRef} data-testid="story-card" data-article-id={story.id} className="story-row"><button className="row-open" onClick={onOpen} aria-label={`Read preview: ${story.title}`}><StoryImage story={story} className="row-image" /><span className="row-copy"><span className="story-meta"><strong>{story.category}</strong><span>·</span><span>{story.source_name || story.subcategory || 'Sample story'}</span><span>·</span><time title={story.provider_name === 'GDELT' ? 'First seen by GDELT; shown in your local time' : 'Publisher-reported time; shown in your local time'} dateTime={story.published_at || undefined}>{formatPublishedAt(story.published_at, story.provider_name)}</time>{story.previously_exposed && <span className="exposure-badge">Previously in view</span>}</span><strong className="row-title">{story.title}</strong>{story.summary && <span className="row-summary">{story.summary}</span>}{isPersonalizedReason(story.reason) && <span className="row-reason"><Sparkles size={13} />{story.reason}</span>}</span></button><button className="button icon-control row-save" aria-label={saved ? 'Remove saved story' : 'Save story'} aria-pressed={saved} onClick={onSave}><Bookmark size={17} fill={saved ? 'currentColor' : 'none'} /></button><RelatedCoverage story={story} stories={relatedStories} onOpen={onOpenRelated} /></article>
}

function RelatedCoverage({ story, stories, onOpen }: { story: Story; stories: Story[]; onOpen?: (story: Story) => void }) {
  const related = (story.related_ids || []).map((id) => stories.find((item) => item.id === id)).filter((item): item is Story => Boolean(item))
  if (!related.length) return null
  return <div className="related-coverage"><strong>Potentially related coverage</strong>{related.map((item) => <button key={item.id} onClick={() => onOpen?.(item)}>{item.source_name || 'Publisher'} · {item.title}</button>)}<span>Title and date similarity is a discovery hint; it does not establish accuracy or corroboration.</span></div>
}

function CoverageTimeline({ story, stories, onPublisherClick }: { story: Story; stories: Story[]; onPublisherClick: (story: Story) => void }) {
  const related = (story.related_ids || []).map((id) => stories.find((item) => item.id === id)).filter((item): item is Story => Boolean(item))
  if (!related.length) return null
  const timeline = [story, ...related].sort((left, right) => {
    const leftTime = Date.parse(left.published_at || '')
    const rightTime = Date.parse(right.published_at || '')
    if (!Number.isFinite(leftTime)) return Number.isFinite(rightTime) ? 1 : 0
    if (!Number.isFinite(rightTime)) return -1
    return leftTime - rightTime
  })
  return <section className="coverage-timeline" aria-label="Potentially related coverage timeline">
    <div className="timeline-heading"><div><span className="eyebrow">STORY CONTEXT</span><h3>Potentially related coverage</h3></div><span>{timeline.length} headlines</span></div>
    <p>Ordered by available dates. Similar headlines may describe different developments; NewsRank has not verified that they report the same event.</p>
    <ol>{timeline.map((item) => <li key={item.id} className={item.id === story.id ? 'current' : ''}>
      <time dateTime={item.published_at || undefined}>{item.published_at ? formatPublishedAt(item.published_at, item.provider_name) : 'Date unavailable'}<small>{item.provider_name === 'GDELT' ? 'First seen' : 'Publisher date'}</small></time>
      <div><span className="timeline-publisher">{item.source_name || 'Publisher'}</span>
        {item.id === story.id ? <strong>{item.title}<em>Current story</em></strong>
          : item.url ? <a href={item.url} target="_blank" rel="noopener noreferrer" onClick={() => onPublisherClick(item)}>{item.title}<ExternalLink size={12} /></a>
            : <span>{item.title}</span>}
      </div>
    </li>)}</ol>
  </section>
}

function LibraryPage({ headingRef, libraryTab, setLibraryTab, saved, history, historyStatus, historyCount, savedSearches, followedTopics, onToggleFollow, onRemoveSearch, onExploreTopic, onRunSearch, onOpen, onSave, setRoute }: {
  headingRef: RefObject<HTMLHeadingElement>; libraryTab: 'saved' | 'history' | 'following'; setLibraryTab: (tab: 'saved' | 'history' | 'following') => void
  saved: Story[]; history: HistoryEntry[]; historyStatus: LoadStatus; historyCount: number; savedSearches: SavedSearch[]; followedTopics: string[]
  onToggleFollow: (topic: string) => void; onRemoveSearch: (id: string) => void; onExploreTopic: (topic: string) => void; onRunSearch: (search: SavedSearch) => void
  onOpen: (story: Story, impressionId?: string) => void; onSave: (story: Story) => void; setRoute: (page: ReaderPage) => void
}) {
  const empty = libraryTab === 'saved' ? saved.length === 0 : libraryTab === 'history' ? historyStatus === 'ready' && history.length === 0 : false
  return <>
    <section className="page-heading library-heading"><div className="eyebrow">YOUR READING SPACE</div><h1 ref={headingRef} tabIndex={-1}>My library</h1><p>Keep track of saved stories, local preview activity, topics, and searches.</p></section>
    <div className="library-grid"><main className="library-main"><div className="library-toolbar"><div className="segmented"><button className={libraryTab === 'saved' ? 'active' : ''} onClick={() => setLibraryTab('saved')}>Saved ({saved.length})</button><button className={libraryTab === 'history' ? 'active' : ''} onClick={() => setLibraryTab('history')}>History ({historyCount})</button><button className={libraryTab === 'following' ? 'active' : ''} onClick={() => setLibraryTab('following')}>Following ({followedTopics.length + savedSearches.length})</button></div><span className="local-label">LOCAL DEMO</span></div>
      {libraryTab === 'history' && historyStatus === 'loading' && <StateCard title="Loading history" message="Reading this profile’s local interaction log." loading />}
      {libraryTab === 'history' && historyStatus === 'error' && <StateCard title="History unavailable" message="The local NewsRank API could not load interaction history." />}
      {empty && <div className="library-empty"><span className="empty-icon"><Bookmark size={19} /></span><strong>{libraryTab === 'saved' ? 'No saved stories yet' : libraryTab === 'history' ? 'No recent activity yet' : 'Nothing followed yet'}</strong><p>{libraryTab === 'saved' ? 'Save stories you want to revisit.' : libraryTab === 'history' ? 'Preview openings and publisher clicks appear here. They are not proof of reading.' : 'Follow topics from here or save a search to keep it in this browser.'}</p><button className="button primary" onClick={() => setRoute(libraryTab === 'following' ? 'search' : 'feed')}>{libraryTab === 'following' ? 'Search news' : 'Explore your feed'}</button></div>}
      {!empty && libraryTab === 'saved' && <div className="library-list">{saved.map((story) => <StoryRow key={story.id} story={story} saved onOpen={() => onOpen(story, story.impression_id)} onSave={() => onSave(story)} />)}</div>}
      {!empty && libraryTab === 'history' && historyStatus === 'ready' && <div className="history-list">{history.map((entry, index) => <button className="history-item" key={`${entry.happened_at}-${index}`} onClick={() => onOpen(entry.article, entry.impression_id || undefined)}><span className="history-type"><Clock3 size={14} />{eventLabel(entry.event_type)}</span><strong>{entry.article.title || entry.article.id}</strong><span>{entry.article.category || 'Story'} · {formatDateTime(entry.happened_at)}</span></button>)}</div>}
      {libraryTab === 'following' && <div className="following-layout">
        <section className="preferences-card"><h2>Topics <span className="local-label">LOCAL ONLY</span></h2><p className="following-note">Followed topics get a small boost in For You. Explore opens publisher headlines filtered to that category.</p><div className="topic-chips">{categories.slice(1).map((topic) => <button key={topic} className={followedTopics.includes(topic) ? 'selected' : ''} aria-pressed={followedTopics.includes(topic)} onClick={() => onToggleFollow(topic)}>{followedTopics.includes(topic) ? 'Following · ' : 'Follow · '}{capitalize(topic)}</button>)}</div>
          {followedTopics.length > 0 && <div className="following-topics">{followedTopics.map((topic) => <div className="following-item" key={topic}><strong>{capitalize(topic)}</strong><button className="button secondary" onClick={() => onExploreTopic(topic)}>Explore headlines</button></div>)}</div>}
        </section>
        <section className="preferences-card"><h2>Saved searches <span className="local-label">NO ALERTS</span></h2><p className="following-note">Saved search settings stay in this browser. They do not run in the background or send notifications.</p>
          {savedSearches.length ? <div className="saved-search-list">{savedSearches.map((item) => <div className="following-item" key={item.id}><button className="saved-search-open" onClick={() => onRunSearch(item)}><strong>{item.query}</strong><span>{item.timespan === '7d' ? 'Past 7 days' : 'Past 24 hours'}{item.country ? ` · ${countryOptions.find(([code]) => code === item.country)?.[1] || item.country}` : ' · Global'}</span></button><button className="button secondary" onClick={() => onRemoveSearch(item.id)}>Remove</button></div>)}</div> : <p className="following-note">No saved searches yet.</p>}
          <button className="button secondary" onClick={() => setRoute('search')}><Search size={15} />Search news</button>
        </section>
      </div>}
      <div className="notice-box library-notice"><Info size={16} />Saved stories and hidden states stay in this browser. History is stored in local SQLite; an interaction does not mean an article was read.</div>
    </main></div>
  </>
}

function PreferencesPage({ headingRef, profile, profileId, setProfileId, profiles, preferences, updatePreferences, setCategory, historyCount, savedCount, hiddenCount, onClearHistory, onRestoreHidden, onClearSaved, onBack, notice, openStudio, onExportLocalData, onImportLocalData }: {
  headingRef: RefObject<HTMLHeadingElement>; profile?: Profile; profileId: string; setProfileId: (id: string) => void; profiles: Profile[]
  preferences: Preferences; updatePreferences: (patch: Partial<Preferences>) => void; setCategory: (category: Category) => void
  historyCount: number; savedCount: number; hiddenCount: number; onClearHistory: () => void; onRestoreHidden: () => void; onClearSaved: () => void; onBack: () => void; notice: string; openStudio?: () => void
  onExportLocalData: () => void; onImportLocalData: (file: File, mode: 'merge' | 'replace') => void
}) {
  const importRef = useRef<HTMLInputElement>(null)
  const [importMode, setImportMode] = useState<'merge' | 'replace'>('merge')
  return <main className="preferences-page">
    <section className="page-heading"><div className="eyebrow">YOUR ACCOUNT</div><h1 ref={headingRef} tabIndex={-1}>Reading preferences</h1><p>Choose how NewsRank personalizes your experience.</p></section>
    <div className="notice-box preferences-notice"><Info size={17} /><span>{profileId.startsWith('account-') ? <><strong>Your account.</strong> Interaction history is tied to your signed-in reader identity. Saved stories and preferences remain in this browser.</> : <><strong>Local demo controls.</strong> Profile settings and saved stories stay in this browser. Guest interaction history is not tied to an authenticated account.</>}</span></div>
    <div className="preferences-grid"><section className="preferences-card"><h2>Personalization <SlidersHorizontal size={17} /></h2>
      <div className="preference-row"><div><strong>Personalized ordering</strong><p>Use local interaction history for For You ordering. Live headlines without matching history keep provider order.</p></div><button role="switch" aria-checked={preferences.personalized} className={`switch ${preferences.personalized ? 'on' : ''}`} onClick={() => updatePreferences({ personalized: !preferences.personalized })}><span /></button></div>
      <div className="preference-row"><div><strong>Topic spread</strong><p>For You only. Headlines keep their provider order; this changes no model features or scores.</p></div><select aria-label="Topic spread" value={preferences.diversity || 'focused'} onChange={(event) => updatePreferences({ diversity: event.target.value as Preferences['diversity'] })}><option value="focused">Focused</option><option value="balanced">Balanced</option><option value="broad">Broaden topics</option></select></div>
      <div className="preference-row"><div><strong>Reader profile</strong><p>{profileId.startsWith('account-') ? 'Your signed-in reader profile.' : 'Choose your available reader profile.'}</p></div><select value={profileId} onChange={(event) => setProfileId(event.target.value)}>{profiles.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></div>
      <div className="topic-preferences"><strong>Topic preferences</strong><p>For You gives selected and followed topics a small local ranking boost. This explicit preference is separate from model training and offline MIND results.</p><div className="topic-chips">{categories.slice(1).map((topic) => <button key={topic} className={preferences.topics.includes(topic) ? 'selected' : ''} aria-pressed={preferences.topics.includes(topic)} onClick={() => { const topics = preferences.topics.includes(topic) ? preferences.topics.filter((item) => item !== topic) : [...preferences.topics, topic]; updatePreferences({ topics }) }}>{capitalize(topic)}</button>)}</div></div>
      <p className="profile-description">Current profile: {profile?.description || 'Demo profile'}.</p>
    </section><section className="preferences-card"><h2>Privacy & local activity <ShieldCheck size={18} /></h2>
      <div className="mute-controls"><label><strong>Muted publisher names or domains</strong><span>Up to 8 entries. Names match the full source label; domains match that host and subdomains.</span><input aria-label="Muted publisher names or domains" value={(preferences.mutedPublishers || []).join(', ')} onChange={(event) => updatePreferences({ mutedPublishers: parsePreferenceList(event.target.value) })} placeholder="Separate entries with commas" /></label>
        <label><strong>Muted title phrases</strong><span>Up to 8 case-insensitive phrase matches in headline titles.</span><input aria-label="Muted title phrases" value={(preferences.mutedKeywords || []).join(', ')} onChange={(event) => updatePreferences({ mutedKeywords: parsePreferenceList(event.target.value) })} placeholder="Example: election, match result" /></label>
        <p>Mute settings stay in this browser and are sent to your local NewsRank API when loading headlines.</p></div>
      <div className="activity-row"><div><strong>Preview history</strong><p>{historyCount} entries, including demo seeds if present.</p></div><button className="button secondary" onClick={() => { if (window.confirm('Clear this profile’s interactions, save/hide feedback, and viewport exposure records? This cannot be undone.')) onClearHistory() }}>Clear history</button></div>
      <div className="activity-row"><div><strong>Hidden stories</strong><p>{hiddenCount} hidden in this browser for this profile.</p></div><button className="button secondary" onClick={onRestoreHidden} disabled={!hiddenCount}>Restore</button></div>
      <div className="activity-row"><div><strong>Saved stories</strong><p>{savedCount} saved in this browser.</p></div><button className="button secondary" onClick={onClearSaved} disabled={!savedCount}>Clear saved</button></div>
      {notice && <div className="notice-box" role="status">{notice}</div>}
      <p className="local-footnote">Saved stories and preferences use browser storage. {profileId.startsWith('account-') ? 'Cross-device sync is not available yet.' : 'Guest history is separate from signed-in accounts.'}</p>
    </section></div>
    <section className="preferences-card portability-card"><h2>Backup this browser’s Reader data <Database size={17} /></h2><p>Export or import saved stories, hidden IDs, preferences, followed topics, and saved searches for the selected profile. Server interaction history and credentials are excluded.</p>
      <div className="portability-actions"><button className="button secondary" onClick={onExportLocalData}>Export JSON</button><label>Import mode<select aria-label="Import mode" value={importMode} onChange={(event) => setImportMode(event.target.value as 'merge' | 'replace')}><option value="merge">Merge</option><option value="replace">Replace</option></select></label><button className="button secondary" onClick={() => importRef.current?.click()}>Choose JSON file</button><input ref={importRef} className="sr-only" type="file" accept="application/json,.json" aria-label="Choose Reader data export" onChange={(event) => { const file = event.target.files?.[0]; if (file) onImportLocalData(file, importMode); event.target.value = '' }} /></div>
    </section>
    <button className="button primary back-button" onClick={onBack}>Back to my feed <ArrowRight size={16} /></button>
    <ReaderFooter openStudio={openStudio} />
  </main>
}

function ReaderFooter({ openStudio }: { openStudio?: () => void }) {
  return <footer className="reader-footer"><span>NewsRank · Personalized reading, transparently.</span><span>Publisher headlines · Not independent fact-checking · {openStudio && <button onClick={openStudio}>Model Studio <ArrowRight size={14} /></button>}</span></footer>
}

function StateCard({ title, message, action, onAction, loading, error }: { title: string; message: string; action?: string; onAction?: () => void; loading?: boolean; error?: boolean }) {
  return <div className={`state-card${error ? ' is-error' : ''}`} role={error ? 'alert' : loading ? 'status' : undefined}>{loading && <LoaderCircle size={19} className="spin" />}<div><strong>{title}</strong><p>{message}</p>{action && <button className="rail-link" onClick={onAction}>{action} <ArrowRight size={14} /></button>}</div></div>
}

function ModelStudio({ page, setPage, menuOpen, setMenuOpen, onOpenReader, onRefresh, onRefreshFeed, refreshing, headingRef, feed, results, resultsStatus, health, healthStatus, readiness, readinessStatus, metrics, metricsStatus, loadTest, sourceHealth, collectionStatus, engagement, manualReviews, setManualReviews, onExportManualReviews, onClearManualReviews, liveReviews, setLiveReviews, onExportLiveReviews, onClearLiveReviews }: {
  page: StudioPage; setPage: (page: StudioPage) => void; menuOpen: boolean; setMenuOpen: (open: boolean) => void
  onOpenReader: () => void; onRefresh: () => void; onRefreshFeed: () => void; refreshing: boolean; headingRef: RefObject<HTMLHeadingElement>
  feed: Feed | null; results: Results | null; resultsStatus: LoadStatus; health: Health | null; healthStatus: LoadStatus
  readiness: Readiness | null; readinessStatus: LoadStatus
  metrics: Metrics | null; metricsStatus: LoadStatus; loadTest: LoadTest | null; sourceHealth: SourceHealth | null; collectionStatus: CollectionStatus | null; engagement: Engagement | null
  manualReviews: SearchReview[]; setManualReviews: Dispatch<SetStateAction<SearchReview[]>>
  onExportManualReviews: () => void; onClearManualReviews: () => void
  liveReviews: LiveReview[]; setLiveReviews: Dispatch<SetStateAction<LiveReview[]>>
  onExportLiveReviews: () => void; onClearLiveReviews: () => void
}) {
  const title = navItems.find((item) => item.id === page)?.label || 'Overview'
  const source = sourceName(feed?.source_mode)
  const modelState = healthStatus === 'error' ? 'Unavailable' : healthStatus === 'loading' ? 'Checking' : health?.model_loaded ? 'Loaded · demo only' : 'Not loaded'
  const reportState = resultsStatus === 'error' ? 'Unavailable' : results?.available ? 'Attached' : resultsStatus === 'loading' ? 'Checking' : 'Not attached'
  const apiState = readinessStatus === 'error' ? 'Unavailable' : readinessStatus === 'loading' ? 'Checking' : readiness?.status === 'ready' ? 'Ready' : 'Not ready'
  return <div className="studio-app">
    <PrototypeNote>LOCAL NEWS DEMO · Evidence shown only when supplied by the connected NewsRank API</PrototypeNote>
    <div className="studio-shell">
      {menuOpen && <button className="studio-backdrop" aria-label="Close Studio navigation" onClick={() => setMenuOpen(false)} />}
      <aside className={`studio-rail${menuOpen ? ' open' : ''}`}>
        <a href="#studio" className="brand studio-brand" onClick={(event) => event.preventDefault()}><span className="brand-mark">N</span><span>NewsRank<span className="brand-period">.</span></span></a><div className="studio-brand-caption">MODEL STUDIO</div>
        <div className="studio-nav-caption">WORKSPACE</div><nav aria-label="Model Studio navigation">{navItems.map(({ id, label, icon: Icon }) => <button key={id} className={page === id ? 'active' : ''} aria-current={page === id ? 'page' : undefined} onClick={() => setPage(id)}><Icon size={17} /><span>{label}</span></button>)}</nav>
        <div className="studio-product"><div className="studio-nav-caption">PRODUCT</div><button onClick={onOpenReader}><BookOpen size={16} /><span>Open Reader</span></button></div>
        <div className="rail-note"><span>● Local evidence view</span><p>Evaluation and serving evidence are never invented.</p></div>
      </aside>
      <div className="studio-main"><header className="studio-topbar"><button className="button icon-control studio-menu-button" aria-label="Open Studio navigation" onClick={() => setMenuOpen(!menuOpen)}><Menu size={19} /></button><div className="studio-crumb"><span>Model Studio</span><ChevronRight size={16} /><strong>{title}</strong></div><span className="prototype-pill">Local</span><button className="button secondary reader-return" aria-label="Reader" onClick={onOpenReader}><BookOpen size={15} /><span>Reader</span><ExternalLink size={14} /></button></header>
        <main className="studio-content" id="studio">
          <div className="studio-page-head"><div><div className="eyebrow">{studioEyebrow(page)}</div><h1 ref={headingRef} tabIndex={-1}>{studioTitle(page)}</h1><p>{studioDescription(page)}</p></div>
            {page === 'overview' && <button className="button secondary" onClick={() => setPage('evaluations')}><BarChart3 size={15} />View evaluations</button>}
            {page === 'sources' && <button className="button secondary" onClick={onRefreshFeed} disabled={refreshing}><RefreshCw size={15} />Check status</button>}
            {page === 'serving' && <span className="prototype-pill">Connected local API</span>}
          </div>
          {page === 'overview' && <OverviewScreen feed={feed} source={source} modelState={modelState} reportState={reportState} apiState={apiState} metrics={metrics} metricsStatus={metricsStatus} results={results} loadTest={loadTest} engagement={engagement} onInspect={() => setPage('ranking')} />}
          {page === 'ranking' && <RankingScreen feed={feed} />}
          {page === 'evaluations' && <EvaluationScreen feed={feed} results={results} status={resultsStatus} manualReviews={manualReviews} setManualReviews={setManualReviews} onExportManualReviews={onExportManualReviews} onClearManualReviews={onClearManualReviews} liveReviews={liveReviews} setLiveReviews={setLiveReviews} onExportLiveReviews={onExportLiveReviews} onClearLiveReviews={onClearLiveReviews} />}
          {page === 'sources' && <SourcesScreen feed={feed} refreshing={refreshing} sourceHealth={sourceHealth} collectionStatus={collectionStatus} />}
          {page === 'serving' && <ServingScreen feed={feed} health={health} healthStatus={healthStatus} readiness={readiness} apiState={apiState} modelState={modelState} metrics={metrics} metricsStatus={metricsStatus} loadTest={loadTest} onRefresh={onRefresh} refreshing={refreshing} />}
        </main>
      </div>
    </div>
  </div>
}

function OverviewScreen({ feed, source, modelState, reportState, apiState, metrics, metricsStatus, results, loadTest, engagement, onInspect }: {
  feed: Feed | null; source: string; modelState: string; reportState: string; apiState: string; metrics: Metrics | null; metricsStatus: LoadStatus; results: Results | null; loadTest: LoadTest | null; engagement: Engagement | null; onInspect: () => void
}) {
  const searchEngagement = engagement?.surfaces?.search
  return <>
    <EvidenceBanner><strong>Evidence boundary.</strong> No local evaluation artifact is attached unless the API reports measured results. Live headlines use provider order or a qualified content heuristic; the learned ranker is not enabled for them.</EvidenceBanner>
    <section className="studio-stat-grid">
      <StatCard label="Reader serving" value={feed?.ranking_mode === 'provider_order' ? 'Provider order' : 'Heuristic'} detail={feed ? `Current response · ${source}` : 'Current feed not loaded'} icon={Layers} />
      <StatCard label="Learned live ranker" value="Not enabled" detail={feed?.ranking_fallback_reason === 'live_domain_qualification_required' ? 'Domain qualification required' : feed?.ranking_fallback_reason?.replace(/_/g, ' ') || 'Live-domain qualification is required'} icon={Cpu} />
      <StatCard label="Offline evaluation" value={results?.available ? 'Results attached' : reportState} detail={results?.dataset || results?.message || 'Local MIND output not attached'} icon={BarChart3} />
      <StatCard label="Deployment" value="Local demo" detail="The app runs on this development machine" icon={ShieldCheck} />
    </section>
    <div className="studio-two-col studio-main-panels"><section className="studio-card"><PanelTitle title="Recommendation flow" subtitle="Current local architecture · modular monolith" />
      <div className="flow-row"><FlowStep title="Providers" detail="Permitted metadata" /><FlowStep title="Reader events" detail="Impressions + actions" /><FlowStep title="Research data" detail="Isolated MIND replay" /></div><div className="flow-down">↓</div>
      <div className="flow-row"><FlowStep title="Catalog" detail="Normalize + serve" /><FlowStep title="Profile signals" detail="Point-in-time history" /><FlowStep title="Validated artifact" detail="Version + scope" /></div><div className="flow-down">↓</div>
      <FlowStep className="flow-wide" title="Candidate ordering → recommendation" detail="Heuristic for live headlines; learned model requires qualification" /><div className="flow-down">↓</div>
      <div className="flow-row"><FlowStep title="Personalized feed" detail="Reason codes" /><FlowStep title="Exposure log" detail="Versioned decisions" /><FlowStep title="Observability" detail="Metrics + fallbacks" /></div>
    </section><section className="studio-card"><PanelTitle title="Release gates" subtitle="Evidence needed before changing live ranking" />
      <Gate title="Reproduce offline baseline" detail={results?.available ? 'A measured report is attached locally.' : 'Run the licensed MIND-small replay and save its report.'} state={results?.available ? 'Ready' : 'Owner action'} />
      <Gate title="Fix feature parity" detail="Align title-only, time-aware features before learned serving." state="Required" />
      <Gate title="Durable interaction logging" detail="Separate impressions, preview opens and publisher clicks." state="Implemented" />
      <Gate title="Qualify live ranking" detail="Compare on the live domain before enabling model inference." state="Required" />
      <button className="rail-link" onClick={onInspect}>Inspect ranking <ArrowRight size={15} /></button>
    </section></div>
    <div className="studio-two-col lower-panels"><section className="studio-card"><PanelTitle title="Current data modes" subtitle="Keep live and research evidence separate" />
      <KeyValue label="Reader feed" value={source} /><KeyValue label="Current ranker" value={feed?.ranking_mode || 'Not reported'} /><KeyValue label="Live learned model" value="Disabled pending qualification" /><KeyValue label="Offline dataset" value={results?.dataset || 'MIND-small · not attached'} />
    </section><section className="studio-card"><PanelTitle title="Local load test" subtitle="Values appear only after scripts/load_test.py has been run" />{loadTest?.available ? <><div className="metric-grid four"><Metric label="p50" value={formatMilliseconds(loadTest.p50_latency_ms)} /><Metric label="p95" value={formatMilliseconds(loadTest.p95_latency_ms)} /><Metric label="Throughput" value={loadTest.request_rate_per_second == null ? '—' : `${loadTest.request_rate_per_second.toFixed(2)} req/s`} /><Metric label="Error rate" value={loadTest.error_rate == null ? '—' : `${(loadTest.error_rate * 100).toFixed(2)}%`} /></div><p className="footnote">{loadTest.requests} requests · concurrency {loadTest.concurrency} · {loadTest.measurement || 'local run'}</p></> : <p className="footnote">{loadTest?.message || 'No local load-test report is attached.'}</p>}{metricsStatus === 'ready' && <p className="footnote">Current API process: {metrics?.requests ?? 0} request samples · p95 {formatMilliseconds(metrics?.p95_ms)}.</p>}</section></div>
    {engagement && <>
      <section className="studio-card lower-panels"><PanelTitle title="Recommendation feed funnel" subtitle="For You and Headlines only; Search engagement is separate" />
        <div className="metric-grid four"><Metric label="Served items" value={`${engagement.served_items}`} /><Metric label="Viewport exposures" value={`${engagement.viewport_exposures}`} /><Metric label="Previewed items" value={`${engagement.previewed_items}`} /><Metric label="Publisher-clicked items" value={`${engagement.publisher_clicked_items}`} /></div>
        <p className="evidence-caption">{engagement.note} These local demo counts are descriptive and do not establish reader behavior.</p>
        {engagement.position_funnel.length > 0 && <div className="data-table-wrap"><table><thead><tr><th>Position</th><th>Served</th><th>Exposed</th><th>Previewed</th><th>Publisher clicked</th></tr></thead><tbody>{engagement.position_funnel.map((row) => <tr key={row.position}><td>{row.position}</td><td>{row.served}</td><td>{row.exposed}</td><td>{row.previewed}</td><td>{row.publisher_clicked}</td></tr>)}</tbody></table></div>}
        {engagement.feedback_action_counts && <div className="feedback-signals"><h3>Recommendation save and hide actions</h3><div className="metric-grid four"><Metric label="Save" value={`${engagement.feedback_action_counts.save}`} /><Metric label="Unsave" value={`${engagement.feedback_action_counts.unsave}`} /><Metric label="Hide" value={`${engagement.feedback_action_counts.hide}`} /><Metric label="Unhide" value={`${engagement.feedback_action_counts.unhide}`} /></div><p className="evidence-caption">Action counts are signals, not current saved or hidden totals, and are excluded from ranking.</p></div>}
      </section>
      {searchEngagement && <section className="studio-card lower-panels"><PanelTitle title="Search activity" subtitle="Search impressions and actions are reported separately from recommendation performance" />
        <div className="metric-grid four"><Metric label="Search impressions" value={`${searchEngagement.served_items}`} /><Metric label="Viewport exposures" value={`${searchEngagement.viewport_exposures}`} /><Metric label="Previewed items" value={`${searchEngagement.previewed_items}`} /><Metric label="Publisher clicks" value={`${searchEngagement.publisher_clicked_items}`} /></div>
        <p className="evidence-caption">These descriptive local counts are not recommendation-quality metrics and do not establish that a story was read.</p>
        <div className="feedback-signals"><h3>Search save and hide actions</h3><div className="metric-grid four"><Metric label="Save" value={`${searchEngagement.feedback_action_counts.save}`} /><Metric label="Unsave" value={`${searchEngagement.feedback_action_counts.unsave}`} /><Metric label="Hide" value={`${searchEngagement.feedback_action_counts.hide}`} /><Metric label="Unhide" value={`${searchEngagement.feedback_action_counts.unhide}`} /></div></div>
      </section>}
    </>}
  </>
}

function RankingScreen({ feed }: { feed: Feed | null }) {
  if (!feed) return <StateCard title="Feed response not available" message="Open the Reader once to create a feed impression, then return to inspect its order." />
  return <><EvidenceBanner>Scores and feature values are diagnostics from this response’s ranking method. They are not causal explanations, calibrated probabilities, or evidence of improved reader outcomes.</EvidenceBanner>
    <section className="studio-card trace-controls"><label>Reader profile<strong>{feed.profile_id}</strong></label><label>Candidate pool<strong>{feed.source_mode === 'demo' ? 'Original sample catalog' : `${feed.articles.length} current headlines`}</strong></label><label>Serving mode<strong>{feed.ranking_mode || 'Not reported'}</strong></label></section>
    <section className="studio-stat-grid"><StatCard label="Stories shown" value={`${feed.articles.length}`} detail="Ordered in this response" icon={Database} /><StatCard label="History entries" value={`${feed.history_count}`} detail="Local profile interactions, including seeds" icon={Clock3} /><StatCard label="Source mode" value={sourceName(feed.source_mode)} detail={feed.source_message} icon={Activity} /><StatCard label="Learned model" value="Not used on live feed" detail={feed.ranking_fallback_reason || 'No live inference claim is made'} icon={Cpu} /></section>
    <div className="studio-two-col"><section className="studio-card"><PanelTitle title="Ranked output" subtitle="Values returned with this feed response" /><div className="data-table-wrap"><table><thead><tr><th>Story</th><th>Position</th><th>Score</th><th>Recent popularity</th><th>Content similarity</th><th>Category interest</th><th>Topic boost</th><th>Ordering reason</th></tr></thead><tbody>{feed.articles.map((story, index) => <tr key={story.id}><td><strong>{story.title}</strong><small>{capitalize(story.category)}</small></td><td>{index + 1}</td><td>{formatMetric(story.ranking_score)}</td><td>{formatMetric(story.ranking_features?.recent_popularity)}</td><td>{formatMetric(story.ranking_features?.content_similarity)}</td><td>{formatMetric(story.ranking_features?.category_interest)}</td><td>{formatMetric(story.ranking_preference_boost)}</td><td><span className="table-badge">{story.reason || 'Provider order'}</span></td></tr>)}</tbody></table></div></section>
      <section className="studio-card"><PanelTitle title="Decision context" subtitle="Fields from this feed impression" /><KeyValue label="Impression ID" value={feed.impression_id} /><KeyValue label="Source mode" value={feed.source_mode} /><KeyValue label="Profile" value={feed.profile_id} /><KeyValue label="Feature version" value={feed.feature_contract_version || 'Not reported'} /><KeyValue label="Selected topic preferences" value={feed.preferred_topics?.join(', ') || 'None'} /><KeyValue label="Topic boost" value={formatMetric(feed.topic_preference_boost)} /><KeyValue label="Fallback reason" value={feed.ranking_fallback_reason || 'None reported'} /><p className="evidence-caption">Provider-ordered responses have no numeric ranking score. Topic preference boosts are explicit UI choices, separate from the learned feature contract.</p></section></div>
  </>
}

function ManualEvaluationWorkspace({ reviews, setReviews, onExport, onClear }: {
  reviews: SearchReview[]; setReviews: Dispatch<SetStateAction<SearchReview[]>>; onExport: () => void; onClear: () => void
}) {
  const [activeReviewId, setActiveReviewId] = useState(reviews[0]?.id || '')
  const review = reviews.find((item) => item.id === activeReviewId) || reviews[0]
  const summary = searchReviewSummary(reviews)
  const stories = new Map((review?.stories || []).map((story) => [story.id, story]))
  useEffect(() => {
    if (!reviews.some((item) => item.id === activeReviewId)) setActiveReviewId(reviews[0]?.id || '')
  }, [reviews, activeReviewId])

  return <section className="studio-card manual-review-workspace" data-testid="manual-review-workspace">
    <PanelTitle title="Human review of live news" subtitle="Small local judgments, kept separate from the offline MIND results" />
    <p className="review-local-note">Search text and your labels stay in this browser after you choose <strong>Review results</strong>. They are not sent to the API, included in the Reader backup, or used to change ranking.</p>
    <div className="manual-review-toolbar">
      <label>Search snapshot<select aria-label="Search review snapshot" value={review?.id || ''} onChange={(event) => setActiveReviewId(event.target.value)} disabled={!reviews.length}>
        {!reviews.length && <option value="">No snapshots captured</option>}
        {reviews.map((item) => <option key={item.id} value={item.id}>{item.query} · {item.provider} · {formatDateTime(item.captured_at)}</option>)}
      </select></label>
      <div><button className="button secondary" onClick={onExport} disabled={!reviews.length}><Database size={14} />Export review data</button><button className="button text-action" onClick={onClear} disabled={!reviews.length}>Clear review data</button></div>
    </div>
    <div className="review-metrics-grid">
      <Metric label="Complete Search queries" value={`${summary.completeSearches}/${reviews.length}`} />
      <Metric label="Macro P@10" value={summary.precisionAt10 == null ? '—' : formatPercent(summary.precisionAt10)} />
      <Metric label="Macro nDCG@10" value={summary.ndcgAt10 == null ? '—' : formatMetric(summary.ndcgAt10)} />
      <Metric label="Related suggestion precision" value={summary.suggestionPrecision == null ? '—' : formatPercent(summary.suggestionPrecision)} />
    </div>
    <p className="evidence-caption">Search metrics include only fully labeled top-10 results. Precision divides by 10; missing result slots count as nonrelevant. nDCG excludes queries with no relevant labels. A single reviewer’s small sample is exploratory, not a benchmark.</p>
    {!review ? <StateCard title="No Search snapshot to review" message="Run a query in Reader Search, then choose Review results. The query is saved locally only after that action." /> : <>
      <div className="review-run-summary"><strong>{review.query}</strong><span>{review.provider} · {review.country || 'Global'} · Past {review.timespan === '7d' ? '7 days' : '24 hours'} · captured {formatDateTime(review.captured_at)}</span></div>
      <div className="review-section-heading"><div><h3>Search relevance</h3><p>Rate the first ten results for this query’s intent.</p></div><span>{review.stories.slice(0, 10).filter((story) => story.relevance !== null).length}/{Math.min(10, review.stories.length)} labeled</span></div>
      {!review.stories.length ? <p className="footnote">This search returned no stories to judge.</p> : <div className="review-story-list">{review.stories.slice(0, 10).map((story) => <article className="review-story" key={story.id}>
        <span className="review-rank">{story.rank}</span><div className="review-story-copy"><span>{story.source_name}</span><strong>{story.title}</strong></div>
        <div className="review-choice-group" role="group" aria-label={`Relevance for result ${story.rank}`}>
          {([['0', 'Unrelated', 0], ['1', 'Partial', 1], ['2', 'Direct', 2]] as const).map(([score, label, value]) => <button key={score} aria-pressed={story.relevance === value} className={story.relevance === value ? 'selected' : ''} onClick={() => setReviews((current) => updateSearchReviewStory(current, review.id, story.id, value as RelevanceLabel))}>{score} · {label}</button>)}
        </div>
      </article>)}</div>}

      <div className="review-section-heading"><div><h3>Related coverage pairs</h3><p>Judge whether each pair concerns the same specific event.</p></div></div>
      <p className="evidence-caption">All suggested pairs in this snapshot are included, plus up to five randomly sampled pairs the matcher did not suggest. Unclear labels are shown separately. The unsuggested sample is exploratory, so NewsRank does not report recall.</p>
      {!review.pairs.length ? <p className="footnote">No candidate pairs are available in this Search snapshot.</p> : <div className="review-pair-list">{review.pairs.map((pair) => {
        const left = stories.get(pair.left_id)
        const right = stories.get(pair.right_id)
        if (!left || !right) return null
        return <article className="review-pair" key={pair.id}>
          <div className="review-pair-label"><span className={pair.suggested ? 'suggested' : 'sampled'}>{pair.suggested ? 'Suggested match' : 'Unmatched sample'}</span><span>{left.source_name} · #{left.rank} — {right.source_name} · #{right.rank}</span></div>
          <div className="review-pair-headlines"><strong>{left.title}</strong><strong>{right.title}</strong></div>
          <div className="review-choice-group" role="group" aria-label="Same event judgment">
            {([['same_event', 'Same event'], ['different_event', 'Different event'], ['unclear', 'Unclear']] as const).map(([value, label]) => <button key={value} aria-pressed={pair.judgment === value} className={pair.judgment === value ? 'selected' : ''} onClick={() => setReviews((current) => updateSearchReviewPair(current, review.id, pair.id, value as EventLabel))}>{label}</button>)}
          </div>
        </article>
      })}</div>}
      <p className="evidence-caption">Suggested pairs judged unclear: {summary.unclearSuggestions}. Same-event cases in sampled unmatched pairs: {summary.sampledMisses}/{summary.sampledUnmatchedPairs || 0} labeled. These labels assess event matching only; they do not establish factual accuracy or corroboration.</p>
    </>}
  </section>
}

function LiveRecommendationReview({ feed, reviews, setReviews, onExport, onClear }: {
  feed: Feed | null; reviews: LiveReview[]; setReviews: Dispatch<SetStateAction<LiveReview[]>>
  onExport: () => void; onClear: () => void
}) {
  const [interest, setInterest] = useState<LiveInterest>('world')
  const [activeId, setActiveId] = useState(reviews[0]?.id || '')
  const review = reviews.find((item) => item.id === activeId) || reviews[0]
  const liveFeedAvailable = !!feed && ['live', 'live_cached'].includes(feed.source_mode) && feed.articles.length > 0

  useEffect(() => {
    if (!reviews.some((item) => item.id === activeId)) setActiveId(reviews[0]?.id || '')
  }, [reviews, activeId])

  function capture() {
    if (!feed || !liveFeedAvailable) return
    try {
      const snapshot = createLiveReview({ source_mode: feed.source_mode, articles: feed.articles }, interest)
      setReviews((current) => [snapshot, ...current].slice(0, MAX_LIVE_REVIEWS))
      setActiveId(snapshot.id)
    } catch { /* The current feed may contain no usable headlines. */ }
  }

  return <section className="studio-card manual-review-workspace" data-testid="live-recommendation-review">
    <PanelTitle title="Blinded reader relevance review" subtitle="Rate a small shuffled sample of current headlines for a chosen interest" />
    <p className="review-local-note">Headlines are shuffled and the source ranking and original positions are hidden in this review. Your labels stay in this browser; they are separate from clicks and never change the feed. This reviews the active feed only; it does not compare two ranking models.</p>
    <div className="manual-review-toolbar">
      <label>Reader interest<select aria-label="Reader interest" value={interest} onChange={(event) => setInterest(event.target.value as LiveInterest)}>
        {Object.entries(LIVE_INTERESTS).map(([key, prompt]) => <option key={key} value={key}>{capitalize(key)} · {prompt}</option>)}
      </select></label>
      <div><button className="button secondary" onClick={capture} disabled={!liveFeedAvailable}>Create shuffled review</button>
        <button className="button secondary" onClick={onExport} disabled={!reviews.length}><Database size={14} />Export judgments</button>
        <button className="button text-action" onClick={onClear} disabled={!reviews.length}>Clear review data</button></div>
    </div>
    {!liveFeedAvailable && <p className="evidence-caption">Open a current live or cached headline feed first. Sample demo stories are not included in this relevance review.</p>}
    {!!reviews.length && <label className="review-snapshot-select">Review snapshot<select aria-label="Live review snapshot" value={review?.id || ''} onChange={(event) => setActiveId(event.target.value)}>
      {reviews.map((item) => <option key={item.id} value={item.id}>{capitalize(item.interest)} · {formatDateTime(item.captured_at)}</option>)}
    </select></label>}
    {!review ? <StateCard title="No live review captured" message="Choose a reader interest and create a review from the current live feed. Judgments are never filled in automatically." /> : <>
      <div className="review-section-heading"><div><h3>{capitalize(review.interest)} reader interest</h3><p>{LIVE_INTERESTS[review.interest]}</p></div><span>{review.candidates.filter((item) => item.relevance !== null).length}/{review.candidates.length} labeled</span></div>
      <div className="review-story-list">{review.candidates.map((candidate, index) => <article className="review-story" data-testid="live-review-candidate" key={candidate.token}>
        <span className="review-rank">{index + 1}</span><div className="review-story-copy"><span>Shuffled candidate</span><strong>{candidate.title}</strong></div>
        <div className="review-choice-group" role="group" aria-label={`Interest relevance for candidate ${index + 1}`}>
          {([['0', 'Unrelated', 0], ['1', 'Partial', 1], ['2', 'Direct', 2]] as const).map(([score, label, value]) => <button key={score} aria-pressed={candidate.relevance === value} className={candidate.relevance === value ? 'selected' : ''} onClick={() => setReviews((current) => current.map((item) => item.id === review.id ? labelLiveCandidate(item, candidate.token, value as LiveLabel) : item))}>{score} · {label}</button>)}
        </div>
      </article>)}</div>
      <p className="evidence-caption">Review created {formatDateTime(review.captured_at)}. Candidate labels are exploratory judgments from the person using this browser. Exported files include the hidden position mapping for later offline analysis.</p>
    </>}
  </section>
}

function EvaluationScreen({ feed, results, status, manualReviews, setManualReviews, onExportManualReviews, onClearManualReviews, liveReviews, setLiveReviews, onExportLiveReviews, onClearLiveReviews }: {
  feed: Feed | null; results: Results | null; status: LoadStatus; manualReviews: SearchReview[]; setManualReviews: Dispatch<SetStateAction<SearchReview[]>>
  onExportManualReviews: () => void; onClearManualReviews: () => void
  liveReviews: LiveReview[]; setLiveReviews: Dispatch<SetStateAction<LiveReview[]>>
  onExportLiveReviews: () => void; onClearLiveReviews: () => void
}) {
  const metric = (name: string, key: 'auc' | 'mrr' | 'ndcg_at_5' | 'ndcg_at_10') => results?.models?.[name]?.[key]
  const deltaPopularity = (name: string, key: 'ndcg_at_10') => name === 'recent_popularity' ? (metric(name, key) == null ? null : 0) : results?.delta_vs_recent_popularity?.[name]?.[key]
  const deltaHeuristic = (name: string, key: 'ndcg_at_10') => name === 'hybrid_heuristic' ? (metric(name, key) == null ? null : 0) : results?.delta_vs_hybrid_heuristic?.[name]?.[key]
  const comparisonModels = [
    ['random_order', 'Random order', 'Seeded sanity check', 'Sanity check'],
    ['recent_popularity', 'Most Popular', 'Clicks from the prior 24 hours', 'Baseline'],
    ['tfidf_similarity', 'TF-IDF similarity', 'Past-only title similarity', 'Baseline'],
    ['hybrid_heuristic', 'Hybrid heuristic', 'Fixed popularity, text, and category weights', 'Heuristic'],
    ['logistic_regression', 'Logistic Regression', 'Pointwise click classifier', 'Learned baseline'],
    ['lightgbm_classifier', 'LightGBM Classifier', 'Pointwise boosted click classifier', 'Learned baseline'],
    ['lightgbm_lambdarank', 'LightGBM LambdaRank', 'Pairwise learning-to-rank objective', 'Learned ranker'],
    ['lightgbm_rank_xendcg', 'LightGBM RankXENDCG', 'Listwise ranking objective', 'Objective comparison'],
    ['xgboost_lambdamart', 'XGBoost LambdaMART', 'Second-library ranking comparison', 'Library comparison'],
  ] as const
  const available = status === 'ready' && results?.available
  const retrieval = results?.retrieval
  const eligible = retrieval?.eligible_clicked_items
  const clicked = retrieval?.clicked_items
  const slices = results?.simulations
  return <><ManualEvaluationWorkspace reviews={manualReviews} setReviews={setManualReviews} onExport={onExportManualReviews} onClear={onClearManualReviews} />
    <LiveRecommendationReview feed={feed} reviews={liveReviews} setReviews={setLiveReviews} onExport={onExportLiveReviews} onClear={onClearLiveReviews} />
    <ResearchEvidence api={API} />
    <EvidenceBanner>{status === 'error' ? 'The evaluation endpoint could not be reached, so the local report state is unknown.' : available ? 'Values below are read from the local evaluation report.' : 'No measured MIND evaluation file is attached. Blank cells mean unmeasured or unavailable, not zero performance.'} Offline replay does not establish causal online lift.</EvidenceBanner>
    <section className="studio-stat-grid"><StatCard label="Dataset" value={results?.dataset || 'MIND-small'} detail="Research scope · user accepts the dataset license" icon={Database} /><StatCard label="nDCG@10" value={available ? formatMetric(metric('lightgbm_lambdarank', 'ndcg_at_10')) : '—'} detail={available ? 'Measured LightGBM LambdaRank' : 'No measured report attached'} icon={BarChart3} /><StatCard label="MRR" value={available ? formatMetric(metric('lightgbm_lambdarank', 'mrr')) : '—'} detail={available ? `${results?.holdout_impressions?.toLocaleString() || '—'} holdout impressions` : 'No measured report attached'} icon={Activity} /><StatCard label="Recall@100" value={available ? formatMetric(retrieval?.clicked_item_recall_at_100) : '—'} detail={available ? `${retrieval?.sampled_impressions ?? 0} sampled impressions · eligible clicks ${eligible ?? 0}/${clicked ?? 0} (${formatPercent(retrieval?.eligible_fraction)} eligible)` : 'No measured report attached'} icon={Eye} /></section>
    {status === 'loading' && <StateCard title="Checking for measured results" message="Reading the local evaluation report." loading />}{status === 'error' && <StateCard title="Evaluation unavailable" message="The results endpoint could not be reached." error />}
    <section className="studio-card"><PanelTitle title="Model comparison" subtitle="Chronological train and validation · MIND-small dev holdout" /><div className="data-table-wrap"><table><thead><tr><th>Method</th><th>Role</th><th>AUC</th><th>MRR</th><th>nDCG@5</th><th>nDCG@10</th><th>Δ vs popular</th><th>Δ vs heuristic</th></tr></thead><tbody>
      {comparisonModels.map(([name, label, detail, role]) => <ComparisonRow key={name} label={results?.model_labels?.[name] || label} detail={detail} role={role} auc={metric(name, 'auc')} mrr={metric(name, 'mrr')} ndcg5={metric(name, 'ndcg_at_5')} ndcg10={metric(name, 'ndcg_at_10')} deltaPopularity={deltaPopularity(name, 'ndcg_at_10')} deltaHeuristic={deltaHeuristic(name, 'ndcg_at_10')} />)}
    </tbody></table></div><p className="evidence-caption">{results?.message || `MIND-small dev holdout${results?.test_source ? ` · ${results.test_source}` : ''}. Metrics are conditional on logged candidates and do not show live-feed quality or causal lift.`}</p></section>
    {available && slices && <section className="studio-stat-grid lower-panels"><StatCard label="Zero-history simulation" value={formatMetric(slices.zero_history?.lightgbm_lambdarank?.ndcg_at_10)} detail={`${results?.holdout_impressions ?? 0} holdout impressions · MRR ${formatMetric(slices.zero_history?.lightgbm_lambdarank?.mrr)}`} icon={Activity} /><StatCard label="Short history (≤3)" value={formatMetric(slices.short_history_at_most_3?.lightgbm_lambdarank?.ndcg_at_10)} detail={`${slices.short_history_at_most_3?.impressions ?? 0} impressions · MRR ${formatMetric(slices.short_history_at_most_3?.lightgbm_lambdarank?.mrr)}`} icon={BarChart3} /><StatCard label="Clicked item unseen in training" value={formatMetric(slices.impressions_with_at_least_one_clicked_item_unseen_in_training?.lightgbm_lambdarank?.ndcg_at_10)} detail={`${slices.impressions_with_at_least_one_clicked_item_unseen_in_training?.impressions ?? 0} impressions · MRR ${formatMetric(slices.impressions_with_at_least_one_clicked_item_unseen_in_training?.lightgbm_lambdarank?.mrr)}`} icon={Eye} /></section>}
    <div className="studio-two-col lower-panels"><section className="studio-card"><PanelTitle title="Evaluation protocol" subtitle="Preserve point-in-time correctness" /><Gate title="Training and validation" detail="Chronological split with strict timestamp separation." state="Documented" /><Gate title="Candidate labels" detail="Replay only stories present in source impressions." state="Documented" /><Gate title="Uncertainty" detail="MIND-small dev is the final holdout; selecting from its scores makes the comparison exploratory." state="Required" /></section><section className="studio-card"><PanelTitle title="Reproduce locally" subtitle="After accepting the MIND license terms yourself" /><pre className="command-block">python scripts/run_model_comparison.py --help</pre><p className="footnote">The repository README contains the exact data preparation and evaluation commands. No dataset is included in Git.</p></section></div>
  </>
}

function SourcesScreen({ feed, refreshing, sourceHealth, collectionStatus }: { feed: Feed | null; refreshing: boolean; sourceHealth: SourceHealth | null; collectionStatus: CollectionStatus | null }) {
  const currentProviders = [...new Set((feed?.articles || []).map((item) => item.provider_name || item.source_name).filter(Boolean))] as string[]
  const latestChecks = sourceHealth?.providers || []
  return <><EvidenceBanner>{refreshing ? 'Checking connected providers now.' : 'Per-provider results and recent checks come from this running API process. Provider names are shown without keys or feed URLs.'}</EvidenceBanner>
    <section className="studio-stat-grid"><StatCard label="Current providers" value={`${currentProviders.length}`} detail={currentProviders.join(', ') || 'No publisher source in the current response'} icon={Database} /><StatCard label="Current feed mode" value={sourceName(feed?.source_mode)} detail={feed?.source_message || 'Feed not loaded'} icon={Activity} /><StatCard label="Current headlines" value={`${feed?.articles.length || 0}`} detail="Stories returned in the latest feed response" icon={Layers} /></section>
    <section className="studio-card"><PanelTitle title="Provider health" subtitle="Latest check, recent success rate, and timing" /><div className="data-table-wrap"><table><thead><tr><th>Provider</th><th>Configuration</th><th>Latest result</th><th>Category</th><th>Stories</th><th>Recent p50</th><th>Recent success</th><th>Checked</th></tr></thead><tbody>{latestChecks.map((provider) => <tr key={provider.provider}><td><strong>{provider.provider}</strong></td><td>{provider.configured ? 'Configured' : 'Not configured'}{provider.feed_count ? ` · ${provider.feed_count} feeds` : ''}</td><td><span className={`table-badge ${provider.status === 'ok' ? 'good' : provider.status === 'error' ? 'neutral' : ''}`}>{!provider.configured ? 'Not configured' : provider.status || 'Not checked'}{provider.error_type ? ` · ${provider.error_type}` : ''}</span></td><td>{provider.category || '—'}</td><td>{provider.article_count ?? '—'}</td><td>{provider.p50_latency_ms == null ? '—' : formatMilliseconds(provider.p50_latency_ms)}</td><td>{provider.success_rate == null ? '—' : formatPercent(provider.success_rate)} ({provider.checks})</td><td>{provider.checked_at ? formatDateTime(provider.checked_at) : '—'}</td></tr>)}</tbody></table></div><p className="evidence-caption">{sourceHealth?.history_scope || 'No provider status report is available.'} Error types are recorded without request URLs or credentials.</p></section>
    <CollectionCachePanel status={collectionStatus} />
    <section className="studio-card lower-panels"><PanelTitle title="Recent provider checks" subtitle="Source timestamps are publisher reported except GDELT, which records first-seen time" /><div className="data-table-wrap"><table><thead><tr><th>Provider</th><th>Category</th><th>Result</th><th>Articles</th><th>Newest timestamp</th><th>Latency</th><th>Error type</th></tr></thead><tbody>{(sourceHealth?.recent_checks || []).slice(0, 15).map((check, index) => <tr key={`${check.provider}-${check.checked_at}-${index}`}><td>{check.provider}</td><td>{check.category}</td><td>{check.status}</td><td>{check.article_count ?? 0}</td><td>{check.newest_story_at ? formatDateTime(check.newest_story_at) : '—'}</td><td>{formatMilliseconds(check.latency_ms)}</td><td>{check.error_type || '—'}</td></tr>)}</tbody></table></div><p className="evidence-caption">This recent-check list is in memory and clears when the local API restarts. It does not claim that sources independently verify one another.</p></section>
    <div className="studio-two-col lower-panels"><section className="studio-card"><PanelTitle title="Source handling" subtitle="Current project boundaries" /><KeyValue label="GDELT" value="No-key discovery; timestamps mean first seen" /><KeyValue label="FreeNewsApi.io" value="Optional backend key; article bodies discarded" /><KeyValue label="GNews / RSS" value="Optional backend sources" /><KeyValue label="Article rights" value="Publisher terms apply to headlines and images" /></section><section className="studio-card"><PanelTitle title="Current feed" subtitle="Most recent response" /><KeyValue label="Feed served" value={feed?.served_at ? formatDateTime(feed.served_at) : 'Not reported'} /><KeyValue label="Catalog storage" value="Configured SQLite or PostgreSQL database; provider checks are process-local" /><KeyValue label="Provider timestamp" value="Publisher reported except GDELT first-seen time" /></section></div>
  </>
}

function CollectionCachePanel({ status }: { status: CollectionStatus | null }) {
  const schedule = status?.schedule
  const scheduleText = !schedule ? 'Scheduling status is unavailable.' : schedule.enabled
    ? `Automatic collection runs every ${formatCollectionInterval(schedule.interval_seconds || 0)}.`
    : 'Automatic collection is disabled; the bounded collector can still be run manually.'
  return <section className="studio-card"><PanelTitle title="Scheduled GDELT cache" subtitle="Local collection metadata can serve as a global feed fallback when live sources fail" />
    <p className="evidence-caption">Fresh for {status?.fresh_for_hours ?? 24} hours · Retained for {status?.retention_days ?? 7} days. {scheduleText}</p>
    <div className="data-table-wrap"><table><thead><tr><th>Category</th><th>Cache state</th><th>Headlines</th><th>Last item collected</th><th>Last successful run</th></tr></thead><tbody>{(status?.categories || []).map((item) => <tr key={item.category}><td>{capitalize(item.category)}</td><td>{item.status === 'fresh' ? 'Fresh cache' : item.status === 'stale' ? 'Stale cache' : item.status === 'empty' ? 'No cache' : item.status}</td><td>{item.article_count}</td><td>{item.cached_at ? formatDateTime(item.cached_at) : '—'}</td><td>{item.last_success ? formatDateTime(item.last_success) : '—'}</td></tr>)}</tbody></table></div>
  </section>
}

function ServingScreen({ feed, health, healthStatus, readiness, apiState, modelState, metrics, metricsStatus, loadTest, onRefresh, refreshing }: {
  feed: Feed | null; health: Health | null; healthStatus: LoadStatus; readiness: Readiness | null; apiState: string; modelState: string
  metrics: Metrics | null; metricsStatus: LoadStatus; loadTest: LoadTest | null; onRefresh: () => void; refreshing: boolean
}) {
  const latency = metricsStatus === 'ready'
  return <><EvidenceBanner>The API reports local readiness and a process-local rolling latency summary. It does not expose production uptime or per-request latency traces.</EvidenceBanner>
    <section className="studio-stat-grid"><StatCard label="Storage readiness" value={apiState} detail={`${readiness?.database || 'Database'} · schema ${readiness?.schema_version ?? 'unknown'}`} icon={ShieldCheck} /><StatCard label="Loaded ranker" value={modelState} detail={health?.model?.reason || 'Artifact load does not enable live headline inference'} icon={Cpu} /><StatCard label="Serving fallback" value={feed?.ranking_mode || 'Not measured'} detail={feed?.ranking_fallback_reason || 'Current reader response mode'} icon={Layers} /><StatCard label="Current errors" value="—" detail="No rolling error counter is exposed" icon={Activity} /></section>
    <section className="studio-card"><PanelTitle title="Local load test" subtitle="Read from the ignored data/results/load_test.json artifact" />{loadTest?.available ? <><div className="metric-grid four"><Metric label="p50" value={formatMilliseconds(loadTest.p50_latency_ms)} /><Metric label="p95" value={formatMilliseconds(loadTest.p95_latency_ms)} /><Metric label="Throughput" value={loadTest.request_rate_per_second == null ? '—' : `${loadTest.request_rate_per_second.toFixed(2)} req/s`} /><Metric label="Error rate" value={loadTest.error_rate == null ? '—' : `${(loadTest.error_rate * 100).toFixed(2)}%`} /></div><p className="footnote">{loadTest.requests} requests · concurrency {loadTest.concurrency} · {loadTest.measurement || 'local run'}</p></> : <p className="footnote">{loadTest?.message || 'No local load-test report is attached.'}</p>}</section>
    <div className="studio-two-col lower-panels"><section className="studio-card"><PanelTitle title="Endpoint observability" subtitle="Readiness checks storage; health reports model artifacts" /><div className="data-table-wrap"><table><thead><tr><th>Endpoint</th><th>Purpose</th><th>Current state</th></tr></thead><tbody><tr><td><code>/api/feed</code></td><td>Reader headlines and impression</td><td>{feed ? 'Responded' : 'Not checked'}</td></tr><tr><td><code>/api/events</code></td><td>Profile interaction events</td><td>Implemented</td></tr><tr><td><code>/api/results</code></td><td>Offline evaluation report</td><td>Implemented</td></tr><tr><td><code>/api/health</code></td><td>Model artifact status</td><td>{healthStatus === 'ready' ? health?.model?.status || 'Not reported' : healthStatus}</td></tr><tr><td><code>/api/ready</code></td><td>Database and runtime configuration</td><td>{apiState}</td></tr></tbody></table></div></section><section className="studio-card"><PanelTitle title="Current latency samples" subtitle="Values returned by /api/metrics" badge="PROCESS LOCAL" />{latency ? <div className="metric-grid"><Metric label="Requests in buffer" value={`${metrics?.requests ?? 0}`} /><Metric label="p50" value={formatMilliseconds(metrics?.p50_ms)} /><Metric label="p95" value={formatMilliseconds(metrics?.p95_ms)} /></div> : <p className="footnote">{metricsStatus === 'error' ? 'Metrics endpoint unavailable.' : 'Checking local request samples…'}</p>}<button className="button secondary refresh-evidence" onClick={onRefresh} disabled={refreshing}><RefreshCw size={14} />Refresh evidence</button></section></div>
    <section className="studio-card lower-panels"><PanelTitle title="Reliability checklist" subtitle="Before a hosted release" /><Gate title="Validated readiness" detail="Verify loaded artifact and feature contract." state="Required" /><Gate title="Bounded provider refresh" detail="Keep external calls out of the request path." state="Required" /><Gate title="Fallback + error telemetry" detail="Tag endpoint, source mode and model version." state="Required" /><Gate title="Load and rollback tests" detail="Measure warm and cold paths and failure cases." state="Required" /></section>
  </>
}

function EvidenceBanner({ children }: { children: ReactNode }) { return <div className="evidence-banner"><Info size={17} /> <span>{children}</span></div> }
function PanelTitle({ title, subtitle, badge }: { title: string; subtitle: string; badge?: string }) { return <div className="panel-title"><div><h2>{title}</h2><p>{subtitle}</p></div>{badge && <span className="evidence-badge">{badge}</span>}</div> }
function StatCard({ label, value, detail, icon: Icon }: { label: string; value: string; detail: string; icon: typeof Activity }) { return <article className="studio-stat"><div><span>{label}</span><Icon size={17} /></div><strong>{value}</strong><p>{detail}</p></article> }
function FlowStep({ title, detail, className = '' }: { title: string; detail: string; className?: string }) { return <div className={`flow-step ${className}`}><strong>{title}</strong><span>{detail}</span></div> }
function Gate({ title, detail, state }: { title: string; detail: string; state: string }) { return <div className="gate"><Clock3 size={16} /><div><strong>{title}</strong><span>{detail}</span></div><em>{state}</em></div> }
function KeyValue({ label, value }: { label: string; value: string }) { return <div className="key-value"><span>{label}</span><strong>{value}</strong></div> }
function Metric({ label, value }: { label: string; value: string }) { return <div className="metric"><span>{label}</span><strong>{value}</strong></div> }
function ComparisonRow({ label, detail, role, auc, mrr, ndcg5, ndcg10, deltaPopularity, deltaHeuristic }: { label: string; detail: string; role: string; auc?: number | null; mrr?: number | null; ndcg5?: number | null; ndcg10?: number | null; deltaPopularity?: number | null; deltaHeuristic?: number | null }) { return <tr><td><strong>{label}</strong><small>{detail}</small></td><td>{role}</td><td>{formatMetric(auc)}</td><td>{formatMetric(mrr)}</td><td>{formatMetric(ndcg5)}</td><td>{formatMetric(ndcg10)}</td><td>{formatDelta(deltaPopularity)}</td><td>{formatDelta(deltaHeuristic)}</td></tr> }

function studioEyebrow(page: StudioPage) { return ({ overview: 'RECOMMENDATION WORKSPACE', ranking: 'RECOMMENDATION INTELLIGENCE', evaluations: 'MODEL QUALITY', sources: 'DATA ENGINEERING', serving: 'SYSTEM RELIABILITY' })[page] }
function studioTitle(page: StudioPage) { return ({ overview: 'Model overview', ranking: 'Ranking inspector', evaluations: 'Evaluation & review', sources: 'Data & sources', serving: 'Serving health' })[page] }
function studioDescription(page: StudioPage) { return ({ overview: 'Understand the recommendation stack, evidence and next release gates.', ranking: 'Inspect the stages and context behind a feed decision.', evaluations: 'Review live Search quality locally and compare offline MIND ranking results.', sources: 'Keep provider freshness, rights and data versions visible.', serving: 'Track actual readiness, fallback behavior and latency evidence.' })[page] }
function sourceName(mode?: Feed['source_mode']) { return ({ live: 'Live headlines', live_cached: 'Cached headlines', demo: 'Sample catalog', unavailable: 'Sources unavailable' } as Record<string, string>)[mode || 'unavailable'] }
function capitalize(value: string) { return value ? value[0].toUpperCase() + value.slice(1) : value }
function formatCollectionInterval(seconds: number) { return seconds % 3600 === 0 ? `${seconds / 3600} hours` : seconds % 60 === 0 ? `${seconds / 60} minutes` : `${seconds} seconds` }
function formatPublishedAt(value?: string, provider?: string) {
  const prefix = provider === 'GDELT' ? 'First seen' : 'Published'
  if (!value) return `${prefix} time unavailable`
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return `${prefix} time unavailable`
  const dateLabel = date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  return /[T ]\d{2}:\d{2}/.test(value)
    ? `${prefix} ${dateLabel}, ${date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}`
    : `${prefix} ${dateLabel} · time not provided`
}
function isPersonalizedReason(reason?: string) { return Boolean(reason && !reason.toLowerCase().includes('provider') && !reason.toLowerCase().includes('demo')) }
function formatDateTime(value?: string) { if (!value) return 'Date not available'; const date = new Date(value); return Number.isNaN(date.getTime()) ? 'Date not available' : date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) }
function eventLabel(value: string) { return value === 'publisher_click' ? 'Publisher link opened' : value === 'preview_open' || value === 'legacy_preview' ? 'Preview opened' : 'Demo seed interaction' }
function formatMetric(value?: number | null) { return value == null || !Number.isFinite(value) ? '—' : value.toFixed(3) }
function formatDelta(value?: number | null) { return value == null || !Number.isFinite(value) ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(3)}` }
function formatPercent(value?: number | null) { return value == null || !Number.isFinite(value) ? '—' : `${(value * 100).toFixed(1)}%` }
function formatMilliseconds(value?: number | null) { return value == null ? '—' : `${value.toFixed(2)} ms` }
async function fetchJson<T>(path: string): Promise<T> { const response = await fetch(`${API}${path}`, { credentials: API_CREDENTIALS }); if (!response.ok) throw new Error(`Request failed: ${path}`); return response.json() }
