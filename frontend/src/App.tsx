import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import {
  Activity, ArrowDownRight, ArrowRight, BarChart3, BookOpen,
  Bookmark, ChevronDown, ChevronRight, Clock3, Cpu, Database,
  ExternalLink, Eye, FlaskConical, Home, Info, Layers, LoaderCircle, Menu,
  RefreshCw, ShieldCheck, SlidersHorizontal, Sparkles, X,
} from 'lucide-react'

const API = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8001'
const categories = ['all', 'world', 'business', 'technology', 'science', 'health', 'sports', 'entertainment'] as const
type Category = (typeof categories)[number]
type ReaderTab = 'for-you' | 'headlines'
type ReaderPage = 'feed' | 'library' | 'preferences'
type StudioPage = 'overview' | 'ranking' | 'evaluations' | 'sources' | 'serving'
type Workspace = 'reader' | 'studio'
type LoadStatus = 'loading' | 'ready' | 'error'
type Story = {
  id: string; category: string; subcategory?: string; title: string; summary?: string
  impression_id?: string
  byline?: string; minutes?: number; tone?: string; reason?: string
  source_name?: string; provider_name?: string; url?: string; image_url?: string; published_at?: string
}
type Profile = { id: string; name: string; description: string; history_count: number }
type Feed = {
  impression_id: string; served_at?: string; profile_id: string; tab: string; category: string
  history_count: number; fallback: boolean; source_mode: 'live' | 'live_cached' | 'demo' | 'unavailable'
  source_message: string; ranking_mode?: string; ranker_fallback?: boolean
  ranking_fallback_reason?: string | null; feature_contract_version?: string; articles: Story[]
}
type HistoryEntry = { article: Story; event_type: string; happened_at: string; impression_id?: string | null }
type Results = {
  available: boolean; status?: 'not_run' | 'error' | 'ready'; dataset?: string
  holdout_impressions?: number; models?: Record<string, { ndcg_at_10: number | null; mrr: number | null }>
  recall_at_100?: number | null; message?: string
}
type Health = {
  status?: string; readiness?: string; model_loaded?: boolean; live_ranker_enabled?: boolean
  feature_contract_version?: string; model?: { status?: string; reason?: string | null; artifact_id?: string | null; live_ranker_enabled?: boolean; live_ranker_reason?: string }
}
type Metrics = { requests?: number; p50_ms?: number | null; p95_ms?: number | null }
type Preferences = { personalized: boolean; topics: string[] }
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

