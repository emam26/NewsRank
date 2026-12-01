import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import {
  Activity, ArrowDownRight, ArrowUpRight, BarChart3, Bookmark, ChevronDown,
  Clock3, ExternalLink, FlaskConical, Info, LoaderCircle, Server, ShieldCheck,
  X,
} from 'lucide-react'

const API = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8001'

type Story = {
  id: string; category: string; subcategory: string; title: string; summary: string
  byline: string; minutes: number; tone: string; reason: string
  source_name?: string; provider_name?: string; url?: string; image_url?: string; published_at?: string
}
type Profile = { id: string; name: string; description: string; history_count: number }
type Feed = { impression_id: string; profile_id: string; tab: string; history_count: number; fallback: boolean; source_mode: 'live' | 'live_cached' | 'demo' | 'unavailable'; source_message: string; ranking_mode?: string; ranker_fallback?: boolean; ranking_fallback_reason?: string | null; feature_contract_version?: string; articles: Story[] }
type ResultModel = { ndcg_at_10: number | null; mrr: number | null }
type Results = { available: boolean; status?: 'not_run' | 'error' | 'ready'; dataset?: string; holdout_impressions?: number; models?: Record<string, ResultModel>; message?: string }
type Health = { status?: string; readiness?: string; model_loaded?: boolean; live_ranker_enabled?: boolean; feature_contract_version?: string; model?: { status?: string; reason?: string | null; artifact_id?: string | null; live_ranker_enabled?: boolean; live_ranker_reason?: string } }
type Metrics = { requests?: number; p50_ms?: number | null; p95_ms?: number | null }
type LoadStatus = 'loading' | 'ready' | 'error'
type ReaderTab = 'for-you' | 'headlines'
type Workspace = 'reader' | 'studio'
type StudioPage = 'overview' | 'evaluations' | 'serving'

