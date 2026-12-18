-- TEXT affinity preserves decimal strings including prices of small-cap contracts.
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
 role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
 active BOOL NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS auth_sessions (
 hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users, expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_expiry ON auth_sessions(expires_at);
CREATE TABLE IF NOT EXISTS sessions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES users,
 name TEXT NOT NULL, capital MONEYTEXT NOT NULL, pnl MONEYTEXT NOT NULL DEFAULT '0',
 symbol TEXT NOT NULL, started INTEGER NOT NULL, cursor_min INTEGER NOT NULL,
 days INTEGER NOT NULL CHECK(days BETWEEN 1 AND 30), tf INTEGER NOT NULL,
 relative BOOL NOT NULL, closed BOOL NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0,
 generation INTEGER NOT NULL DEFAULT 0, last_price MONEYTEXT NOT NULL,
 orders ARRAYTEXT NOT NULL DEFAULT '[]', drawings ARRAYTEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS account_sessions ON sessions(owner,closed,id);
CREATE TABLE IF NOT EXISTS trades (
 id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions,
 symbol TEXT NOT NULL, side TEXT NOT NULL, amount MONEYTEXT NOT NULL,
 entry MONEYTEXT NOT NULL, exit MONEYTEXT NOT NULL, sl MONEYTEXT, tp MONEYTEXT,
 opened INTEGER NOT NULL, closed INTEGER NOT NULL, profit MONEYTEXT NOT NULL, reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS journal ON trades(session_id,id DESC);
-- Store a snapshot boundary, never duplicate the journal for each export.
CREATE TABLE IF NOT EXISTS export_jobs (
 id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
 cutoff INTEGER NOT NULL, relative BOOL NOT NULL, status TEXT NOT NULL DEFAULT 'done'
);
CREATE INDEX IF NOT EXISTS exports ON export_jobs(session_id,id DESC);
