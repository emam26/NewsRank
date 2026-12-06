
> Standard email/password authentication is independent of Google. See [ACCOUNT_AUTH.md](ACCOUNT_AUTH.md) for the primary account setup. Google OAuth is optional.

# Google OAuth — reader accounts (opt-in)

The homepage keeps guest access and has Log in / Sign up routes. Both use the same Google OpenID Connect authorization-code flow: first sign-in creates a reader account and later sign-ins restore its server-side history. It stores a hashed stable Google subject, not email addresses, passwords, Google access tokens or refresh tokens. No Google API access beyond identity is requested. Reader preferences, saved articles and saved searches still live in browser storage; cross-device sync and guest-history merging are not implemented.

## Local setup (Windows PowerShell)

Use a **new disposable database** for initial verification. Install dependencies with `python -m pip install -r requirements-serving.txt` and follow the repository's existing Python environment setup. In Google Cloud Console create a Web application OAuth client, configure the consent screen and add your own test user if the app is in Testing. Add the exact authorized redirect URI: `http://127.0.0.1:8001/api/auth/google/callback`. Use 127.0.0.1 for both frontend and API (do not mix localhost and 127.0.0.1).

Backend terminal, from the repo root with the existing Python environment active:

```powershell
$env:PYTHONPATH = "src"
$env:NEWSRANK_PUBLIC_DEMO = "true"
$env:NEWSRANK_GOOGLE_OAUTH_ENABLED = "true"
$env:NEWSRANK_DB_BACKEND = "sqlite"
$env:NEWSRANK_DB_PATH = "$env:TEMP/newsrank-oauth-preview.sqlite"
$env:NEWSRANK_CORS_ORIGINS = "http://127.0.0.1:5175"
$env:NEWSRANK_FRONTEND_ORIGIN = "http://127.0.0.1:5175"
$env:NEWSRANK_GOOGLE_REDIRECT_URI = "http://127.0.0.1:8001/api/auth/google/callback"
$env:NEWSRANK_COOKIE_SAMESITE = "lax"
$env:NEWSRANK_COOKIE_SECURE = "false"
$env:NEWSRANK_SESSION_SECRET = (python -c "import secrets; print(secrets.token_hex(32))")
$env:NEWSRANK_GOOGLE_CLIENT_ID = Read-Host "Google OAuth client ID"
$secure = Read-Host "Google OAuth client secret" -AsSecureString
$env:NEWSRANK_GOOGLE_CLIENT_SECRET = [System.Net.NetworkCredential]::new("", $secure).Password
python -m uvicorn newsrank.api:app --host 127.0.0.1 --port 8001 --no-access-log
```

Use a stable securely stored session secret for persistent sessions across server restarts; the example generates a new one for a disposable preview. Never commit OAuth credentials or put them in VITE variables.

Frontend terminal:

```powershell
cd frontend
$env:VITE_PUBLIC_DEMO_MODE = "true"
$env:VITE_API_URL = "http://127.0.0.1:8001"
npm ci
npm run dev
```

Open http://127.0.0.1:5175/signup. If credentials/backend/public reader mode are not configured, the Google button is disabled and guest access remains available.

## Security and release gates

- The flow uses one-time database-backed state bound to an HttpOnly browser cookie, 10-minute expiry, S256 PKCE, signed ID-token verification (issuer, audience, expiry, nonce, authorized party), fixed redirects, origin-checked start and logout, and revocable signed application sessions. Expired sessions are removed without deleting account history. Guest sessions remain isolated and expire independently.
- Schema version 6 adds identities, account sessions and pending flows to both storage backends. A database with accounts cannot be opened in non-isolated local-demo mode.
- Reader authentication is **not** staff authorization. In Google OAuth or production mode, internal evaluation and monitoring endpoints are denied and Studio controls are hidden. Authorized staff access remains a separate implementation task; the local development Studio still exists.
- Verify real Google sign-in with owner-configured test credentials, browser back/reload, multiple account isolation, logout, callback cancellation, and database upgrade/rollback. Synthetic provider tests do not certify actual Google connectivity.
- Production requires HTTPS, exact same-origin frontend/API proxy, secure cookies, explicit CORS, PostgreSQL, and the pending signed proxy and admin security gates. Ensure all reverse proxy/access logs redact callback query strings; never expose codes, cookies or credentials. Confirm consent screen, terms/privacy notices, deletion and retention controls before public launch. No deployment or cloud provisioning is authorized by this change.

Official reference: https://developers.google.com/identity/openid-connect/openid-connect