const toneGlyph: Record<string, string> = {
  violet: '✳', blue: '◈', slate: '⌘', cyan: '⌁', green: '◉', lime: '✦', orange: '◌', red: '✴', amber: '◍', gold: '◇', indigo: '✧', rose: '✳',
}
const categories = ['all', 'world', 'business', 'technology', 'science', 'health', 'sports', 'entertainment'] as const
const studioPages: { id: StudioPage; label: string; icon: typeof Activity }[] = [
  { id: 'overview', label: 'Overview', icon: Activity },
  { id: 'evaluations', label: 'Evaluations', icon: BarChart3 },
  { id: 'serving', label: 'Serving', icon: Server },
]

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [profileId, setProfileId] = useState('technology')
  const [tab, setTab] = useState<ReaderTab>('for-you')
  const [category, setCategory] = useState<(typeof categories)[number]>('all')
  const [feed, setFeed] = useState<Feed | null>(null)
  const [results, setResults] = useState<Results | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const [resultsStatus, setResultsStatus] = useState<LoadStatus>('loading')
  const [healthStatus, setHealthStatus] = useState<LoadStatus>('loading')
  const [metricsStatus, setMetricsStatus] = useState<LoadStatus>('loading')
  const [refreshingEvidence, setRefreshingEvidence] = useState(false)
  const [selected, setSelected] = useState<Story | null>(null)
  const [selectedImpressionId, setSelectedImpressionId] = useState('')
  const [workspace, setWorkspace] = useState<Workspace>('reader')
  const [studioPage, setStudioPage] = useState<StudioPage>('overview')
  const dialogRef = useRef<HTMLDialogElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const feedRequest = useRef(0)
  const previousRoute = useRef('reader')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadFeed = useCallback(async () => {
    const requestId = ++feedRequest.current
    setBusy(true); setError('')
    const apiTab = tab === 'headlines' ? 'trending' : 'for-you'
    try {
      const response = await fetch(`${API}/api/feed?profile_id=${profileId}&tab=${apiTab}&category=${category}&limit=10`)
      if (!response.ok) throw new Error('Could not load the news feed.')
      const nextFeed = await response.json()
      if (requestId === feedRequest.current) setFeed(nextFeed)
    } catch {
      if (requestId === feedRequest.current) setError('The NewsRank API is not responding. Start the backend and try again.')
    } finally {
      if (requestId === feedRequest.current) setBusy(false)
    }
  }, [profileId, tab, category])

  const refreshStudioEvidence = useCallback(async () => {
    setRefreshingEvidence(true)
    setResultsStatus('loading'); setHealthStatus('loading'); setMetricsStatus('loading')
    const [resultsResponse, healthResponse, metricsResponse] = await Promise.allSettled([
      fetchJson<Results>('/api/results'),
      fetchJson<Health>('/api/health'),
      fetchJson<Metrics>('/api/metrics'),
    ])
    if (resultsResponse.status === 'fulfilled') { setResults(resultsResponse.value); setResultsStatus('ready') }
    else { setResults(null); setResultsStatus('error') }
    if (healthResponse.status === 'fulfilled') { setHealth(healthResponse.value); setHealthStatus('ready') }
    else { setHealth(null); setHealthStatus('error') }
    if (metricsResponse.status === 'fulfilled') { setMetrics(metricsResponse.value); setMetricsStatus('ready') }
    else { setMetrics(null); setMetricsStatus('error') }
    setRefreshingEvidence(false)
  }, [])

  useEffect(() => {
    fetch(`${API}/api/profiles`).then((r) => r.json()).then(setProfiles).catch(() => setError('The NewsRank API is not responding.'))
    void refreshStudioEvidence()
  }, [refreshStudioEvidence])
  useEffect(() => { void loadFeed() }, [loadFeed])
  useEffect(() => {
    if (selected && dialogRef.current && !dialogRef.current.open) dialogRef.current.showModal()
  }, [selected])

  const routeKey = workspace === 'studio' ? `studio-${studioPage}` : 'reader'
  useEffect(() => {
    if (previousRoute.current !== routeKey) headingRef.current?.focus()
    previousRoute.current = routeKey
  }, [routeKey])

  async function openStory(story: Story) {
    setSelectedImpressionId(feed?.impression_id || '')
    setSelected(story); setNotice('')
    try {
      const response = await sendStoryEvent(story.id, 'preview_open', feed?.impression_id)
      if (!response.ok) throw new Error('The API rejected the preview event.')
      setNotice('Preview opening recorded in this profile’s history. This does not mean the story was read.')
      void loadFeed()
    } catch { setNotice('This preview is still available, but its history update could not be recorded.') }
  }

  function sendStoryEvent(articleId: string, eventType: 'preview_open' | 'publisher_click', impressionId?: string) {
    if (!impressionId) return Promise.reject(new Error('No feed impression is available.'))
    return fetch(`${API}/api/events`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ event_id: crypto.randomUUID(), impression_id: impressionId, profile_id: profileId, article_id: articleId, event_type: eventType }),
      keepalive: eventType === 'publisher_click',
    })
  }

  const profile = profiles.find((item) => item.id === profileId)
  const stories = feed?.articles || []
  const featured = stories[0]
  const isLive = feed?.source_mode === 'live' || feed?.source_mode === 'live_cached'
  const sourceLabel = getSourceLabel(feed?.source_mode)

  if (workspace === 'studio') return <ModelStudio
    page={studioPage}
    setPage={setStudioPage}
    onOpenReader={() => setWorkspace('reader')}
    onRefresh={() => void refreshStudioEvidence()}
    refreshing={refreshingEvidence}
    headingRef={headingRef}
    feed={feed}
    results={results}
    resultsStatus={resultsStatus}
    health={health}
    healthStatus={healthStatus}
    metrics={metrics}
    metricsStatus={metricsStatus}
  />

  return (
    <div className="page-shell">
      <div className="topline"><span>THE DAILY BRIEF</span><span>{sourceLabel}</span><span className="edition">Publisher links stay with original reporting</span></div>
      <header className="masthead">
        <a href="#top" className="wordmark"><span className="mark">N</span>NewsRank<span className="wordmark-dot">.</span></a>
        <nav className="main-nav" aria-label="Reader navigation">
          <button aria-pressed={tab === 'for-you'} className={tab === 'for-you' ? 'active' : ''} onClick={() => setTab('for-you')}>For You</button>
          <button aria-pressed={tab === 'headlines'} className={tab === 'headlines' ? 'active' : ''} onClick={() => setTab('headlines')}>Headlines</button>
        </nav>
        <div className="profile-wrap">
          <label className="profile-label" htmlFor="profile-select">READING AS</label>
          <div className="select-frame"><select id="profile-select" value={profileId} onChange={(e) => setProfileId(e.target.value)}>
            {profiles.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            {!profiles.length && <option value="technology">Technology reader</option>}
          </select><ChevronDown size={15} aria-hidden="true" /></div>
        </div>
        <button className="studio-launch" onClick={() => setWorkspace('studio')}><FlaskConical size={16} /><span className="studio-long">Model Studio</span><span className="studio-short">Studio</span></button>
      </header>

      <main id="top">
        <nav className="category-nav" aria-label="News categories">
          {categories.map((item) => <button key={item} type="button" aria-pressed={category === item} className={category === item ? 'active' : ''} onClick={() => setCategory(item)}>{item === 'all' ? 'All' : item[0].toUpperCase() + item.slice(1)}</button>)}
        </nav>
        <section className="welcome-row">
          <div><div className="eyebrow"><span className="eyebrow-line" />{tab === 'headlines' ? isLive ? 'PUBLISHER HEADLINES' : 'DEMO POPULARITY' : 'YOUR PERSONAL EDITION'}</div>
            <h1 ref={headingRef} tabIndex={-1}>{tab === 'headlines' ? isLive ? <>What’s in the<br /><em>headlines.</em></> : <>Popular in the<br /><em>demo catalog.</em></> : <>A little more<br /><em>your kind of news.</em></>}</h1>
            <p className="welcome-copy">{tab === 'headlines'
              ? isLive ? 'Headlines follow the provider’s ordering; this view does not measure NewsRank reader popularity.' : 'Sample popularity order for the original demo catalog.'
              : 'A mix of publisher headlines and original sample stories for this local reader profile.'}</p>
          </div>
          <aside className="profile-note"><div className="profile-avatar" aria-hidden="true">{profileId === 'sports' ? 'S' : profileId === 'new' ? 'N' : 'T'}</div>
            <div><div className="profile-note-label">CURRENT READER</div><strong>{profile?.name || 'Technology reader'}</strong><p>{profile?.description || 'Demo profile'}</p></div>
          </aside>
        </section>

        {error && <div className="state-card error-state" role="alert"><strong>Feed unavailable</strong><p>{error}</p><button className="text-button" onClick={() => void loadFeed()}>Try again <ArrowUpRight size={15} /></button></div>}
        {busy && !error && <div className="state-card loading-state" role="status"><LoaderCircle className="spin" size={20} /><span>Gathering your stories…</span></div>}
        {!busy && !error && !stories.length && <div className="state-card"><strong>No stories yet</strong><p>There are no articles available for this profile.</p></div>}
        {!busy && !error && feed && <SourceNotice feed={feed} />}

        {!busy && !error && featured && <>
          <div className="section-kicker"><span>{tab === 'headlines' ? isLive ? 'HEADLINES' : 'DEMO POPULARITY' : 'THE LEAD'}</span><span className="section-rule" /><span>01 — {String(stories.length).padStart(2, '0')}</span></div>
          <button className="feature-card" onClick={() => void openStory(featured)} aria-label={`Preview story: ${featured.title}`}>
            <div className={`story-art art-${featured.tone}${featured.image_url ? ' has-image' : ''}`} aria-hidden="true">{featured.image_url && <img className="article-image" src={featured.image_url} alt="" referrerPolicy="strict-origin-when-cross-origin" onError={(event) => { event.currentTarget.style.display = 'none'; event.currentTarget.parentElement?.classList.remove('has-image') }}/>}<span className="art-orbit orbit-one"/><span className="art-orbit orbit-two"/><span className="art-symbol">{toneGlyph[featured.tone] || '✳'}</span><span className="art-caption">{isLive ? <>PUBLISHER<br />HEADLINE</> : <>ORIGINAL<br />DEMO STORY</>}</span></div>
            <div className="feature-copy"><div className="story-meta"><span className="category-pill">{featured.category}</span><span>{featured.subcategory}</span><span className="meta-sep">·</span>{featured.source_name ? <span>{formatDate(featured.published_at)}</span> : <span><Clock3 size={13} aria-hidden="true" /> {featured.minutes} min read</span>}</div>
              <div className="feature-label">{featured.source_name ? `FROM ${featured.source_name}` : 'ORIGINAL NEWSRANK SAMPLE'}</div><h2>{featured.title}</h2><p>{featured.summary || 'Open the publisher’s original report for details.'}</p>
              <div className="story-bottom"><span className="byline">{featured.source_name ? <>{featured.source_name} · {formatDate(featured.published_at)}</> : 'Original NewsRank demo story'}</span><span className="read-link">Preview story <ArrowUpRight size={15} aria-hidden="true" /></span></div>
              <span className="recommendation"><Bookmark size={12} aria-hidden="true" /> {featured.reason}</span>
            </div>
          </button>

          <div className="grid-heading"><div><span className="eyebrow-line" /><h2>More to explore</h2></div><span>STORIES FOR YOUR NEXT READ</span></div>
          <section className="story-grid" aria-label="More stories">
            {stories.slice(1).map((story, index) => <button className="story-card" key={story.id} onClick={() => void openStory(story)} aria-label={`Preview story: ${story.title}`}>
              <div className={`card-art art-${story.tone}${story.image_url ? ' has-image' : ''}`} aria-hidden="true">{story.image_url && <img className="article-image" src={story.image_url} alt="" loading="lazy" referrerPolicy="strict-origin-when-cross-origin" onError={(event) => { event.currentTarget.style.display = 'none'; event.currentTarget.parentElement?.classList.remove('has-image') }}/>}<span className="card-art-number">0{index + 2}</span><span className="card-art-symbol">{toneGlyph[story.tone] || '✳'}</span></div>
              <div className="story-meta"><span className="category-pill">{story.category}</span><span>{story.source_name || story.subcategory}</span></div>
              <h3>{story.title}</h3><p>{story.summary}</p>
              <div className="card-footer"><span>{story.source_name ? formatDate(story.published_at) : 'ORIGINAL DEMO STORY'}</span><span className="card-arrow" aria-hidden="true"><ArrowUpRight size={15} /></span></div>
              <span className="recommendation card-reason"><Bookmark size={12} aria-hidden="true" /> {story.reason}</span>
            </button>)}
          </section>
          <div className="feed-footer"><span className="footer-spark" aria-hidden="true">✳</span><div><strong>Your feed adapts to your interactions.</strong><span>Preview openings and publisher-link clicks update this local profile. Neither means the story was read.</span></div><span className="footer-history">{feed?.history_count || 0} INTERACTIONS <ArrowDownRight size={15} aria-hidden="true" /></span></div>
        </>}
      </main>
      <footer className="site-footer"><a href="#top" className="wordmark footer-wordmark"><span className="mark">N</span>NewsRank<span className="wordmark-dot">.</span></a><span>Publisher links stay attached to their original reporting.</span><span>LOCAL DEMO PROFILES · PREVIEW OPENS RECORDED</span></footer>

      {selected && <dialog ref={dialogRef} className="article-modal" aria-labelledby="modal-title"
        onCancel={(event) => { event.preventDefault(); setSelected(null) }}
        onClick={(event) => event.target === event.currentTarget && setSelected(null)}>
          <button autoFocus className="modal-close icon-button" aria-label="Close story preview" onClick={() => setSelected(null)}><X size={19} /></button>
          <div className={`modal-art art-${selected.tone}${selected.image_url ? ' has-image' : ''}`} aria-hidden="true">{selected.image_url && <img className="article-image" src={selected.image_url} alt="" loading="lazy" referrerPolicy="strict-origin-when-cross-origin" onError={(event) => { event.currentTarget.style.display = 'none'; event.currentTarget.parentElement?.classList.remove('has-image') }}/>}<span className="art-orbit orbit-one"/><span className="art-orbit orbit-two"/><span className="art-symbol">{toneGlyph[selected.tone] || '✳'}</span></div>
          <div className="modal-content"><div className="story-meta"><span className="category-pill">{selected.category}</span><span>{selected.source_name || selected.subcategory}</span>{selected.published_at && <><span>·</span><span>{formatDate(selected.published_at)}</span></>}</div><h2 id="modal-title">{selected.title}</h2>{selected.summary && <p className="modal-summary">{selected.summary}</p>}<div className="modal-byline">{selected.source_name ? `Publisher: ${selected.source_name}` : 'Original NewsRank demo story'}</div>
            <div className="modal-divider"/><p className="article-body">{selected.url
              ? `This is a preview of a headline supplied through ${selected.provider_name || 'a news provider'}. NewsRank links to the publisher’s original report and does not independently fact-check it. Preview openings and publisher-link clicks are logged as separate interactions; neither proves the article was read.`
              : 'This is an original sample story for the NewsRank demo, not reporting from a publisher. Opening the preview can update local profile history; this sample has no publisher link.'}</p>
            {notice && <div className="saved-notice" role="status">{notice}</div>}
            {selected.url
              ? <a className="source-button" href={selected.url} target="_blank" rel="noopener noreferrer" onClick={() => { void sendStoryEvent(selected.id, 'publisher_click', selectedImpressionId) }}>Open original article at {selected.source_name || 'publisher'} <ExternalLink size={14} aria-hidden="true" /></a>
              : <button className="source-button" onClick={() => setSelected(null)}>Close preview <X size={14} aria-hidden="true" /></button>}
          </div>
      </dialog>}
    </div>
  )
}

