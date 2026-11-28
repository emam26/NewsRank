import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowDownRight, ArrowUpRight, Bookmark, ChevronDown, Clock3, ExternalLink, LoaderCircle, X } from 'lucide-react'

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'

type Story = {
  id: string; category: string; subcategory: string; title: string; summary: string
  byline: string; minutes: number; tone: string; reason: string
}
type Profile = { id: string; name: string; description: string; history_count: number }
type Feed = { profile_id: string; tab: string; history_count: number; fallback: boolean; articles: Story[] }
type ResultModel = { ndcg_at_10: number | null; mrr: number | null }
type Results = { available: boolean; status?: 'not_run' | 'error' | 'ready'; dataset?: string; holdout_impressions?: number; models?: Record<string, ResultModel>; message?: string }

const toneGlyph: Record<string, string> = {
  violet: '✳', blue: '◈', slate: '⌘', cyan: '⌁', green: '◉', lime: '✦', orange: '◌', red: '✴', amber: '◍', gold: '◇', indigo: '✧', rose: '✳',
}

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [profileId, setProfileId] = useState('technology')
  const [tab, setTab] = useState<'for-you' | 'trending'>('for-you')
  const [feed, setFeed] = useState<Feed | null>(null)
  const [results, setResults] = useState<Results | null>(null)
  const [resultsStatus, setResultsStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [selected, setSelected] = useState<Story | null>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const feedRequest = useRef(0)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadFeed = useCallback(async () => {
    const requestId = ++feedRequest.current
    setBusy(true); setError('')
    try {
      const response = await fetch(`${API}/api/feed?profile_id=${profileId}&tab=${tab}&limit=10`)
      if (!response.ok) throw new Error('Could not load the news feed.')
      const nextFeed = await response.json()
      if (requestId === feedRequest.current) setFeed(nextFeed)
    } catch {
      if (requestId === feedRequest.current) setError('The NewsRank API is not responding. Start the backend and try again.')
    } finally {
      if (requestId === feedRequest.current) setBusy(false)
    }
  }, [profileId, tab])

  useEffect(() => {
    fetch(`${API}/api/profiles`).then((r) => r.json()).then(setProfiles).catch(() => setError('The NewsRank API is not responding.'))
    fetch(`${API}/api/results`).then((r) => {
      if (!r.ok) throw new Error('Could not load evaluation results.')
      return r.json()
    }).then((data) => { setResults(data); setResultsStatus('ready') }).catch(() => setResultsStatus('error'))
  }, [])
  useEffect(() => { void loadFeed() }, [loadFeed])
  useEffect(() => {
    if (selected && dialogRef.current && !dialogRef.current.open) dialogRef.current.showModal()
  }, [selected])

  async function openStory(story: Story) {
    setSelected(story); setNotice('')
    try {
      const response = await fetch(`${API}/api/articles/${story.id}/click`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile_id: profileId }),
      })
      if (!response.ok) throw new Error('The API rejected the click.')
      setNotice('Added to this profile’s reading history.')
      void loadFeed()
    } catch { setNotice('Could not save this click. The story is still open.') }
  }

  const profile = profiles.find((item) => item.id === profileId)
  const stories = feed?.articles || []
  const featured = stories[0]

  return (
    <div className="page-shell">
      <div className="topline"><span>THE DAILY BRIEF</span><span>Independent reading, shaped around you</span><span className="edition">EDITION NO. 024</span></div>
      <header className="masthead">
        <a href="#top" className="wordmark"><span className="mark">N</span>NewsRank<span className="wordmark-dot">.</span></a>
        <nav className="main-nav" aria-label="Main navigation">
          <button aria-pressed={tab === 'for-you'} className={tab === 'for-you' ? 'active' : ''} onClick={() => setTab('for-you')}>For You</button>
          <button aria-pressed={tab === 'trending'} className={tab === 'trending' ? 'active' : ''} onClick={() => setTab('trending')}>Trending <span className="live-dot" /></button>
        </nav>
        <div className="profile-wrap">
          <span className="profile-label">READING AS</span>
          <div className="select-frame"><select aria-label="Select a reader profile" value={profileId} onChange={(e) => setProfileId(e.target.value)}>
            {profiles.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            {!profiles.length && <option value="technology">Technology reader</option>}
          </select><ChevronDown size={15} /></div>
        </div>
      </header>

      <main id="top">
        <section className="welcome-row">
          <div><div className="eyebrow"><span className="eyebrow-line" />{tab === 'trending' ? 'THE STORIES MOVING TODAY' : 'YOUR PERSONAL EDITION'}</div>
            <h1>{tab === 'trending' ? <>What readers<br /><em>are following.</em></> : <>A little more<br /><em>your kind of news.</em></>}</h1>
            <p className="welcome-copy">{tab === 'trending' ? 'A fresh look at the stories people are reading right now.' : 'A thoughtful mix of stories, tuned to what catches your eye.'}</p>
          </div>
          <aside className="profile-note"><div className="profile-avatar">{profileId === 'sports' ? 'S' : profileId === 'new' ? 'N' : 'T'}</div>
            <div><div className="profile-note-label">CURRENT READER</div><strong>{profile?.name || 'Technology reader'}</strong><p>{profile?.description || 'Demo profile'}</p></div>
          </aside>
        </section>

        {error && <div className="state-card error-state" role="alert"><strong>Feed unavailable</strong><p>{error}</p><button className="text-button" onClick={() => void loadFeed()}>Try again <ArrowUpRight size={15} /></button></div>}
        {busy && !error && <div className="state-card loading-state"><LoaderCircle className="spin" size={20} /><span>Gathering your stories…</span></div>}
        {!busy && !error && !stories.length && <div className="state-card"><strong>No stories yet</strong><p>There are no articles available for this profile.</p></div>}

        {!busy && !error && featured && <>
          <div className="section-kicker"><span>{tab === 'trending' ? 'TRENDING NOW' : 'THE LEAD'}</span><span className="section-rule" /><span>01 — 10</span></div>
          <button className="feature-card" onClick={() => void openStory(featured)}>
            <div className={`story-art art-${featured.tone}`} aria-hidden="true"><span className="art-orbit orbit-one"/><span className="art-orbit orbit-two"/><span className="art-symbol">{toneGlyph[featured.tone] || '✳'}</span><span className="art-caption">FIELD NOTES<br />2025 / 2026</span></div>
            <div className="feature-copy"><div className="story-meta"><span className="category-pill">{featured.category}</span><span>{featured.subcategory}</span><span className="meta-sep">·</span><span><Clock3 size={13} /> {featured.minutes} min read</span></div>
              <div className="feature-label">TODAY’S LEAD STORY</div><h2>{featured.title}</h2><p>{featured.summary}</p>
              <div className="story-bottom"><span className="byline">By {featured.byline}</span><span className="read-link">Read story <ArrowUpRight size={15} /></span></div>
              <span className="recommendation"><Bookmark size={12} /> {featured.reason}</span>
            </div>
          </button>

          <div className="grid-heading"><div><span className="eyebrow-line" /><h2>More to explore</h2></div><span>CURATED FOR YOUR NEXT READ</span></div>
          <section className="story-grid" aria-label="More stories">
            {stories.slice(1).map((story, index) => <button className="story-card" key={story.id} onClick={() => void openStory(story)}>
              <div className={`card-art art-${story.tone}`} aria-hidden="true"><span className="card-art-number">0{index + 2}</span><span className="card-art-symbol">{toneGlyph[story.tone] || '✳'}</span></div>
              <div className="story-meta"><span className="category-pill">{story.category}</span><span>{story.subcategory}</span></div>
              <h3>{story.title}</h3><p>{story.summary}</p>
              <div className="card-footer"><span>{story.minutes} MIN READ</span><span className="card-arrow"><ArrowUpRight size={15} /></span></div>
              <span className="recommendation card-reason"><Bookmark size={12} /> {story.reason}</span>
            </button>)}
          </section>
          <div className="feed-footer"><span className="footer-spark">✳</span><div><strong>Your feed learns as you read.</strong><span>Opening a story updates this profile’s recommendations.</span></div><span className="footer-history">{feed?.history_count || 0} STORIES IN HISTORY <ArrowDownRight size={15} /></span></div>
        </>}

        <section className="results-panel">
          <div className="results-intro"><div className="eyebrow"><span className="eyebrow-line" />MODEL RESULTS</div><h2>Does personalization<br /><em>move the needle?</em></h2><p>Offline ranking evidence from the MIND-small news dataset.</p></div>
          {resultsStatus === 'loading' ? <div className="results-empty" role="status"><span className="results-icon">↗</span><strong>Loading evaluation</strong><p>Checking for measured MIND-small results.</p></div>
            : resultsStatus === 'error' || results?.status === 'error' ? <div className="results-empty" role="alert"><span className="results-icon">!</span><strong>Evaluation unavailable</strong><p>{results?.message || 'Could not load the evaluation output from the API.'}</p></div>
              : results?.available ? <ResultTable results={results} />
                : <div className="results-empty"><span className="results-icon">↗</span><strong>Evaluation not run yet</strong><p>{results?.message || 'Add the licensed MIND-small files and run the evaluation pipeline to see measured scores here.'}</p></div>}
        </section>
      </main>
      <footer className="site-footer"><a href="#top" className="wordmark footer-wordmark"><span className="mark">N</span>NewsRank<span className="wordmark-dot">.</span></a><span>Built for curious readers and careful ranking.</span><span>DEMO PROFILES · LOCAL INTERACTIONS</span></footer>

      {selected && <dialog ref={dialogRef} className="article-modal" aria-labelledby="modal-title"
        onCancel={(event) => { event.preventDefault(); setSelected(null) }}
        onClick={(event) => event.target === event.currentTarget && setSelected(null)}>
          <button autoFocus className="modal-close icon-button" aria-label="Close article" onClick={() => setSelected(null)}><X size={19} /></button>
          <div className={`modal-art art-${selected.tone}`}><span className="art-orbit orbit-one"/><span className="art-orbit orbit-two"/><span className="art-symbol">{toneGlyph[selected.tone] || '✳'}</span></div>
          <div className="modal-content"><div className="story-meta"><span className="category-pill">{selected.category}</span><span>{selected.subcategory}</span><span>·</span><span>{selected.minutes} min read</span></div><h2 id="modal-title">{selected.title}</h2><p className="modal-summary">{selected.summary}</p><div className="modal-byline">By {selected.byline} <span>·</span> NewsRank Desk</div>
            <div className="modal-divider"/><p className="article-body">This sample story is part of the NewsRank demo catalog. In a live newsroom, this space would hold the full article and its source details. Here, opening the story records a click for <strong>{profile?.name || 'this reader'}</strong> so the next feed can respond to that interest.</p>
            {notice && <div className="saved-notice" role="status">{notice}</div>}
            <button className="source-button" onClick={() => setSelected(null)}>Back to your feed <ExternalLink size={14} /></button>
          </div>
      </dialog>}
    </div>
  )
}

