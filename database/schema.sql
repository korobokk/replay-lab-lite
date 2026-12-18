CREATE TABLE IF NOT EXISTS users (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 email text NOT NULL UNIQUE,
 password_hash text NOT NULL,
 role text NOT NULL DEFAULT 'user' CHECK(role IN ('admin','user')),
 active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS auth_sessions (
 hash text PRIMARY KEY, user_id bigint NOT NULL REFERENCES users,
 expires_at timestamptz NOT NULL
);
-- Trading times are integer UTC minutes. Cursor denotes the end, not start, of a bar.
CREATE TABLE IF NOT EXISTS sessions (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 owner bigint NOT NULL REFERENCES users,
 name text NOT NULL,
 capital numeric(12,2) NOT NULL CHECK(capital BETWEEN 100 AND 100000),
 pnl numeric(26,8) NOT NULL DEFAULT 0,
 symbol text NOT NULL,
 started bigint NOT NULL,
 cursor_min bigint NOT NULL,
 days int NOT NULL CHECK(days BETWEEN 1 AND 30),
 tf int NOT NULL CHECK(tf IN (1,5,15,60,240)),
 relative boolean NOT NULL,
 closed boolean NOT NULL DEFAULT false,
 version int NOT NULL DEFAULT 0,
 generation int NOT NULL DEFAULT 0,
 last_price numeric NOT NULL,
 orders jsonb NOT NULL DEFAULT '[]',
 drawings jsonb NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS account_sessions ON sessions(owner,closed,id);
CREATE TABLE IF NOT EXISTS trades (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 session_id bigint NOT NULL REFERENCES sessions,
 symbol text NOT NULL, side text NOT NULL,
 amount numeric NOT NULL, entry numeric NOT NULL, exit numeric NOT NULL,
 sl numeric, tp numeric, opened bigint NOT NULL, closed bigint NOT NULL,
 profit numeric NOT NULL, reason text NOT NULL
);
CREATE INDEX IF NOT EXISTS journal ON trades(session_id,id DESC);
CREATE TABLE IF NOT EXISTS export_jobs (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 session_id bigint NOT NULL REFERENCES sessions ON DELETE CASCADE,
 cutoff bigint NOT NULL, relative boolean NOT NULL,
 status text NOT NULL DEFAULT 'queued',
 sent_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
 content bytea
);