function ModelStudio({
  page, setPage, onOpenReader, onRefresh, refreshing, headingRef, feed, results, resultsStatus,
  health, healthStatus, metrics, metricsStatus,
}: {
  page: StudioPage; setPage: (page: StudioPage) => void; onOpenReader: () => void; onRefresh: () => void; refreshing: boolean
  headingRef: RefObject<HTMLHeadingElement>; feed: Feed | null; results: Results | null; resultsStatus: LoadStatus
  health: Health | null; healthStatus: LoadStatus; metrics: Metrics | null; metricsStatus: LoadStatus
}) {
  const title = page === 'overview' ? 'Model overview' : page === 'evaluations' ? 'Offline evaluations' : 'Serving health'
  const description = page === 'overview'
    ? 'A read-only view of the current feed state and API evidence.'
    : page === 'evaluations'
      ? 'Measured ranking results from the local offline evaluation, when available.'
      : 'Current API health response and in-process request measurements.'
  const sourceLabel = getSourceLabel(feed?.source_mode)
  const apiHealth = healthStatus === 'loading' ? 'Checking' : healthStatus === 'error' ? 'Unavailable' : health?.status === 'ok' ? 'Reachable' : 'Status not reported'
  const artifactStatus = healthStatus === 'loading' ? 'Checking' : healthStatus === 'error' ? 'Unavailable' : health?.model_loaded === true ? 'Loaded and validated' : health?.model?.status === 'invalid' ? 'Rejected' : health?.model?.status === 'missing' ? 'No artifact' : 'Not reported'
  const evaluationStatus = getEvaluationLabel(resultsStatus, results)

  return <div className="studio-shell">
    <aside className="studio-rail">
      <a href="#studio" className="wordmark studio-wordmark"><span className="mark">N</span>NewsRank<span className="wordmark-dot">.</span></a>
      <div className="studio-brand-label">MODEL STUDIO</div>
      <div className="studio-nav-label">WORKSPACE</div>
      <nav className="studio-nav" aria-label="Model Studio navigation">
        {studioPages.map(({ id, label, icon: Icon }) => <button key={id} className={page === id ? 'active' : ''} aria-current={page === id ? 'page' : undefined} onClick={() => setPage(id)}><Icon size={17} aria-hidden="true" /><span>{label}</span></button>)}
      </nav>
      <div className="rail-note"><span className="rail-status-dot" />LOCAL EVIDENCE VIEW<p>Evaluation and serving evidence are shown only when the API provides them.</p></div>
    </aside>
    <div className="studio-main-column">
      <header className="studio-topbar"><div><span>Model Studio</span><span aria-hidden="true">›</span><strong>{studioPages.find((item) => item.id === page)?.label}</strong></div><button className="reader-return" onClick={onOpenReader}>Open Reader <ExternalLink size={14} aria-hidden="true" /></button></header>
      <main className="studio-content" id="studio">
        <div className="studio-page-head">
          <div><div className="eyebrow"><span className="eyebrow-line" />RECOMMENDATION WORKSPACE</div><h1 ref={headingRef} tabIndex={-1}>{title}</h1><p>{description}</p></div>
          <button className="studio-refresh" onClick={onRefresh} disabled={refreshing}><Activity size={15} aria-hidden="true" />{refreshing ? 'Refreshing…' : 'Refresh evidence'}</button>
        </div>

        {page === 'overview' && <>
          <div className="evidence-banner"><Info size={17} aria-hidden="true" /><span><strong>Evidence boundary.</strong> Health verifies the local model artifact and feature contract. The learned ranker remains disabled for live headlines; metrics are process-local request samples.</span></div>
          <section className="studio-stat-grid" aria-label="Current system evidence">
            <StudioStat icon={Activity} label="Reader source" value={feed ? sourceLabel : 'Not available'} detail={feed?.source_message || 'Load a reader feed to show its source state.'} />
            <StudioStat icon={Server} label="API health" value={apiHealth} detail={healthStatus === 'ready' ? `Health endpoint status: ${health?.status || 'not reported'}.` : healthStatus === 'error' ? 'The health endpoint could not be reached.' : 'Requesting the health endpoint.'} />
            <StudioStat icon={ShieldCheck} label="Validated ranker artifact" value={artifactStatus} detail={health?.model?.reason ? `Fallback reason: ${health.model.reason}.` : health?.model?.artifact_id ? `Artifact ${health.model.artifact_id.slice(0, 12)}… · demo catalog only.` : 'No artifact is available; the deterministic fallback keeps the demo feed working.'} />
            <StudioStat icon={BarChart3} label="Offline evaluation" value={evaluationStatus} detail={results?.message || 'Reported separately from live-feed behavior.'} />
          </section>
          <section className="studio-panel studio-overview-panel"><div className="studio-panel-head"><div><h2>Request measurements</h2><p>Observed by the current API process.</p></div><span className="evidence-tag">LIVE API RESPONSE</span></div><MetricCards metrics={metrics} status={metricsStatus} /></section>
          <div className="studio-two-col">
            <section className="studio-panel"><div className="studio-panel-head"><div><h2>Current reader source</h2><p>State from the active feed response.</p></div></div><SourceSummary feed={feed} /></section>
            <section className="studio-panel"><div className="studio-panel-head"><div><h2>What this view can confirm</h2><p>Boundaries of the connected endpoints.</p></div></div><ul className="studio-facts"><li>The feed response identifies live, cached, demo, or unavailable source state.</li><li>Evaluation results come from the local MIND-small report, if present.</li><li>Health validates artifact load and feature contract; no per-request ranking trace is exposed yet.</li></ul></section>
          </div>
        </>}

        {page === 'evaluations' && <>
          <div className="evidence-banner"><Info size={17} aria-hidden="true" /><span>Offline logged-impression metrics describe this evaluation scope. They do not establish live-feed quality or causal online lift.</span></div>
          {resultsStatus === 'loading' && <div className="studio-empty" role="status"><LoaderCircle className="spin" size={20} /><div><strong>Checking for measured results</strong><p>Reading the local evaluation report.</p></div></div>}
          {resultsStatus === 'error' && <div className="studio-empty" role="alert"><strong>Evaluation unavailable</strong><p>The results endpoint could not be reached.</p></div>}
          {resultsStatus === 'ready' && (results?.status === 'error' || !results?.available) && <div className="studio-empty"><strong>{results?.status === 'error' ? 'Evaluation unavailable' : 'Evaluation not run yet'}</strong><p>{results?.message || 'No measured evaluation report is available.'}</p></div>}
          {resultsStatus === 'ready' && results?.available && <>
            <div className="studio-stat-grid evaluation-stat-grid">
              <StudioStat icon={BarChart3} label="Dataset" value={results.dataset || 'MIND-small'} detail="Offline research evaluation." />
              <StudioStat icon={Activity} label="Holdout impressions" value={results.holdout_impressions?.toLocaleString() ?? '—'} detail="Count from the attached evaluation report." />
            </div>
            <section className="studio-panel"><div className="studio-panel-head"><div><h2>Ranking comparison</h2><p>Values are read from the measured results file.</p></div></div><ResultTable results={results} /></section>
          </>}
        </>}

        {page === 'serving' && <>
          <div className="evidence-banner"><Info size={17} aria-hidden="true" /><span>The API reports validated model readiness and a process-local rolling latency summary. It does not expose per-request ranking traces or source freshness timestamps.</span></div>
          <section className="studio-stat-grid">
            <StudioStat icon={Server} label="API health" value={apiHealth} detail={healthStatus === 'ready' ? `Health endpoint status: ${health?.status || 'not reported'}.` : healthStatus === 'error' ? 'The health endpoint could not be reached.' : 'Requesting the health endpoint.'} />
            <StudioStat icon={ShieldCheck} label="Validated ranker artifact" value={artifactStatus} detail={health?.model?.live_ranker_reason || 'Live headlines use the qualified baseline path only.'} />
            <StudioStat icon={Activity} label="Current reader source" value={feed ? sourceLabel : 'Not available'} detail="Taken from the currently loaded feed response." />
            <StudioStat icon={BarChart3} label="Request sample count" value={metricsStatus === 'ready' && metrics?.requests != null ? metrics.requests.toLocaleString() : '—'} detail={metricsStatus === 'error' ? 'Metrics endpoint unavailable.' : 'In-process samples, up to the API’s rolling buffer limit.'} />
          </section>
          <section className="studio-panel"><div className="studio-panel-head"><div><h2>Latency samples</h2><p>Percentiles returned by <code>/api/metrics</code>.</p></div><span className="evidence-tag">PROCESS LOCAL</span></div><MetricCards metrics={metrics} status={metricsStatus} /></section>
          <section className="studio-panel"><div className="studio-panel-head"><div><h2>Feed source state</h2><p>Current response only; no separate source refresh endpoint is connected.</p></div></div><SourceSummary feed={feed} /></section>
        </>}
      </main>
    </div>
  </div>
}

