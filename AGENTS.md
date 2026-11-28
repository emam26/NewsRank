# NewsRank project memory

## Project goal

Build a small, interview-ready news recommender. The demo feed uses original sample stories and local demo profiles. Offline model evidence comes only from a real MIND-small run; never fill missing results with examples or expected numbers.

## Architecture and decisions

- Python package: `src/newsrank`; FastAPI serves the demo and reads local SQLite state.
- React + TypeScript client: `frontend/`.
- Shared candidate features live in `src/newsrank/features.py` and are used by offline ranking and serving.
- MIND files, SQLite state, trained models, and generated results stay under ignored `data/` or `artifacts/` paths.
- MIND data requires the user's acceptance of Microsoft's research license terms. Do not accept those terms on the user's behalf.
- GNews is the primary live-headline source. Optional FreeNewsApi.io is a fallback when GNews is not configured or has no usable feed; both keys stay server-side in the local, ignored `.env`. FreeNewsApi detail responses are used for publisher metadata and original links only; do not display or store their article bodies. Without a working key, label the original sample catalog clearly.
- Show publisher/source/date and link to the original article. Do not claim provider-sourced stories are independently fact-checked. MIND results are offline ranking evidence, not live-feed validation.
- Keep `.env.example` files out of Git; the local frontend example is intentionally untracked.
- Prefer small, direct implementations. Add a dependency or abstraction only when it supports a required capability.

## Reuse before reading

Read this file first, then use `README.md` for setup and pipeline commands. Search the relevant source before opening whole files. Keep durable project facts here; keep detailed method and setup docs in README and link to them rather than copying them into this file.

For larger independent tasks, use `.agents/skills/orchestrated-engineering/SKILL.md`. For context reuse and documentation work, use `.agents/skills/token-efficient-project-work/SKILL.md`.

## Validation

The README lists the current setup and verification commands. Record only commands actually run and their observed outcome.