function storedStory(story: Story, impressionId?: string): Story {
  const { id, category, subcategory, title, source_name, provider_name, url, image_url, published_at, tone, reason } = story
  return { id, category, subcategory, title, source_name, provider_name, url, image_url, published_at, tone, reason, impression_id: impressionId || story.impression_id }
}

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [profileId, setProfileId] = useState('technology')
  const [tab, setTab] = useState<ReaderTab>('for-you')
  const [readerPage, setReaderPage] = useState<ReaderPage>('feed')
  const [libraryTab, setLibraryTab] = useState<'saved' | 'history'>('saved')
  const [category, setCategory] = useState<Category>('all')
  const [feed, setFeed] = useState<Feed | null>(null)
  const [history, setHistory] = useState<HistoryEntry[]>([])
  const [historyStatus, setHistoryStatus] = useState<LoadStatus>('loading')
  const [savedByProfile, setSavedByProfile] = useState<Record<string, Story[]>>(() => readLocal('newsrank.saved.v1', {}))
  const [hiddenByProfile, setHiddenByProfile] = useState<Record<string, string[]>>(() => readLocal('newsrank.hidden.v1', {}))
  const [preferencesByProfile, setPreferencesByProfile] = useState<Record<string, Preferences>>(() => readLocal('newsrank.preferences.v1', {}))
  const [results, setResults] = useState<Results | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const [resultsStatus, setResultsStatus] = useState<LoadStatus>('loading')
  const [healthStatus, setHealthStatus] = useState<LoadStatus>('loading')
  const [metricsStatus, setMetricsStatus] = useState<LoadStatus>('loading')
  const [refreshing, setRefreshing] = useState(false)
  const [refreshingFeed, setRefreshingFeed] = useState(false)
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
  const requestCount = useRef(0)
  const feedRef = useRef<Feed | null>(null)
  const previousRoute = useRef('reader-feed')

  const preferences = preferencesByProfile[profileId] || { personalized: true, topics: ['technology'] }
  const saved = savedByProfile[profileId] || []
  const hidden = hiddenByProfile[profileId] || []
  const profile = profiles.find((item) => item.id === profileId)
  const stories = (feed?.articles || []).filter((story) => !hidden.includes(story.id))
  feedRef.current = feed
  const isLive = feed?.source_mode === 'live' || feed?.source_mode === 'live_cached'
  const routeKey = workspace === 'studio' ? `studio-${studioPage}` : `reader-${readerPage}`

  const loadFeed = useCallback(async (options: { forceRefresh?: boolean; previousIds?: Set<string> } = {}) => {
    const { forceRefresh = false, previousIds = new Set<string>() } = options
    const requestId = ++requestCount.current
    setBusy(!forceRefresh); setRefreshingFeed(forceRefresh); setError('')
    setNotice(forceRefresh ? 'Checking connected news sources for new headlines…' : '')
    const apiTab = tab === 'headlines' || preferencesByProfile[profileId]?.personalized === false ? 'trending' : 'for-you'
    try {
      const params = new URLSearchParams({ profile_id: profileId, tab: apiTab, category, limit: '20' })
      if (forceRefresh) params.set('refresh', 'true')
      const response = await fetch(`${API}/api/feed?${params}`, { cache: forceRefresh ? 'no-store' : 'default' })
      if (!response.ok) throw new Error('Could not load the feed.')
      const nextFeed: Feed = await response.json()
      if (requestId === requestCount.current) {
        setFeed(nextFeed)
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
  }, [profileId, tab, category, preferencesByProfile])

  const loadHistory = useCallback(async () => {
    setHistoryStatus('loading')
    try {
      const result = await fetchJson<HistoryResponse>(`/api/history?profile_id=${profileId}`)
      setHistory(result.entries || []); setHistoryStatus('ready')
    } catch { setHistory([]); setHistoryStatus('error') }
  }, [profileId])

  const refreshEvidence = useCallback(async () => {
    setRefreshing(true)
    setResultsStatus('loading'); setHealthStatus('loading'); setMetricsStatus('loading')
    const [r, h, m] = await Promise.allSettled([
      fetchJson<Results>('/api/results'), fetchJson<Health>('/api/health'), fetchJson<Metrics>('/api/metrics'),
    ])
    if (r.status === 'fulfilled') { setResults(r.value); setResultsStatus('ready') } else { setResults(null); setResultsStatus('error') }
    if (h.status === 'fulfilled') { setHealth(h.value); setHealthStatus('ready') } else { setHealth(null); setHealthStatus('error') }
    if (m.status === 'fulfilled') { setMetrics(m.value); setMetricsStatus('ready') } else { setMetrics(null); setMetricsStatus('error') }
    setRefreshing(false)
  }, [])

  useEffect(() => {
    localStorage.setItem('newsrank.saved.v1', JSON.stringify(savedByProfile))
    localStorage.setItem('newsrank.hidden.v1', JSON.stringify(hiddenByProfile))
    localStorage.setItem('newsrank.preferences.v1', JSON.stringify(preferencesByProfile))
  }, [savedByProfile, hiddenByProfile, preferencesByProfile])
  useEffect(() => {
    fetch(`${API}/api/profiles`).then((response) => response.json()).then(setProfiles).catch(() => setError('The NewsRank API is not responding.'))
    void refreshEvidence()
  }, [refreshEvidence])
  useEffect(() => { void loadFeed() }, [loadFeed])
  useEffect(() => { void loadHistory() }, [loadHistory])
  useEffect(() => { if (selected && dialogRef.current && !dialogRef.current.open) dialogRef.current.showModal() }, [selected])
  useEffect(() => {
    if (previousRoute.current !== routeKey) headingRef.current?.focus()
    previousRoute.current = routeKey
  }, [routeKey])

  function updatePreferences(patch: Partial<Preferences>) {
    setPreferencesByProfile((current) => ({ ...current, [profileId]: { ...(current[profileId] || { personalized: true, topics: ['technology'] }), ...patch } }))
  }
  function setRoute(next: ReaderPage) { setWorkspace('reader'); setReaderPage(next); setNotice('') }
  function recordEvent(articleId: string, eventType: 'preview_open' | 'publisher_click', impressionId = selectedImpressionId) {
    if (!impressionId) return Promise.reject(new Error('No feed impression is available.'))
    return fetch(`${API}/api/events`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ event_id: crypto.randomUUID(), impression_id: impressionId, profile_id: profileId, article_id: articleId, event_type: eventType }),
      keepalive: eventType === 'publisher_click',
    })
  }
  async function openStory(story: Story, impressionId = feed?.impression_id || '') {
    setSelectedImpressionId(impressionId); setSelected(story); setNotice('')
    if (!impressionId) return
    try {
      const response = await recordEvent(story.id, 'preview_open', impressionId)
      if (!response.ok) throw new Error()
      setNotice('Preview opening recorded. This does not mean the article was read.')
      void loadHistory(); void fetch(`${API}/api/profiles`).then((r) => r.json()).then(setProfiles)
    } catch { setNotice('Preview is available, but the history update could not be recorded.') }
  }
  function toggleSaved(story: Story, impressionId = feed?.impression_id) {
    const isSaved = saved.some((item) => item.id === story.id)
    setSavedByProfile((current) => ({ ...current, [profileId]: isSaved ? (current[profileId] || []).filter((item) => item.id !== story.id) : [storedStory(story, impressionId), ...(current[profileId] || [])] }))
    setNotice(isSaved ? 'Removed from this browser’s saved stories.' : 'Saved in this browser for this demo profile.')
  }
  function hideStory(story: Story) {
    setHiddenByProfile((current) => ({ ...current, [profileId]: [...new Set([...(current[profileId] || []), story.id])]}))
    setSelected(null); setNotice('Story hidden from this browser’s feed for this profile.')
  }
  async function clearHistory() {
    try {
      const response = await fetch(`${API}/api/history?profile_id=${profileId}`, { method: 'DELETE' })
      if (!response.ok) throw new Error()
      await loadHistory()
      const updated = await fetch(`${API}/api/profiles`).then((r) => r.json())
      setProfiles(updated); setNotice('This profile’s local interaction history was cleared.')
    } catch { setNotice('History could not be cleared. Check that the API is available.') }
  }
  function clearSaved() { setSavedByProfile((current) => ({ ...current, [profileId]: [] })); setNotice('Saved stories cleared from this browser.') }
  function restoreHidden() { setHiddenByProfile((current) => ({ ...current, [profileId]: [] })); setNotice('Hidden stories restored to this browser’s feed.') }

  if (workspace === 'studio') return <ModelStudio
    page={studioPage} setPage={(page) => { setStudioPage(page); setStudioMenuOpen(false) }} menuOpen={studioMenuOpen}
    setMenuOpen={setStudioMenuOpen} onOpenReader={() => setWorkspace('reader')} onRefresh={() => { void refreshEvidence() }}
    onRefreshFeed={() => { void loadFeed() }} refreshing={refreshing} headingRef={headingRef}
    feed={feed} results={results} resultsStatus={resultsStatus} health={health} healthStatus={healthStatus}
    metrics={metrics} metricsStatus={metricsStatus}
  />

  const pageTitle = readerPage === 'preferences' ? 'Reading preferences' : readerPage === 'library' ? 'My library' : tab === 'headlines' ? 'Explore the headlines.' : 'Good reading starts here.'
  return <div className="reader-app">
    <PrototypeNote>LOCAL DEMO · Live headlines · Learned ranker not deployed</PrototypeNote>
    <ReaderHeader tab={tab} setTab={(next) => { setTab(next); setRoute('feed') }} page={readerPage} setRoute={setRoute}
      profileId={profileId} profiles={profiles} setProfileId={setProfileId} openStudio={() => setWorkspace('studio')} />

    {readerPage === 'preferences' ? <PreferencesPage
      headingRef={headingRef} profile={profile} profileId={profileId} setProfileId={setProfileId} profiles={profiles}
      preferences={preferences} updatePreferences={updatePreferences} setCategory={setCategory}
      historyCount={profile?.history_count || 0} savedCount={saved.length} hiddenCount={hidden.length}
      onClearHistory={() => void clearHistory()} onRestoreHidden={restoreHidden} onClearSaved={clearSaved}
      onBack={() => setRoute('feed')} notice={notice} openStudio={() => setWorkspace('studio')}
    /> : <>
      <main className="reader-main" id="main-content">
        {readerPage === 'feed' ? <>
          <section className="reader-intro">
            <div><div className="eyebrow">YOUR NEWS EXPERIENCE</div><h1 ref={headingRef} tabIndex={-1}>{pageTitle}</h1>
              <p>{tab === 'headlines' ? 'Browse publisher headlines by topic, with each story linked to its original source.' : 'A quieter, more relevant way to discover stories.'}</p>
            </div>
            <button className="button secondary refresh-button" onClick={() => void loadFeed({ forceRefresh: true, previousIds: new Set(feed?.articles.map((article) => article.id) || []) })} disabled={busy || refreshingFeed}><RefreshCw size={16} className={busy || refreshingFeed ? 'spin' : ''} />{busy || refreshingFeed ? 'Checking sources…' : 'Refresh feed'}</button>
          </section>
          <CategoryNav category={category} setCategory={setCategory} />
          <SourceBar feed={feed} count={stories.length} personalized={preferences.personalized} />
          {notice && <div className="notice-box reader-notice" role="status">{notice}</div>}
          {error && <StateCard title="Feed unavailable" message={error} action="Try again" onAction={() => void loadFeed({ forceRefresh: true, previousIds: new Set(feed?.articles.map((article) => article.id) || []) })} error />}
          {busy && !error && <StateCard title="Gathering your stories" message="Checking connected news sources and your local profile." loading />}
          {!busy && !error && !stories.length && <StateCard title="No stories in this view" message={hidden.length ? 'All stories in this response are hidden for this profile.' : 'There are no articles available for this category yet.'} />}
          {!busy && !error && stories.length > 0 && <div className="reader-grid">
            <section className="feed-column" aria-label="News feed">
              <LeadStory story={stories[0]} live={isLive} saved={saved.some((item) => item.id === stories[0].id)} onOpen={() => void openStory(stories[0])} onSave={() => toggleSaved(stories[0])} />
              <div className="list-title"><h2>More {tab === 'headlines' ? 'headlines' : 'to explore'}</h2><span>{Math.max(0, stories.length - 1)} stories</span></div>
              <div className="story-list">{stories.slice(1).map((story) => <StoryRow key={story.id} story={story} live={isLive} saved={saved.some((item) => item.id === story.id)} onOpen={() => void openStory(story)} onSave={() => toggleSaved(story)} />)}</div>
              <div className="feed-footer"><Sparkles size={19} /><div><strong>Your feed adapts to your interactions.</strong><span>Preview openings and publisher clicks update this local profile. Neither means the article was read.</span></div><span>{profile?.history_count || 0} INTERACTIONS <ArrowDownRight size={14} /></span></div>
            </section>
            <ReaderRail profile={profile} profileId={profileId} historyCount={profile?.history_count || 0} savedCount={saved.length} feed={feed} setPreferences={() => setRoute('preferences')} openStudio={() => setWorkspace('studio')} />
          </div>}
        </> : <LibraryPage
          headingRef={headingRef} libraryTab={libraryTab} setLibraryTab={setLibraryTab} saved={saved} history={history}
          historyStatus={historyStatus} profile={profile} profileId={profileId} historyCount={profile?.history_count || 0} savedCount={saved.length}
          feed={feed} onOpen={(story, impressionId) => void openStory(story, impressionId)} onSave={(story) => toggleSaved(story)}
          setPreferences={() => setRoute('preferences')} openStudio={() => setWorkspace('studio')} setRoute={setRoute}
        />}
      </main>
      <ReaderFooter openStudio={() => setWorkspace('studio')} />
    </>}

    {selected && <dialog ref={dialogRef} className="story-dialog" aria-labelledby="story-dialog-title"
      onCancel={(event) => { event.preventDefault(); setSelected(null) }} onClick={(event) => event.target === event.currentTarget && setSelected(null)}>
      <header className="dialog-head"><span className="source-badge">{selected.source_name || 'Original sample story'}</span><span>NewsRank preview</span><button className="icon-button" aria-label="Close preview" onClick={() => setSelected(null)}><X size={19} /></button></header>
      <StoryImage story={selected} className="dialog-image" />
      <div className="dialog-content">
        <div className="story-meta"><strong>{selected.category}</strong><span>·</span><span>{selected.source_name || selected.subcategory || 'Sample story'}</span><span>·</span><time title={selected.provider_name === 'GDELT' ? 'First seen by GDELT; shown in your local time' : 'Publisher-reported time; shown in your local time'} dateTime={selected.published_at || undefined}>{formatPublishedAt(selected.published_at, selected.provider_name)}</time></div>
        <h2 id="story-dialog-title">{selected.title}</h2>
        {!selected.source_name && selected.summary && <p className="dialog-summary">{selected.summary}</p>}
        <div className="reason-box"><Sparkles size={17} /><span>{selected.reason || 'From provider top headlines'}. This is a feed explanation, not a model score.</span></div>
        <p className="source-explainer">{selected.url
          ? `This publisher headline was supplied through ${selected.provider_name || 'a news provider'}. NewsRank links to the publisher’s original report and does not independently fact-check it.`
          : 'This is original sample copy from the NewsRank repository, not a real publisher article.'}</p>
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

function ReaderHeader({ tab, setTab, page, setRoute, profileId, profiles, setProfileId, openStudio }: {
  tab: ReaderTab; setTab: (tab: ReaderTab) => void; page: ReaderPage; setRoute: (page: ReaderPage) => void
  profileId: string; profiles: Profile[]; setProfileId: (id: string) => void; openStudio: () => void
}) {
  return <header className="reader-header"><div className="reader-header-inner">
    <a className="brand" href="#top" onClick={(event) => { event.preventDefault(); setRoute('feed') }}><span className="brand-mark">N</span><span>NewsRank<span className="brand-period">.</span></span></a>
    <nav className="reader-nav" aria-label="Reader navigation">
      <button className={page === 'feed' && tab === 'for-you' ? 'active' : ''} aria-current={page === 'feed' && tab === 'for-you' ? 'page' : undefined} onClick={() => setTab('for-you')}>For you</button>
      <button className={page === 'feed' && tab === 'headlines' ? 'active' : ''} aria-current={page === 'feed' && tab === 'headlines' ? 'page' : undefined} onClick={() => setTab('headlines')}>Headlines</button>
      <button className={page === 'library' ? 'active' : ''} aria-current={page === 'library' ? 'page' : undefined} onClick={() => setRoute('library')}>My library</button>
    </nav>
    <div className="reader-actions"><label className="sr-only" htmlFor="profile-select">Reading as</label><div className="profile-select"><select id="profile-select" value={profileId} onChange={(event) => setProfileId(event.target.value)}>{profiles.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}{!profiles.length && <option value="technology">Technology reader</option>}</select><ChevronDown size={15} /></div>
      <button className="button icon-control" aria-label="Reading preferences" title="Reading preferences" onClick={() => setRoute('preferences')}><SlidersHorizontal size={17} /></button>
      <button className="button secondary studio-link" onClick={openStudio}><FlaskConical size={16} /><span>Model Studio</span><ExternalLink size={14} /></button>
    </div>
  </div></header>
}

function CategoryNav({ category, setCategory }: { category: Category; setCategory: (category: Category) => void }) {
  return <nav className="category-nav" aria-label="News categories">{categories.map((item) => <button key={item} className={category === item ? 'active' : ''} aria-pressed={category === item} onClick={() => setCategory(item)}>{item === 'all' ? 'All' : capitalize(item)}</button>)}</nav>
}

function SourceBar({ feed, count, personalized }: { feed: Feed | null; count: number; personalized: boolean }) {
  const source = feed?.source_mode || 'unavailable'
  const ordering = feed?.ranking_mode === 'provider_order' ? 'Provider ordering' : personalized ? 'Local profile ordering' : 'Provider ordering'
  return <div className="source-bar"><span className={`source-badge badge-${source}`}><i />{sourceName(source)}</span><span className="source-detail">{feed?.source_mode === 'demo' || feed?.source_mode === 'unavailable' ? 'Original sample catalog' : ordering}</span><span className="story-count">{count} available stories</span></div>
}

function StoryImage({ story, className = '' }: { story: Story; className?: string }) {
  return <div className={`story-image tone-${story.tone || 'green'} ${className}${story.image_url ? ' has-image' : ''}`} aria-hidden="true">
    {story.image_url && <img src={story.image_url} alt="" loading="lazy" referrerPolicy="strict-origin-when-cross-origin" onError={(event) => { event.currentTarget.style.display = 'none'; event.currentTarget.parentElement?.classList.remove('has-image') }} />}
    {!story.image_url && <><span className="image-orbit" /><span className="image-symbol">{story.category.toLowerCase().includes('sport') ? '◉' : story.category.toLowerCase().includes('science') ? '✳' : '◈'}</span></>}
  </div>
}

function LeadStory({ story, live, saved, onOpen, onSave }: { story: Story; live: boolean; saved: boolean; onOpen: () => void; onSave: () => void }) {
  return <article className="lead-card"><StoryImage story={story} className="lead-image" /><div className="lead-copy">
    <div className="story-meta"><strong>{story.category}</strong><span>·</span><span>{story.source_name || story.subcategory || 'Sample story'}</span><span>·</span><time title={story.provider_name === 'GDELT' ? 'First seen by GDELT; shown in your local time' : 'Publisher-reported time; shown in your local time'} dateTime={story.published_at || undefined}>{formatPublishedAt(story.published_at, story.provider_name)}</time></div>
    <div className="lead-source">{story.source_name ? `FROM ${story.source_name}` : 'ORIGINAL NEWSRANK SAMPLE'}</div>
    <h2>{story.title}</h2><p>{story.source_name ? 'Open the publisher’s original report for details.' : story.summary || (live ? 'Open the publisher’s original report for details.' : 'An original sample story from the NewsRank demo catalog.')}</p>
    <div className="lead-reason"><Sparkles size={16} />{story.reason || (live ? 'Top headline from the news provider' : 'Original sample catalog order')}</div>
    <div className="lead-actions"><button className="button primary" onClick={onOpen}>Read preview <ArrowRight size={15} /></button><button className="button icon-control" aria-label={saved ? 'Remove saved story' : 'Save story'} aria-pressed={saved} onClick={onSave}><Bookmark size={17} fill={saved ? 'currentColor' : 'none'} /></button></div>
  </div></article>
}

function StoryRow({ story, live, saved, onOpen, onSave }: { story: Story; live: boolean; saved: boolean; onOpen: () => void; onSave: () => void }) {
  return <article className="story-row"><button className="row-open" onClick={onOpen} aria-label={`Read preview: ${story.title}`}><StoryImage story={story} className="row-image" /><span className="row-copy"><span className="story-meta"><strong>{story.category}</strong><span>·</span><span>{story.source_name || story.subcategory || 'Sample story'}</span><span>·</span><time title={story.provider_name === 'GDELT' ? 'First seen by GDELT; shown in your local time' : 'Publisher-reported time; shown in your local time'} dateTime={story.published_at || undefined}>{formatPublishedAt(story.published_at, story.provider_name)}</time></span><strong className="row-title">{story.title}</strong><span className="row-summary">{story.source_name ? 'Open the publisher’s original report for details.' : story.summary || 'Original sample story from NewsRank.'}</span><span className="row-reason"><Sparkles size={13} />{story.reason || (live ? 'Top headline from the news provider' : 'Original sample catalog order')}</span></span></button><button className="button icon-control row-save" aria-label={saved ? 'Remove saved story' : 'Save story'} aria-pressed={saved} onClick={onSave}><Bookmark size={17} fill={saved ? 'currentColor' : 'none'} /></button></article>
}

function ReaderRail({ profile, profileId, historyCount, savedCount, feed, setPreferences, openStudio }: {
  profile?: Profile; profileId: string; historyCount: number; savedCount: number; feed: Feed | null
  setPreferences: () => void; openStudio: () => void
}) {
  return <aside className="reader-rail" aria-label="Reader information">
    <section className="rail-card profile-card"><div className="reader-profile"><span className="avatar">{profileId === 'sports' ? 'S' : profileId === 'new' ? 'N' : 'T'}</span><div><strong>{profile?.name || 'Technology reader'}</strong><span>Local demo profile</span></div></div>
      <div className="profile-numbers"><div><strong>{historyCount}</strong><span>History entries</span></div><div><strong>{savedCount}</strong><span>Saved stories</span></div></div>
      <p>Your feed uses local profile history. It is not a deployed learned ranker.</p><button className="rail-link" onClick={setPreferences}>Manage preferences <ArrowRight size={15} /></button>
    </section>
    <section className="rail-card why-card"><h2>Why this feed?<Sparkles size={17} /></h2><RailReason icon={Layers} title="Personalized order" text={feed?.ranking_mode === 'content_heuristic' || feed?.ranking_mode === 'lightgbm_demo' ? 'Local interaction history influences this response’s ordering.' : feed?.ranking_mode === 'sample_popularity' ? 'Original demo stories use the sample catalog order.' : 'This response preserves the news provider’s ordering.'} /><RailReason icon={ShieldCheck} title="You stay in control" text="Switch profiles, hide a story or reset this profile’s local history." /><RailReason icon={Info} title="Understand the source" text="Publisher headlines link to their source. NewsRank does not independently fact-check them." /></section>
    <button className="rail-card studio-promo" onClick={openStudio}><span>INSIDE NEWSRANK</span><strong>The intelligence behind the feed.</strong><small>Explore ranking, offline evaluation and serving evidence.</small><span className="rail-link">Open Model Studio <ArrowRight size={15} /></span></button>
  </aside>
}

function RailReason({ icon: Icon, title, text }: { icon: typeof Layers; title: string; text: string }) { return <div className="rail-reason"><Icon size={17} /><div><strong>{title}</strong><span>{text}</span></div></div> }

function LibraryPage({ headingRef, libraryTab, setLibraryTab, saved, history, historyStatus, profile, profileId, historyCount, savedCount, feed, onOpen, onSave, setPreferences, openStudio, setRoute }: {
  headingRef: RefObject<HTMLHeadingElement>; libraryTab: 'saved' | 'history'; setLibraryTab: (tab: 'saved' | 'history') => void
  saved: Story[]; history: HistoryEntry[]; historyStatus: LoadStatus; profile?: Profile; historyCount: number; savedCount: number
  profileId: string
  feed: Feed | null; onOpen: (story: Story, impressionId?: string) => void; onSave: (story: Story) => void
  setPreferences: () => void; openStudio: () => void; setRoute: (page: ReaderPage) => void
}) {
  const empty = libraryTab === 'saved' ? saved.length === 0 : historyStatus === 'ready' && history.length === 0
  return <>
    <section className="page-heading library-heading"><div className="eyebrow">YOUR READING SPACE</div><h1 ref={headingRef} tabIndex={-1}>My library</h1><p>Keep track of your saved stories and local preview activity.</p></section>
    <div className="library-grid"><main className="library-main"><div className="library-toolbar"><div className="segmented"><button className={libraryTab === 'saved' ? 'active' : ''} onClick={() => setLibraryTab('saved')}>Saved ({saved.length})</button><button className={libraryTab === 'history' ? 'active' : ''} onClick={() => setLibraryTab('history')}>History ({historyCount})</button></div><span className="local-label">LOCAL DEMO</span></div>
      {libraryTab === 'history' && historyStatus === 'loading' && <StateCard title="Loading history" message="Reading this profile’s local interaction log." loading />}
      {libraryTab === 'history' && historyStatus === 'error' && <StateCard title="History unavailable" message="The local NewsRank API could not load interaction history." />}
      {empty && <div className="library-empty"><span className="empty-icon"><Bookmark size={19} /></span><strong>{libraryTab === 'saved' ? 'No saved stories yet' : 'No recent activity yet'}</strong><p>{libraryTab === 'saved' ? 'Save stories you want to revisit.' : 'Preview openings and publisher clicks appear here. They are not proof of reading.'}</p><button className="button primary" onClick={() => setRoute('feed')}>Explore your feed</button></div>}
      {!empty && libraryTab === 'saved' && <div className="library-list">{saved.map((story) => <StoryRow key={story.id} story={story} live={!!story.source_name} saved onOpen={() => onOpen(story, story.impression_id)} onSave={() => onSave(story)} />)}</div>}
      {!empty && libraryTab === 'history' && historyStatus === 'ready' && <div className="history-list">{history.map((entry, index) => <button className="history-item" key={`${entry.happened_at}-${index}`} onClick={() => onOpen(entry.article, entry.impression_id || undefined)}><span className="history-type"><Clock3 size={14} />{eventLabel(entry.event_type)}</span><strong>{entry.article.title || entry.article.id}</strong><span>{entry.article.category || 'Story'} · {formatDateTime(entry.happened_at)}</span></button>)}</div>}
      <div className="notice-box library-notice"><Info size={16} />Saved stories and hidden states stay in this browser. History is stored in local SQLite; an interaction does not mean an article was read.</div>
    </main><ReaderRail profile={profile} profileId={profileId} historyCount={historyCount} savedCount={savedCount} feed={feed} setPreferences={setPreferences} openStudio={openStudio} /></div>
  </>
}

function PreferencesPage({ headingRef, profile, profileId, setProfileId, profiles, preferences, updatePreferences, setCategory, historyCount, savedCount, hiddenCount, onClearHistory, onRestoreHidden, onClearSaved, onBack, notice, openStudio }: {
  headingRef: RefObject<HTMLHeadingElement>; profile?: Profile; profileId: string; setProfileId: (id: string) => void; profiles: Profile[]
  preferences: Preferences; updatePreferences: (patch: Partial<Preferences>) => void; setCategory: (category: Category) => void
  historyCount: number; savedCount: number; hiddenCount: number; onClearHistory: () => void; onRestoreHidden: () => void; onClearSaved: () => void; onBack: () => void; notice: string; openStudio: () => void
}) {
  return <main className="preferences-page">
    <section className="page-heading"><div className="eyebrow">YOUR ACCOUNT</div><h1 ref={headingRef} tabIndex={-1}>Reading preferences</h1><p>Choose how NewsRank personalizes your experience.</p></section>
    <div className="notice-box preferences-notice"><Info size={17} /><span><strong>Local demo controls.</strong> Profile settings and saved stories stay in this browser. Interaction history is stored in local SQLite and is not tied to an authenticated account.</span></div>
    <div className="preferences-grid"><section className="preferences-card"><h2>Personalization <SlidersHorizontal size={17} /></h2>
      <div className="preference-row"><div><strong>Personalized ordering</strong><p>Use local interaction history for For You ordering. Live headlines without matching history keep provider order.</p></div><button role="switch" aria-checked={preferences.personalized} className={`switch ${preferences.personalized ? 'on' : ''}`} onClick={() => updatePreferences({ personalized: !preferences.personalized })}><span /></button></div>
      <div className="preference-row"><div><strong>Reader profile</strong><p>Switch between seeded demonstration profiles.</p></div><select value={profileId} onChange={(event) => setProfileId(event.target.value)}>{profiles.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></div>
      <div className="topic-preferences"><strong>Topic preferences</strong><p>Saved as local demo interests. They do not affect ranking yet; use the feed category buttons to filter stories.</p><div className="topic-chips">{categories.slice(1).map((topic) => <button key={topic} className={preferences.topics.includes(topic) ? 'selected' : ''} aria-pressed={preferences.topics.includes(topic)} onClick={() => { const topics = preferences.topics.includes(topic) ? preferences.topics.filter((item) => item !== topic) : [...preferences.topics, topic]; updatePreferences({ topics }) }}>{capitalize(topic)}</button>)}</div></div>
      <p className="profile-description">Current profile: {profile?.description || 'Demo profile'}.</p>
    </section><section className="preferences-card"><h2>Privacy & local activity <ShieldCheck size={18} /></h2>
      <div className="activity-row"><div><strong>Preview history</strong><p>{historyCount} entries, including demo seeds if present.</p></div><button className="button secondary" onClick={() => { if (window.confirm('Clear this profile’s local interaction history? This cannot be undone.')) onClearHistory() }}>Clear history</button></div>
      <div className="activity-row"><div><strong>Hidden stories</strong><p>{hiddenCount} hidden in this browser for this profile.</p></div><button className="button secondary" onClick={onRestoreHidden} disabled={!hiddenCount}>Restore</button></div>
      <div className="activity-row"><div><strong>Saved stories</strong><p>{savedCount} saved in this browser.</p></div><button className="button secondary" onClick={onClearSaved} disabled={!savedCount}>Clear saved</button></div>
      {notice && <div className="notice-box" role="status">{notice}</div>}
      <p className="local-footnote">Saved stories and preferences use browser storage. This demo profile is local and has no sign-in.</p>
    </section></div>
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

function ModelStudio({ page, setPage, menuOpen, setMenuOpen, onOpenReader, onRefresh, onRefreshFeed, refreshing, headingRef, feed, results, resultsStatus, health, healthStatus, metrics, metricsStatus }: {
  page: StudioPage; setPage: (page: StudioPage) => void; menuOpen: boolean; setMenuOpen: (open: boolean) => void
  onOpenReader: () => void; onRefresh: () => void; onRefreshFeed: () => void; refreshing: boolean; headingRef: RefObject<HTMLHeadingElement>
  feed: Feed | null; results: Results | null; resultsStatus: LoadStatus; health: Health | null; healthStatus: LoadStatus
  metrics: Metrics | null; metricsStatus: LoadStatus
}) {
  const title = navItems.find((item) => item.id === page)?.label || 'Overview'
  const source = sourceName(feed?.source_mode)
  const modelState = healthStatus === 'error' ? 'Unavailable' : healthStatus === 'loading' ? 'Checking' : health?.model_loaded ? 'Loaded · demo only' : 'Not loaded'
  const reportState = resultsStatus === 'error' ? 'Unavailable' : results?.available ? 'Attached' : resultsStatus === 'loading' ? 'Checking' : 'Not attached'
  const apiState = healthStatus === 'error' ? 'Unavailable' : health?.status === 'ok' ? 'Ready' : healthStatus === 'loading' ? 'Checking' : 'Not reported'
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
      <div className="studio-main"><header className="studio-topbar"><button className="button icon-control studio-menu-button" aria-label="Open Studio navigation" onClick={() => setMenuOpen(!menuOpen)}><Menu size={19} /></button><div className="studio-crumb"><span>Model Studio</span><ChevronRight size={16} /><strong>{title}</strong></div><span className="prototype-pill">Local</span><button className="button secondary reader-return" onClick={onOpenReader}><BookOpen size={15} /><span>Reader</span><ExternalLink size={14} /></button></header>
        <main className="studio-content" id="studio">
          <div className="studio-page-head"><div><div className="eyebrow">{studioEyebrow(page)}</div><h1 ref={headingRef} tabIndex={-1}>{studioTitle(page)}</h1><p>{studioDescription(page)}</p></div>
            {page === 'overview' && <button className="button secondary" onClick={() => setPage('evaluations')}><BarChart3 size={15} />View evaluations</button>}
            {page === 'sources' && <button className="button secondary" onClick={onRefreshFeed} disabled={refreshing}><RefreshCw size={15} />Check status</button>}
            {page === 'serving' && <span className="prototype-pill">Connected local API</span>}
          </div>
          {page === 'overview' && <OverviewScreen feed={feed} source={source} modelState={modelState} reportState={reportState} apiState={apiState} metrics={metrics} metricsStatus={metricsStatus} results={results} onInspect={() => setPage('ranking')} />}
          {page === 'ranking' && <RankingScreen feed={feed} />}
          {page === 'evaluations' && <EvaluationScreen results={results} status={resultsStatus} />}
          {page === 'sources' && <SourcesScreen feed={feed} refreshing={refreshing} />}
          {page === 'serving' && <ServingScreen feed={feed} health={health} healthStatus={healthStatus} apiState={apiState} modelState={modelState} metrics={metrics} metricsStatus={metricsStatus} onRefresh={onRefresh} refreshing={refreshing} />}
        </main>
      </div>
    </div>
  </div>
}

function OverviewScreen({ feed, source, modelState, reportState, apiState, metrics, metricsStatus, results, onInspect }: {
  feed: Feed | null; source: string; modelState: string; reportState: string; apiState: string; metrics: Metrics | null; metricsStatus: LoadStatus; results: Results | null; onInspect: () => void
}) {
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
    </section><section className="studio-card"><PanelTitle title="Latest documented load test" subtitle="One reported local Windows development-server run" /><div className="metric-grid four"><Metric label="p50" value="15.85 ms" /><Metric label="p95" value="34.06 ms" /><Metric label="Throughput" value="540.05 req/s" /><Metric label="Error rate" value="0%" /></div><p className="footnote">200 requests · concurrency 10 · historical README result, not a production capacity claim.</p>{metricsStatus === 'ready' && <p className="footnote">Current API process: {metrics?.requests ?? 0} request samples · p95 {formatMilliseconds(metrics?.p95_ms)}.</p>}</section></div>
  </>
}

function RankingScreen({ feed }: { feed: Feed | null }) {
  if (!feed) return <StateCard title="Feed response not available" message="Open the Reader once to create a feed impression, then return to inspect its order." />
  return <><EvidenceBanner>This screen reads the current feed response. Positions and explanations are available; NewsRank does not expose candidate scores or per-feature attribution.</EvidenceBanner>
    <section className="studio-card trace-controls"><label>Reader profile<strong>{feed.profile_id}</strong></label><label>Candidate pool<strong>{feed.source_mode === 'demo' ? 'Original sample catalog' : `${feed.articles.length} current headlines`}</strong></label><label>Serving mode<strong>{feed.ranking_mode || 'Not reported'}</strong></label></section>
    <section className="studio-stat-grid"><StatCard label="Stories shown" value={`${feed.articles.length}`} detail="Ordered in this response" icon={Database} /><StatCard label="History entries" value={`${feed.history_count}`} detail="Local profile interactions, including seeds" icon={Clock3} /><StatCard label="Source mode" value={sourceName(feed.source_mode)} detail={feed.source_message} icon={Activity} /><StatCard label="Learned model" value="Not used on live feed" detail={feed.ranking_fallback_reason || 'No live inference claim is made'} icon={Cpu} /></section>
    <div className="studio-two-col"><section className="studio-card"><PanelTitle title="Ranked output" subtitle="Current feed response · no score is exposed" /><div className="data-table-wrap"><table><thead><tr><th>Story</th><th>Position</th><th>Explanation</th></tr></thead><tbody>{feed.articles.map((story, index) => <tr key={story.id}><td><strong>{story.title}</strong><small>{capitalize(story.category)}</small></td><td>{index + 1}</td><td><span className="table-badge">{story.reason || 'Provider order'}</span></td></tr>)}</tbody></table></div></section>
      <section className="studio-card"><PanelTitle title="Decision context" subtitle="Evidence fields returned by the current feed endpoint" /><KeyValue label="Impression ID" value={feed.impression_id} /><KeyValue label="Source mode" value={feed.source_mode} /><KeyValue label="Profile" value={feed.profile_id} /><KeyValue label="Feature version" value={feed.feature_contract_version || 'Not reported'} /><KeyValue label="Candidate scores" value="Not measured / not exposed" /><KeyValue label="Fallback reason" value={feed.ranking_fallback_reason || 'None reported'} /><p className="evidence-caption">This is a request summary, not a model explanation or causal attribution.</p></section></div>
  </>
}

function EvaluationScreen({ results, status }: { results: Results | null; status: LoadStatus }) {
  const metric = (name: string, key: 'ndcg_at_10' | 'mrr') => results?.models?.[name]?.[key]
  const available = status === 'ready' && results?.available
  return <><EvidenceBanner>{available ? 'Values below are read from the local evaluation report.' : 'No measured MIND evaluation file is attached. Blank cells mean unmeasured or unavailable, not zero performance.'} Offline replay does not establish causal online lift.</EvidenceBanner>
    <section className="studio-stat-grid"><StatCard label="Dataset" value={results?.dataset || 'MIND-small'} detail="Research scope · user accepts the dataset license" icon={Database} /><StatCard label="nDCG@10" value={available ? formatMetric(metric('lightgbm_lambdarank', 'ndcg_at_10')) : '—'} detail={available ? 'Measured LightGBM LambdaRank' : 'No measured report attached'} icon={BarChart3} /><StatCard label="MRR" value={available ? formatMetric(metric('lightgbm_lambdarank', 'mrr')) : '—'} detail={available ? `${results?.holdout_impressions?.toLocaleString() || '—'} holdout impressions` : 'No measured report attached'} icon={Activity} /><StatCard label="Recall@100" value={available ? formatMetric(results?.recall_at_100) : '—'} detail="Retrieval is reported separately" icon={Eye} /></section>
    {status === 'loading' && <StateCard title="Checking for measured results" message="Reading the local evaluation report." loading />}{status === 'error' && <StateCard title="Evaluation unavailable" message="The results endpoint could not be reached." error />}
    <section className="studio-card"><PanelTitle title="Model comparison" subtitle="Same logged impressions · same time boundary" /><div className="data-table-wrap"><table><thead><tr><th>Method</th><th>Role</th><th>nDCG@10</th><th>MRR</th><th>Δ vs. popularity</th></tr></thead><tbody>
      <ComparisonRow label="Recent popularity" detail="Past-only 24-hour counts" role="Baseline" ndcg={metric('recent_popularity', 'ndcg_at_10')} mrr={metric('recent_popularity', 'mrr')} />
      <ComparisonRow label="TF-IDF similarity" detail="Past-only text weighting" role="Baseline" ndcg={metric('tfidf_similarity', 'ndcg_at_10')} mrr={metric('tfidf_similarity', 'mrr')} />
      <ComparisonRow label="LightGBM LambdaRank" detail="Offline learned ranker" role="Learned ranker" ndcg={metric('lightgbm_lambdarank', 'ndcg_at_10')} mrr={metric('lightgbm_lambdarank', 'mrr')} />
      <tr><td><strong>Neural two-tower retrieval</strong><small>Proposed experiment; not implemented</small></td><td>Future candidate</td><td>—</td><td>—</td><td>—</td></tr>
    </tbody></table></div><p className="evidence-caption">{results?.message || 'MIND logged-impression metrics do not show live-feed quality or causal lift.'}</p></section>
    <div className="studio-two-col lower-panels"><section className="studio-card"><PanelTitle title="Evaluation protocol" subtitle="Preserve point-in-time correctness" /><Gate title="Training and validation" detail="Chronological split with strict timestamp separation." state="Documented" /><Gate title="Candidate labels" detail="Replay only stories present in source impressions." state="Documented" /><Gate title="Uncertainty" detail="Report holdout sizes and slices before interpretation." state="Required" /></section><section className="studio-card"><PanelTitle title="Reproduce locally" subtitle="After accepting the MIND license terms yourself" /><pre className="command-block">python -m newsrank.pipeline --help</pre><p className="footnote">The repository README contains the exact data preparation and evaluation commands. No dataset is included in Git.</p></section></div>
  </>
}

function SourcesScreen({ feed, refreshing }: { feed: Feed | null; refreshing: boolean }) {
  const providers = [...new Set((feed?.articles || []).map((item) => item.provider_name || item.source_name).filter(Boolean))] as string[]
  return <><EvidenceBanner>{refreshing ? 'Checking the current feed now.' : 'Provider availability below is inferred only from the currently loaded feed. This app does not expose per-provider health or historical refresh times.'}</EvidenceBanner>
    <section className="studio-stat-grid"><StatCard label="Current providers" value={`${providers.length}`} detail={providers.join(', ') || 'No publisher source in the current response'} icon={Database} /><StatCard label="Current feed mode" value={sourceName(feed?.source_mode)} detail={feed?.source_message || 'Feed not loaded'} icon={Activity} /><StatCard label="Current headlines" value={`${feed?.articles.length || 0}`} detail="Stories returned in the latest feed response" icon={Layers} /></section>
    <section className="studio-card"><PanelTitle title="Publisher metadata sources" subtitle="Current response only · source attribution stays with every story" /><div className="data-table-wrap"><table><thead><tr><th>Source</th><th>Stories in feed</th><th>Runtime status</th><th>Usage boundary</th></tr></thead><tbody>{providers.length ? providers.map((provider) => <tr key={provider}><td><strong>{provider}</strong></td><td>{feed?.articles.filter((story) => story.provider_name === provider || story.source_name === provider).length}</td><td><span className={`table-badge ${feed?.source_mode === 'live' ? 'good' : 'neutral'}`}>{feed?.source_mode === 'live' ? 'Returned headlines' : sourceName(feed?.source_mode)}</span></td><td>Publisher metadata and original links</td></tr>) : <tr><td colSpan={4}>No provider-sourced stories in the current feed.</td></tr>}</tbody></table></div><p className="evidence-caption">API keys are kept on the backend in the local .env file and are not shown here. Thumbnail and headline rights still depend on each source and publisher.</p></section>
    <div className="studio-two-col lower-panels"><section className="studio-card"><PanelTitle title="Source handling" subtitle="Current project boundaries" /><KeyValue label="GDELT" value="No-key discovery when configured" /><KeyValue label="FreeNewsApi.io" value="Optional backend key" /><KeyValue label="GNews / RSS" value="Optional backend sources" /><KeyValue label="Article bodies" value="Not stored for FreeNewsApi" /></section><section className="studio-card"><PanelTitle title="Ingestion status" subtitle="This runtime does not expose a durable refresh worker" /><KeyValue label="Latest refresh" value={feed?.served_at ? formatDateTime(feed.served_at) : 'Not reported'} /><KeyValue label="Catalog storage" value="SQLite impression metadata; local cache for headlines" /><KeyValue label="Provider freshness" value="Not available per source" /></section></div>
  </>
}

function ServingScreen({ feed, health, healthStatus, apiState, modelState, metrics, metricsStatus, onRefresh, refreshing }: {
  feed: Feed | null; health: Health | null; healthStatus: LoadStatus; apiState: string; modelState: string
  metrics: Metrics | null; metricsStatus: LoadStatus; onRefresh: () => void; refreshing: boolean
}) {
  const latency = metricsStatus === 'ready'
  return <><EvidenceBanner>The API reports local readiness and a process-local rolling latency summary. It does not expose production uptime or per-request latency traces.</EvidenceBanner>
    <section className="studio-stat-grid"><StatCard label="Live readiness" value={apiState} detail={`Health endpoint: ${health?.status || (healthStatus === 'error' ? 'unavailable' : 'not reported')}`} icon={ShieldCheck} /><StatCard label="Loaded ranker" value={modelState} detail={health?.model?.reason || 'Artifact load does not enable live headline inference'} icon={Cpu} /><StatCard label="Serving fallback" value={feed?.ranking_mode || 'Not measured'} detail={feed?.ranking_fallback_reason || 'Current reader response mode'} icon={Layers} /><StatCard label="Current errors" value="—" detail="No rolling error counter is exposed" icon={Activity} /></section>
    <section className="studio-card"><PanelTitle title="Historical load benchmark" subtitle="Reported local Windows development-server run" badge="README EVIDENCE" /><div className="metric-grid four"><Metric label="p50" value="15.85 ms" /><Metric label="p95" value="34.06 ms" /><Metric label="Throughput" value="540.05 req/s" /><Metric label="Error rate" value="0%" /></div><p className="footnote">200 requests · concurrency 10 · one reported run · not a production capacity or SLA claim.</p></section>
    <div className="studio-two-col lower-panels"><section className="studio-card"><PanelTitle title="Endpoint observability" subtitle="Endpoint presence, not uptime monitoring" /><div className="data-table-wrap"><table><thead><tr><th>Endpoint</th><th>Purpose</th><th>Current state</th></tr></thead><tbody><tr><td><code>/api/feed</code></td><td>Reader headlines and impression</td><td>{feed ? 'Responded' : 'Not checked'}</td></tr><tr><td><code>/api/events</code></td><td>Profile interaction events</td><td>Implemented</td></tr><tr><td><code>/api/results</code></td><td>Offline evaluation report</td><td>Implemented</td></tr><tr><td><code>/api/health</code></td><td>Model artifact readiness</td><td>{apiState}</td></tr></tbody></table></div></section><section className="studio-card"><PanelTitle title="Current latency samples" subtitle="Values returned by /api/metrics" badge="PROCESS LOCAL" />{latency ? <div className="metric-grid"><Metric label="Requests in buffer" value={`${metrics?.requests ?? 0}`} /><Metric label="p50" value={formatMilliseconds(metrics?.p50_ms)} /><Metric label="p95" value={formatMilliseconds(metrics?.p95_ms)} /></div> : <p className="footnote">{metricsStatus === 'error' ? 'Metrics endpoint unavailable.' : 'Checking local request samples…'}</p>}<button className="button secondary refresh-evidence" onClick={onRefresh} disabled={refreshing}><RefreshCw size={14} />Refresh evidence</button></section></div>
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
function ComparisonRow({ label, detail, role, ndcg, mrr }: { label: string; detail: string; role: string; ndcg: number | null | undefined; mrr: number | null | undefined }) { return <tr><td><strong>{label}</strong><small>{detail}</small></td><td>{role}</td><td>{formatMetric(ndcg)}</td><td>{formatMetric(mrr)}</td><td>—</td></tr> }

function studioEyebrow(page: StudioPage) { return ({ overview: 'RECOMMENDATION WORKSPACE', ranking: 'RECOMMENDATION INTELLIGENCE', evaluations: 'MODEL QUALITY', sources: 'DATA ENGINEERING', serving: 'SYSTEM RELIABILITY' })[page] }
function studioTitle(page: StudioPage) { return ({ overview: 'Model overview', ranking: 'Ranking inspector', evaluations: 'Offline evaluations', sources: 'Data & sources', serving: 'Serving health' })[page] }
function studioDescription(page: StudioPage) { return ({ overview: 'Understand the recommendation stack, evidence and next release gates.', ranking: 'Inspect the stages and context behind a feed decision.', evaluations: 'Compare ranking methods on a chronological held-out replay.', sources: 'Keep provider freshness, rights and data versions visible.', serving: 'Track actual readiness, fallback behavior and latency evidence.' })[page] }
function sourceName(mode?: Feed['source_mode']) { return ({ live: 'Live headlines', live_cached: 'Cached headlines', demo: 'Sample catalog', unavailable: 'Sources unavailable' } as Record<string, string>)[mode || 'unavailable'] }
function capitalize(value: string) { return value ? value[0].toUpperCase() + value.slice(1) : value }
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
function formatDateTime(value?: string) { if (!value) return 'Date not available'; const date = new Date(value); return Number.isNaN(date.getTime()) ? 'Date not available' : date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) }
function eventLabel(value: string) { return value === 'publisher_click' ? 'Publisher link opened' : value === 'preview_open' || value === 'legacy_preview' ? 'Preview opened' : 'Demo seed interaction' }
function formatMetric(value?: number | null) { return value == null || !Number.isFinite(value) ? '—' : value.toFixed(3) }
function formatMilliseconds(value?: number | null) { return value == null ? '—' : `${value.toFixed(2)} ms` }
async function fetchJson<T>(path: string): Promise<T> { const response = await fetch(`${API}${path}`); if (!response.ok) throw new Error(`Request failed: ${path}`); return response.json() }