function StudioStat({ icon: Icon, label, value, detail }: { icon: typeof Activity; label: string; value: string; detail: string }) {
  return <article className="studio-stat"><div className="studio-stat-top"><span>{label}</span><Icon size={17} aria-hidden="true" /></div><strong>{value}</strong><p>{detail}</p></article>
}

function MetricCards({ metrics, status }: { metrics: Metrics | null; status: LoadStatus }) {
  if (status === 'error') return <div className="inline-empty" role="alert">Metrics endpoint unavailable.</div>
  if (status === 'loading') return <div className="inline-empty" role="status"><LoaderCircle className="spin" size={17} /> Loading request measurements…</div>
  return <div className="measurement-grid">
    <div><span>Requests in buffer</span><strong>{metrics?.requests?.toLocaleString() ?? '—'}</strong></div>
    <div><span>p50 latency</span><strong>{formatMilliseconds(metrics?.p50_ms)}</strong></div>
    <div><span>p95 latency</span><strong>{formatMilliseconds(metrics?.p95_ms)}</strong></div>
  </div>
}

function SourceSummary({ feed }: { feed: Feed | null }) {
  if (!feed) return <div className="inline-empty">Feed source is not available until the reader feed loads.</div>
  return <div className={`source-summary source-${feed.source_mode}`}>
    <div className="source-summary-title"><span className="source-indicator" /><strong>{getSourceLabel(feed.source_mode)}</strong></div>
    <p>{feed.source_message}</p>
    <p><strong>Ranking mode:</strong> {feed.ranking_mode || 'Not reported'}{feed.ranking_fallback_reason ? ` · ${feed.ranking_fallback_reason}` : ''}</p>
  </div>
}

