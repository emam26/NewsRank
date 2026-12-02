# Manual review for Search and related coverage

This worksheet is for collecting real judgments before making quality claims. It contains no prefilled results. Keep any private notes in an ignored local copy.

## In-app review

Run a query in Reader **Search** and choose **Review results** to capture that response in Model Studio → **Evaluations**. The snapshot includes up to 20 headlines, the query, filters, source, rank, and candidate related pairs. Rate the first ten headlines as unrelated (`0`), partly relevant (`1`), or directly relevant (`2`). The page reports macro P@10 and nDCG@10 only after every available result in the top ten is labeled; P@10 divides by ten, so missing result positions count as nonrelevant. It also reports precision among judged suggested pairs. Up to five randomly sampled unmatched pairs can be labeled, but the sample is too small and non-probabilistic for a recall estimate.

Snapshots and labels stay in this browser, separate from API history and ranking. They are not included in Reader backup. Use **Export review data** for a JSON copy or **Clear review data** to remove the local workspace. The UI makes no benchmark or live ranking-quality claim from this single-reviewer sample.

## Search relevance

Review 5–10 queries that include common subjects, country-focused queries, and ambiguous wording. Record the date because news changes quickly. Judge each of the first ten results against the query intent on this scale:

- `0`: unrelated
- `1`: partly relevant or only loosely about the subject
- `2`: directly relevant

| Date reviewed | Query | Country | Range | Rank | Headline | Publisher | Relevance (0–2) | Notes |
|---|---|---|---|---:|---|---|---:|---|
| | | | | | | | | |

After collecting labels, summarize the number of queries and judged results. If reporting Precision@10 or nDCG@10, state the query set, judgment scale, treatment of missing results, and that this is a small manual sample rather than a representative benchmark. Do not compare Search with recommendations as if they answer the same task.

## Related-coverage review

Review both suggested pairs and a sample of pairs with no suggestion. Judge whether the headlines appear to cover the same specific event, rather than just sharing a broad topic. `Unclear` is a valid label.

| Date reviewed | Headline A | Publisher/domain A | Headline B | Publisher/domain B | Suggested as related? | Same specific event? (yes/no/unclear) | Notes |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

Report counts and the sampling method before calculating precision or recall. Recall requires manually judging some pairs the heuristic did not suggest. These labels evaluate event matching only; they do not establish that either report is accurate or that the reports corroborate one another.
