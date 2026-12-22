-- Idempotent schema, applied on every startup.
-- Balls are the single source of truth; scoreboards, scorecards and answers are computed from them.

CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'fan' CHECK (role IN ('fan', 'admin')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per match. The simulator and prediction requests lock this row,
-- so an over can never start while a prediction for it is being saved.
CREATE TABLE IF NOT EXISTS matches (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    team_a       TEXT NOT NULL,
    team_b       TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'live' CHECK (status IN ('live', 'stopped', 'finished')),
    loop_forever BOOLEAN NOT NULL DEFAULT false,
    interval_ms  INT NOT NULL DEFAULT 2500,
    last_seq     BIGINT NOT NULL DEFAULT 0,
    run_no       INT NOT NULL DEFAULT 0,
    open_run     INT,
    open_innings INT,
    open_over    INT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per loop of a match (the demo match plays a new run every ~10 minutes).
CREATE TABLE IF NOT EXISTS match_runs (
    match_id      TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    run_no        INT NOT NULL,
    bat_first     TEXT NOT NULL,
    bat_second    TEXT NOT NULL,
    first_seq     BIGINT,
    result        TEXT,
    winner        TEXT,
    innings1      JSONB,
    innings2      JSONB,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at      TIMESTAMPTZ,
    PRIMARY KEY (match_id, run_no)
);

CREATE TABLE IF NOT EXISTS players (
    id       BIGSERIAL PRIMARY KEY,
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    team     TEXT NOT NULL,
    name     TEXT NOT NULL,
    position INT NOT NULL,
    UNIQUE (match_id, name)
);

CREATE TABLE IF NOT EXISTS balls (
    match_id     TEXT NOT NULL,
    seq          BIGINT NOT NULL,
    run_no       INT NOT NULL,
    innings      INT NOT NULL,
    over         INT NOT NULL,
    ball         INT NOT NULL,
    batter       TEXT NOT NULL,
    non_striker  TEXT NOT NULL,
    bowler       TEXT NOT NULL,
    runs         INT NOT NULL,
    extras_type  TEXT CHECK (extras_type IN ('wide', 'noball', 'bye', 'legbye')),
    extras_runs  INT NOT NULL DEFAULT 0,
    wicket       JSONB,
    is_legal     BOOLEAN NOT NULL,
    score_runs   INT NOT NULL,
    score_wkts   INT NOT NULL,
    legal_balls  INT NOT NULL,
    board        JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, seq)
);
CREATE INDEX IF NOT EXISTS balls_run_idx ON balls (match_id, run_no, innings, over);

CREATE TABLE IF NOT EXISTS commentary (
    match_id   TEXT NOT NULL,
    ball_seq   BIGINT NOT NULL,
    text       TEXT NOT NULL,
    source     TEXT NOT NULL CHECK (source IN ('ai', 'fallback')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, ball_seq)
);

CREATE TABLE IF NOT EXISTS predictions (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    match_id   TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    run_no     INT NOT NULL,
    innings    INT NOT NULL,
    over       INT NOT NULL,
    bucket     TEXT NOT NULL CHECK (bucket IN ('0-5', '6-10', '11+')),
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'scored', 'void')),
    over_runs  INT,
    points     INT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    scored_at  TIMESTAMPTZ,
    -- One prediction per fan per over, even when 20 identical requests arrive together.
    UNIQUE (user_id, match_id, run_no, innings, over)
);
CREATE INDEX IF NOT EXISTS predictions_over_idx ON predictions (match_id, run_no, innings, over);

CREATE TABLE IF NOT EXISTS chat_messages (
    id         BIGSERIAL PRIMARY KEY,
    match_id   TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('visible', 'blocked', 'removed')),
    reason     TEXT,
    needs_recheck BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_match_idx ON chat_messages (match_id, id);

CREATE TABLE IF NOT EXISTS innings_summaries (
    match_id   TEXT NOT NULL,
    run_no     INT NOT NULL,
    innings    INT NOT NULL,
    totals     JSONB NOT NULL,
    highlights JSONB NOT NULL,
    text       TEXT NOT NULL,
    source     TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, run_no, innings)
);

-- Daily AI call counters, so a restart cannot reset the quota guard.
CREATE TABLE IF NOT EXISTS ai_usage (
    day     DATE NOT NULL,
    purpose TEXT NOT NULL,
    calls   INT NOT NULL DEFAULT 0,
    PRIMARY KEY (day, purpose)
);
