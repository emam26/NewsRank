import { useEffect, useState } from 'react'

type Item = Record<string, number | null | Record<string, { scored_impressions?: number; sampled_impressions?: number; ndcg_at_10?: number | null; macro_recall_at_100_eligible?: number | null }> | { delta: number | null; ci95: number[] | null }>
type Run = { status: 'ready' | 'missing' | 'invalid'; run_id?: string; commit?: string; working_tree_clean?: boolean; scope?: string; candidate_budget?: number; models?: Record<string, Item> }
type Evidence = Record<string, Run>
const titles: Record<string, string> = { original: 'Original benchmark · dev holdout', expanded: 'Expanded benchmark · dev holdout', ablation: 'Feature ablation · development validation', retrieval: 'Candidate retrieval · development validation' }
const fixed = (v: unknown) => typeof v === 'number' && Number.isFinite(v) ? v.toFixed(4) : '—'

export default function ResearchEvidence({ api }: { api: string }) {
  const [runs, setRuns] = useState<Evidence | null>(null)
  const [error, setError] = useState(false)
  const [sortByRun, setSortByRun] = useState<Record<string, { field: string; descending: boolean }>>({})
  useEffect(() => {
    const controller = new AbortController()
    fetch(`${api}/api/research-evidence`, { signal: controller.signal }).then(r => { if (!r.ok) throw new Error(); return r.json() }).then(setRuns).catch(e => { if (e.name !== 'AbortError') setError(true) })
    return () => controller.abort()
  }, [api])
  return <section className="studio-card lower-panels" aria-label="Research experiment evidence">
    <PanelHeader />
    {error && <p>Research reports are unavailable from the API.</p>}
    {!error && !runs && <p>Loading research reports…</p>}
    {runs && Object.entries(titles).map(([name, title]) => {
      const run = runs[name]
      if (!run || run.status !== 'ready' || !run.models) return <div key={name}><h3>{title}</h3><p>{run?.status === 'invalid' ? 'Report is incomplete or invalid.' : 'Selected local report is missing.'}</p></div>
      const retrieval = name === 'retrieval'
      const fields = retrieval ? ['micro_recall_at_100_eligible', 'macro_recall_at_100_eligible', 'recall_at_100_all_clicked', 'eligible_clicked_items', 'clicked_items', 'mean_candidates_returned'] : ['auc', 'mrr', 'ndcg_at_5', 'ndcg_at_10']
      const sort = sortByRun[name] || { field: retrieval ? 'micro_recall_at_100_eligible' : 'ndcg_at_10', descending: true }
      const rows = Object.entries(run.models).sort((a, b) => {
        const left = a[1][sort.field]
        const right = b[1][sort.field]
        const leftValid = typeof left === 'number' && Number.isFinite(left)
        const rightValid = typeof right === 'number' && Number.isFinite(right)
        if (!leftValid || !rightValid) return leftValid ? -1 : rightValid ? 1 : a[0].localeCompare(b[0])
        const difference = sort.descending ? right - left : left - right
        return difference || a[0].localeCompare(b[0])
      })
      const changeSort = (field: string) => setSortByRun(previous => ({
        ...previous, [name]: { field, descending: sort.field === field ? !sort.descending : true },
      }))
      return <section key={name} className="lower-panels" aria-label={title}><h3>{title}</h3><p className="footnote">{run.scope} · Run {run.run_id} · Commit {run.commit?.slice(0, 12)} · Tree {run.working_tree_clean === true ? 'clean' : run.working_tree_clean === false ? 'modified' : 'unknown'}{retrieval ? ` · Candidate budget ${run.candidate_budget}` : ''}</p>
        <div className="data-table-wrap"><table><thead><tr><th>Method</th>{fields.map(field => <th key={field} aria-sort={sort.field === field ? (sort.descending ? 'descending' : 'ascending') : undefined}><button type="button" onClick={() => changeSort(field)} aria-label={`Sort by ${field}`}>{field.replace(/_/g, ' ')}</button></th>)}{(name === 'ablation' || retrieval) && <><th>History cohorts</th><th>Paired interval</th></>}</tr></thead><tbody>
          {rows.map(([key, values]) => <tr key={key}><td>{key.replace(/_/g, ' ')}{key === 'lightgbm_lambdarank_combined' || key === 'combined' ? ' · research champion' : key === 'plus_popularity' || key === 'lightgbm_lambdarank_popularity' ? ' · lightweight candidate' : ''}</td>{fields.map(field => <td key={field}>{fixed(values[field])}</td>)}{(name === 'ablation' || retrieval) && <><td>{Object.entries((values.cohorts || {}) as Record<string, { ndcg_at_10?: number; macro_recall_at_100_eligible?: number }>).map(([cohort, data]) => `${cohort}: ${fixed(retrieval ? data.macro_recall_at_100_eligible : data.ndcg_at_10)}`).join(' · ') || '—'}</td><td>{(() => { const interval = values.interval as { delta: number | null; ci95: number[] | null } | null; return interval ? `${fixed(interval.delta)} [${interval.ci95?.map(fixed).join(', ') || '—'}]` : '—' })()}</td></>}</tr>)}
        </tbody></table></div><p className="footnote">{retrieval ? 'Paired macro recall difference versus matched popularity/lexical hybrid.' : name === 'ablation' ? 'Paired nDCG@10 difference versus combined.' : 'Metrics are conditional on logged candidates.'}</p>
      </section>
    })}
  </section>
}

function PanelHeader() { return <><h2>Research experiments</h2><p className="footnote">Exploratory offline evidence. Development validation and dev holdout are shown separately. The live feed uses a deterministic heuristic; no learned live ranker is qualified.</p></> }