function SourceNotice({ feed }: { feed: Feed }) {
  return <div className={`source-notice source-${feed.source_mode}`} role="status"><span className="source-status-label">{getSourceLabel(feed.source_mode)}</span><span>{feed.source_message}</span></div>
}

function getSourceLabel(mode?: Feed['source_mode']) {
  if (mode === 'live') return 'Live publisher headlines'
  if (mode === 'live_cached') return 'Cached headlines · live sources unavailable'
  if (mode === 'demo') return 'Original demo stories'
  if (mode === 'unavailable') return 'Sample stories · publisher source unavailable'
  return 'Checking feed source'
}

function getEvaluationLabel(status: LoadStatus, results: Results | null) {
  if (status === 'loading') return 'Checking'
  if (status === 'error' || results?.status === 'error') return 'Unavailable'
  if (results?.available) return 'Report available'
  return 'Not run yet'
}

async function fetchJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API}${path}`)
  if (!response.ok) throw new Error(`Request failed: ${path}`)
  return response.json()
}

function formatDate(value?: string) {
  if (!value) return 'Recent'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Recent' : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function formatMilliseconds(value?: number | null) {
  return value == null ? '—' : `${value.toFixed(2)} ms`
}

function ResultTable({ results }: { results: Results }) {
  const models = results.models || {}
  const popularity = models.recent_popularity
  const rows = [
    ['Recent popularity', popularity], ['TF-IDF similarity', models.tfidf_similarity], ['LightGBM LambdaRank', models.lightgbm_lambdarank],
  ] as const
  return <div className="results-table-wrap"><div className="results-table-caption"><span>HELD-OUT IMPRESSIONS</span><strong>{results.holdout_impressions?.toLocaleString() ?? '—'}</strong></div>
    <div className="table-scroll"><table><thead><tr><th>RANKER</th><th>nDCG@10</th><th>MRR</th><th>Δ nDCG</th></tr></thead><tbody>
      {rows.map(([label, metric]) => <tr key={label}><td>{label}{label === 'LightGBM LambdaRank' && <span className="table-tag">MODEL</span>}</td><td>{metric?.ndcg_at_10?.toFixed(3) ?? '—'}</td><td>{metric?.mrr?.toFixed(3) ?? '—'}</td><td>{label === 'Recent popularity' || metric?.ndcg_at_10 == null || popularity?.ndcg_at_10 == null ? '—' : `${metric.ndcg_at_10 - popularity.ndcg_at_10 >= 0 ? '+' : ''}${(metric.ndcg_at_10 - popularity.ndcg_at_10).toFixed(3)}`}</td></tr>)}
    </tbody></table></div><p className="results-footnote">{results.dataset || 'MIND-small'} · offline replay · measured results do not show online outcomes</p>
  </div>
}
