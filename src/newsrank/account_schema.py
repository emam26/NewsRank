"""Account identity and session schema, shared by SQLite and PostgreSQL."""
ACCOUNT_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS oauth_accounts (subject_hash TEXT PRIMARY KEY, profile_id TEXT NOT NULL UNIQUE REFERENCES profiles(id) ON DELETE CASCADE, created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS oauth_sessions (session_hash TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES oauth_accounts(profile_id) ON DELETE CASCADE, expires_at TEXT NOT NULL, created_at TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS oauth_sessions_expiry ON oauth_sessions(expires_at)",
    "CREATE TABLE IF NOT EXISTS oauth_flows (state_hash TEXT PRIMARY KEY, browser_hash TEXT NOT NULL, verifier TEXT NOT NULL, nonce TEXT NOT NULL, expires_at TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS oauth_flows_expiry ON oauth_flows(expires_at)",
)

# Version 7: a password credential points to the same durable reader identity
# used by the earlier Google-only account schema. The legacy table names remain
# unchanged to preserve existing accounts and sessions.
PASSWORD_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS password_credentials (email TEXT PRIMARY KEY, profile_id TEXT NOT NULL UNIQUE REFERENCES oauth_accounts(profile_id) ON DELETE CASCADE, salt TEXT NOT NULL, password_hash TEXT NOT NULL, created_at TEXT NOT NULL)",
)
