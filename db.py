"""Shared SQLite schema and connection factory for ClaimDesk.

Used by server.py (at startup) and seed.py (CLI). Keeping the schema in one
place means the API and the seeder can never drift apart.
"""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "claimdesk.db")


def connect():
    """Open a connection with row access by name and foreign keys enforced."""
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn):
    """Create every table ClaimDesk needs (safe to run repeatedly)."""
    conn.executescript(
        """        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT NOT NULL,
            email         TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at    TEXT NOT NULL,
            role          TEXT NOT NULL DEFAULT 'customer'
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            scope      TEXT NOT NULL DEFAULT 'customer'
        );

        CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

        CREATE TABLE IF NOT EXISTS policies (
            policy_no             TEXT PRIMARY KEY,
            holder_first_name     TEXT NOT NULL,
            city                  TEXT,
            make_model            TEXT,
            reg_no                TEXT,
            first_registration_date TEXT,
            idv_inr               INTEGER,
            start_date            TEXT,
            end_date              TEXT,
            zero_dep_addon        INTEGER,
            ncb_percent           INTEGER,
            base_od_premium_inr   INTEGER
        );

        CREATE TABLE IF NOT EXISTS garages (
            garage_id TEXT PRIMARY KEY,
            name      TEXT NOT NULL,
            city      TEXT,
            network   INTEGER
        );

        CREATE TABLE IF NOT EXISTS claims (
            claim_id            TEXT PRIMARY KEY,
            policy_no           TEXT NOT NULL REFERENCES policies(policy_no),
            user_id             INTEGER REFERENCES users(id),
            claim_type          TEXT,
            incident_date       TEXT,
            reported_at         TEXT,
            garage_id           TEXT,
            description         TEXT,
            declarations        TEXT,
            documents_submitted TEXT,
            estimate            TEXT,
            status              TEXT,
            status_updated_at   TEXT,
            reminders_sent      INTEGER DEFAULT 0,
            last_reminder_at    TEXT,
            approved_amount_inr INTEGER
        );

        CREATE INDEX IF NOT EXISTS idx_claims_policy ON claims(policy_no);

        -- Append-only record of every status we have actually observed. Rows are
        -- written when a claim is filed and whenever its status later changes.
        CREATE TABLE IF NOT EXISTS claim_status_events (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id      TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
            status        TEXT NOT NULL,
            note          TEXT,
            created_at    TEXT NOT NULL,
            -- Who made the change. Only staff actions are attributed; customer
            -- filings and events recorded before this column existed stay NULL.
            actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            actor_name    TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_status_events_claim
            ON claim_status_events(claim_id, created_at);

        CREATE TABLE IF NOT EXISTS policy_links (
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            policy_no   TEXT NOT NULL REFERENCES policies(policy_no),
            verified_at TEXT NOT NULL,
            PRIMARY KEY (user_id, policy_no)
        );
        """
    )
    # Existing databases predate these columns; add them without touching data.
    # Every current row becomes a 'customer' so nothing changes for signed-in
    # customers or their live sessions.
    ensure_column(conn, "users", "role", "TEXT NOT NULL DEFAULT 'customer'")
    ensure_column(conn, "sessions", "scope", "TEXT NOT NULL DEFAULT 'customer'")
    # Older events stay unattributed; we never backfill an actor we did not see.
    ensure_column(conn, "claim_status_events", "actor_user_id", "INTEGER")
    ensure_column(conn, "claim_status_events", "actor_name", "TEXT")


def ensure_column(conn, table, column, ddl):
    """Add a column in place if an older database does not have it yet."""
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
