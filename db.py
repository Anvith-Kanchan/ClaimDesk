"""Shared SQLite schema and connection factory for ClaimDesk.

Used by server.py (at startup) and seed.py (CLI). Keeping the schema in one
place means the API and the seeder can never drift apart.
"""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
# The overrides let tests (and throwaway demos) run against a scratch database
# without ever touching the real one. Defaults are unchanged.
DB_PATH = os.environ.get("CLAIMDESK_DB") or os.path.join(DATA_DIR, "claimdesk.db")
# Uploaded damage photos are kept next to the database so a restart or a
# database copy carries the evidence with it.
UPLOAD_DIR = os.environ.get("CLAIMDESK_UPLOADS") or os.path.join(DATA_DIR, "uploads")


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
            -- How the repair estimate arrived and whether it can be used for
            -- a payout. A total-only or unverified upload is never priced.
            estimate_total_inr  INTEGER,
            estimate_source     TEXT,
            estimate_status     TEXT,
            estimate_verified_at TEXT,
            estimate_verified_by TEXT,
            status              TEXT,
            status_updated_at   TEXT,
            reminders_sent      INTEGER DEFAULT 0,
            last_reminder_at    TEXT,
            approved_amount_inr INTEGER,
            -- Level 2 engine output. Kept on the claim so the ops desk can
            -- explain the decision long after the fresh API response is gone.
            flags               TEXT,
            estimated_payable_inr INTEGER,
            triage_rule         TEXT,
            triage_reason       TEXT,
            payable_breakdown   TEXT,
            ncb_at_stake_inr    INTEGER,
            -- What the rules engine recommended, kept apart from the
            -- operational status an adjuster owns. A backfill can fill this
            -- in for old claims without touching the claim's real state.
            engine_status       TEXT,
            engine_evaluated_at TEXT,
            sla_breach_sent_at  TEXT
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

        -- Damage photos the customer attached. Files live under data/uploads;
        -- the row keeps the metadata needed to show them to staff.
        CREATE TABLE IF NOT EXISTS claim_photos (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id      TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
            stored_name   TEXT NOT NULL,
            original_name TEXT NOT NULL,
            content_type  TEXT NOT NULL,
            size_bytes    INTEGER NOT NULL,
            uploaded_at   TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_claim_photos_claim
            ON claim_photos(claim_id, id);

        -- Written repair estimates uploaded by the customer (usually a photo or
        -- a PDF from the garage). The file is evidence until an adjuster
        -- verifies it and enters the itemised lines.
        CREATE TABLE IF NOT EXISTS claim_estimate_files (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id      TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
            stored_name   TEXT NOT NULL,
            original_name TEXT NOT NULL,
            content_type  TEXT NOT NULL,
            size_bytes    INTEGER NOT NULL,
            uploaded_at   TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_claim_estimate_files_claim
            ON claim_estimate_files(claim_id, id);

        -- Level 2 outbox. Nothing leaves the app automatically; the customer
        -- and ops apps read this table to see what the rules engine would send.
        CREATE TABLE IF NOT EXISTS notifications (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id    TEXT REFERENCES claims(claim_id) ON DELETE CASCADE,
            audience    TEXT NOT NULL,
            template    TEXT NOT NULL,
            payload     TEXT,
            created_at  TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_notifications_claim
            ON notifications(claim_id, id);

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
    # Level 2 engine output, added in place for databases created before it.
    ensure_column(conn, "claims", "flags", "TEXT")
    ensure_column(conn, "claims", "estimated_payable_inr", "INTEGER")
    ensure_column(conn, "claims", "triage_rule", "TEXT")
    ensure_column(conn, "claims", "triage_reason", "TEXT")
    ensure_column(conn, "claims", "payable_breakdown", "TEXT")
    ensure_column(conn, "claims", "ncb_at_stake_inr", "INTEGER")
    ensure_column(conn, "claims", "engine_status", "TEXT")
    ensure_column(conn, "claims", "engine_evaluated_at", "TEXT")
    ensure_column(conn, "claims", "sla_breach_sent_at", "TEXT")
    # Repair-estimate intake state. Existing seeded/itemised estimates count as
    # verified data; rows with no estimate become 'none'. Only the new columns
    # are touched, so no operational value changes.
    ensure_column(conn, "claims", "estimate_total_inr", "INTEGER")
    ensure_column(conn, "claims", "estimate_source", "TEXT")
    ensure_column(conn, "claims", "estimate_status", "TEXT")
    ensure_column(conn, "claims", "estimate_verified_at", "TEXT")
    ensure_column(conn, "claims", "estimate_verified_by", "TEXT")
    conn.execute(
        "UPDATE claims SET estimate_status = 'verified', "
        "estimate_source = COALESCE(estimate_source, "
        "CASE WHEN user_id IS NULL THEN 'seed' ELSE 'legacy' END) "
        "WHERE (estimate_status IS NULL OR estimate_status = '') "
        "AND estimate IS NOT NULL AND TRIM(estimate) NOT IN ('', '[]', 'null')"
    )
    conn.execute(
        "UPDATE claims SET estimate_status = 'none' "
        "WHERE estimate_status IS NULL OR estimate_status = ''"
    )
    # A customer's itemised lines are not seed data, even though the migration
    # above cannot tell where they came from. Seeded rows have no user_id.
    conn.execute(
        "UPDATE claims SET estimate_source = 'legacy' "
        "WHERE user_id IS NOT NULL AND estimate_source = 'seed'"
    )


def ensure_column(conn, table, column, ddl):
    """Add a column in place if an older database does not have it yet."""
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
