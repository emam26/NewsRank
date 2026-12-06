# NewsRank reader accounts

The main account flow is email/password. Signup asks for full name, email, password and confirmation. Login asks for email and password. Optional Google sign-in is a separate identity flow and does not need to be enabled for passwords. Guests can continue without an account.

## Quick local UI preview without credentials

Start the normal Vite development server on loopback with `VITE_PUBLIC_DEMO_MODE` unset (or false). On the landing page click Log in, then click Log in again with both fields empty. This opens the existing local demo Reader without a credential request or authenticated identity. Signup remains a real account form. The shortcut is unavailable in production builds, on non-loopback hosts, and in public-reader mode. The API is unchanged; actual headlines still need the existing local backend. Both auth pages use the same Continue with Google label.

## Local Windows preview

Use the existing dev worktree and a disposable database. Start in the worktree root. The setup below assumes the existing Python environment has been activated. Use the same host (127.0.0.1) in both terminals.

Backend terminal:

```powershell
cd "F:\NewsRank-V3-Preview"
python -m pip install -r requirements-serving.txt
$env:PYTHONPATH = "src"
$env:NEWSRANK_PUBLIC_DEMO = "true"
$env:NEWSRANK_PASSWORD_AUTH_ENABLED = "true"
$env:NEWSRANK_GOOGLE_OAUTH_ENABLED = "false"
$env:NEWSRANK_DB_BACKEND = "sqlite"
$env:NEWSRANK_DATABASE_URL = ""
$env:NEWSRANK_DB_PATH = "$env:TEMP/newsrank-account-preview.sqlite"
$env:NEWSRANK_ENV = "development"
$env:NEWSRANK_COOKIE_SECURE = "false"
$env:NEWSRANK_COOKIE_SAMESITE = "lax"
$env:NEWSRANK_SESSION_SECRET = (python -c "import secrets; print(secrets.token_hex(32))")
$env:NEWSRANK_FRONTEND_ORIGIN = "http://127.0.0.1:5190"
$env:NEWSRANK_CORS_ORIGINS = "http://127.0.0.1:5190"
python -m uvicorn newsrank.api:app --host 127.0.0.1 --port 8001 --no-access-log
```

Frontend terminal (stop any old Vite process first):

```powershell
cd "F:\NewsRank-V3-Preview\frontend"
$env:VITE_PUBLIC_DEMO_MODE = "true"
$env:VITE_API_URL = "http://127.0.0.1:8001"
npm ci
npm run dev -- --port 5190 --strictPort
```

Open http://127.0.0.1:5190/signup. Use a synthetic test email and a unique test password of at least 15 characters. Create an account, check the Reader, log out, and log in again. Account history is stored in the preview database; saved stories/preferences still use browser storage. A fresh session secret invalidates old cookies after restart, but account credentials and history remain. Never use real personal passwords in a disposable preview.

## Release boundaries

- Schema 7 adds a salted scrypt password credential linked to the existing reader identity table. The account session is stored as a revocable hash and issued as an HttpOnly cookie. Passwords are never returned or logged.
- Origin-checked JSON credential endpoints, bounded hashing concurrency, and IP/email rate limits. Email addresses are normalized and unique for password accounts. The backend does not automatically link password and Google identities by email.
- Email ownership verification, password recovery, email delivery, account deletion/retention controls, production abuse review and independent security testing remain release requirements. Password registration/login are intentionally blocked when NEWSRANK_ENV=production until these are implemented.
- Ordinary reader login grants no admin access. Staff authentication and authorization remain separate. Use a separate local development environment for the existing Studio.
- No credentials should be shared in chat, committed, or exposed through VITE variables. To enable Google too, follow [GOOGLE_OAUTH.md](GOOGLE_OAUTH.md) and use the exact configured frontend origin.
