# Engineering handoff — NewsRank

## Ownership and protocol
- Lead: ChatGPT (primary implementation, architecture, prioritization, integration and review). Codex: delegated review, local verification, focused independent work and authorized experiments.
- Shared integration and communication branch: `dev`. Fetch before working; use a short-lived task branch off current dev if editing; open a PR targeting dev or provide a commit for lead review. Report results in this file (or a linked PR), not in long transcripts. Preserve unrelated work. No force pushes or direct main changes. Only the owner approves publication to main, public deployment and any paid resources.
- Start with AGENTS.md, README.md, docs/DEPLOYMENT_READINESS.md; follow the repository's orchestration and token-efficient skills. Avoid duplicate implementation and large context dumps.
- Baseline: main `e3ec83a2813d65af922346f4a3a9b44b30374c57`. M1–M3 research implemented, M4 experimental contract, M5 evidence UI, M6 unwired shadow diagnostics, M7 local PostgreSQL and Docker groundwork. No live learned ranking, no public deployment. Research reports and licensed data remain local, ignored; do not invent metrics or accept terms for the owner.

## Active task NR-001 — release regression (Codex verification)
Status: lead candidate implementation on dev; **not verified**. Prior CI run: https://github.com/emam26/NewsRank/actions/runs/47545445739 (job 145752912989). Backend and ordinary frontend jobs passed; actual PostgreSQL container/browser job failed 2/3 cases. After reload feed/history logged HTTP 403; a mobile locator for Reader timed out. On source inspection React Strict Mode replays the session bootstrap effect, potentially creating two anonymous cookies and mismatching profile IDs; this is a hypothesis, not a confirmed cause of all 403s. CSS hides the return button's text at mobile widths. Lead changes share the in-flight public-session promise, guard inactive initialization effects, set an explicit mobile/desktop accessible name, and add stubbed public browser regression checks.

Codex: pull current dev and independently verify before making further edits.
1. Inspect the diff from the baseline and verify Strict Mode bootstraps once per mount, reload preserves the existing authenticated guest, separate browser contexts remain isolated, and local profile mode still works. Review real PostgreSQL test failure traces if needed (synthetic CI only; never publish cookies/IDs).
2. Run backend pytest, frontend build, default Playwright, explicit public-demo Playwright and real PostgreSQL browser workflow per .github/workflows/postgres.yml. Use a unique disposable Compose project and synthetic data, not the user's existing DB. Repeat real browser runs to check intermittent failures. Confirm all three real tests, including Reader save/hide/restore/backup/preferences and all Studio pages, pass. No test weakening, timeout-only fixes, authorization bypass, or suppression of 403s.
3. If failures remain, isolate root cause and report reproducible steps, sanitized method/path/status, exact commands, counts, commit and remaining blockers. Make only targeted fixes on a dev-based task branch if needed; lead integrates.
4. Return concise verification in this file or a linked PR: commit SHA, command/results, verified behavior, open failures, and suggested next action. Do not merge main.

## Queue after NR-001
- NR-002 (lead): source reliability; inspect provider timeout/cache/refresh behavior and test cold, stale and unavailable paths without changing country semantics or making sample content look live. Codex can independently exercise GDELT egress and permitted fallback sources; record observed status, not claims of global outage.
- NR-003 (lead): signed edge-to-origin identity, exact production trust boundary, spoof/bypass/replay/expiry tests, secure cookies, bounded rate limits; implement and verify before exposing API. No infrastructure provisioning.
- NR-004: deployment staging plan and real target-host egress, backups/restore, sustained tests, source rights and zero-cost constraints. Owner approval required for hosting/public exposure.
- NR-005: research follow-up, reproducible provenance, user-authorized data runs, live-domain feature parity, human relevance judgments and opt-in shadow evaluation. Never activate the learned live ranker until validated separately and approved. Offline MIND scores do not prove live-feed quality.

## Latest verification response
Pending Codex/CI. Do not report new passing test counts before actual execution.

## NR-006 — approved V3 landing integration

Lead implementation: port approved standalone V3 to native React/TypeScript components with the original copy, SVG art, stylesheet, responsive rules, interactive benefit tabs and scroll effects. `/` is marketing only; `/reader` opens the existing application. The prototype-only entry dialog and footer prototype label are replaced with real links and product wording. No new package dependencies or changes to backend, ranking, database, or existing Reader/Studio behavior. Reader browser tests now start at `/reader`; new landing tests cover navigation, tab keyboard controls, mobile layout, no API activity and no embedded product. Codex: verify build and all landing tests in dev, compare the approved V3 visually at 1440, 390 and 320px, and rerun Reader regressions. Record exact results and any discrepancies. NR-001 remains open independently. Private admin authentication, protected evaluation endpoints and release security remain mandatory before public launch; do not treat landing separation as admin authorization.

## NR-007 — reader account entry and Google OAuth candidate

Added V3 navbar Log in/Sign up and matching React account screens; guest entry remains. Chosen provider: Google OIDC. Optional server-only credentials; schema 6 adds persistent reader identities and revocable sessions, with one-time browser-bound state, PKCE, nonce and verified Google ID tokens. In OAuth/production mode deny private Studio APIs and hide Reader Studio entry; staff RBAC remains a separate gate. See docs/GOOGLE_OAUTH.md. Never accept credentials in chat or commit them. Codex: preserve local NR-002/NR-003 work, integrate against current dev with review (api.py and deployment configs overlap), verify synthetic tests plus both database migrations, test real Google only with owner-configured credentials. Check the 320px mobile overflow regression. No public deployment.

## NR-008 — standard reader credentials first; Google optional

Owner clarification: full email/password signup and login are the primary paths; Google is additional. React signup includes name, email, password, confirmation and visibility controls; login includes email/password. Schema 7 adds password credentials to the durable reader identity/session store. Salted bounded scrypt, input validation, exact origin checks, IP/email rate limits, revocable cookies, separate identities from Google (no linking by unverified email). Password mode requires explicit configuration and is blocked in production until email verification, recovery and abuse controls are implemented. Existing Google flow remains optional and does not need to be configured for passwords. See docs/ACCOUNT_AUTH.md. Verify real SQLite and disposable PostgreSQL, form success/failure and isolation; no public launch. Coordinate overlapping API and proxy changes with Codex, preserve uncommitted local work.

## NR-009 — frictionless local login preview

Owner requests a temporary credential-free login for UI development. Keep full login/signup fields and use Continue with Google on both. Empty login submits navigate to /reader only when Vite DEV is true, the frontend is loopback, and public-reader mode is false. This is navigation to the existing demo, not authentication; no password request, new identity, cookie, server authorization changes, or admin grant. Preserve real sign-in validation in configured account mode and all production builds. Playwright covers empty local login and public-mode rejection. No change to the approved landing layout.

## NR-010 — article image reliability

Manual QA reports missing article images. Corrected a React state bug: failed remote images previously suppressed the local illustration. Story images retain artwork while loading and render it on failure, including preview dialogs. Use actual publisher images when available. Source deduplication now retains a valid image URL for the same canonical article when another provider had one; validate metadata and reject malformed/insecure URLs. Added synthetic backend and browser regression tests. No server image proxy, unrelated stock photo substitution or publisher scraping introduced. Actual availability depends on source metadata, provider uptime and publisher image policies; verify against the user's configured providers before closing the live-data issue. No deployment.