function ResultTable({ results }: { results: Results }) {
  const models = results.models || {}
  const popularity = models.recent_popularity
  const rows = [
    ['Recent popularity', popularity], ['TF-IDF similarity', models.tfidf_similarity], ['LightGBM LambdaRank', models.lightgbm_lambdarank],
  ] as const
  return <div className="results-table-wrap"><div className="results-table-caption"><span>HELD-OUT IMPRESSIONS</span><strong>{(results.holdout_impressions || 0).toLocaleString()}</strong></div>
    <table><thead><tr><th>RANKER</th><th>nDCG@10</th><th>MRR</th><th>Δ nDCG</th></tr></thead><tbody>
      {rows.map(([label, metric]) => <tr key={label}><td>{label}{label === 'LightGBM LambdaRank' && <span className="table-tag">MODEL</span>}</td><td>{metric?.ndcg_at_10?.toFixed(3) ?? '—'}</td><td>{metric?.mrr?.toFixed(3) ?? '—'}</td><td>{label === 'Recent popularity' || metric?.ndcg_at_10 == null || popularity?.ndcg_at_10 == null ? '—' : `${metric.ndcg_at_10 - popularity.ndcg_at_10 >= 0 ? '+' : ''}${(metric.ndcg_at_10 - popularity.ndcg_at_10).toFixed(3)}`}</td></tr>)}
    </tbody></table><p className="results-footnote">MIND-small · offline replay · scores are measured, not online outcomes</p>
  </div>
}
