"""Seed the ClaimDesk SQLite database from the project's JSON data.

Usage
  python seed.py            upsert policies, garages and claims.
                            Safe to re-run: users, sessions and user-created
                            data are untouched; JSON edits are picked up.
  python seed.py --reset    wipe the seeded tables (and policy links), then
                            reload from JSON. User accounts survive.

Data files are looked up in data/ first, then in the project root.

practice_claims.json / practice_expected.json are judging fixtures for the
API, not app data, so they are intentionally NOT loaded here.
"""
import argparse
import json
import os
import secrets
import shutil
import sys
from datetime import datetime, timezone

import bcrypt

import db
import engine

SOURCES = ("policies.json", "garages.json", "seed_claims.json")

# A demo staff login is created on first seed; its generated password is
# displayed once so no reusable credential needs to live in the repository.
DEMO_ADMIN_EMAIL = "admin@gmail.com"
DEMO_ADMIN_NAME = "Admin"


def load_json(name):
    for folder in (db.DATA_DIR, db.BASE_DIR):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
    raise FileNotFoundError(f"{name} not found in data/ or project root")


# ---- per-table upserts ---------------------------------------------------

def seed_policies(conn):
    data = load_json("policies.json")
    count = 0
    for policy in data.get("policies", []):
        vehicle = policy.get("vehicle", {})
        conn.execute(
            """
            INSERT INTO policies (policy_no, holder_first_name, city, make_model, reg_no,
                                  first_registration_date, idv_inr, start_date, end_date,
                                  zero_dep_addon, ncb_percent, base_od_premium_inr)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(policy_no) DO UPDATE SET
                holder_first_name = excluded.holder_first_name,
                city = excluded.city,
                make_model = excluded.make_model,
                reg_no = excluded.reg_no,
                first_registration_date = excluded.first_registration_date,
                idv_inr = excluded.idv_inr,
                start_date = excluded.start_date,
                end_date = excluded.end_date,
                zero_dep_addon = excluded.zero_dep_addon,
                ncb_percent = excluded.ncb_percent,
                base_od_premium_inr = excluded.base_od_premium_inr
            """,
            (
                policy["policy_no"],
                policy["holder_first_name"],
                policy.get("city"),
                vehicle.get("make_model"),
                vehicle.get("reg_no"),
                vehicle.get("first_registration_date"),
                policy.get("idv_inr"),
                policy.get("start_date"),
                policy.get("end_date"),
                1 if policy.get("zero_dep_addon") else 0,
                policy.get("ncb_percent"),
                policy.get("base_od_premium_inr"),
            ),
        )
        count += 1
    return count


def seed_garages(conn):
    data = load_json("garages.json")
    count = 0
    for garage in data.get("garages", []):
        conn.execute(
            """
            INSERT INTO garages (garage_id, name, city, network)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(garage_id) DO UPDATE SET
                name = excluded.name,
                city = excluded.city,
                network = excluded.network
            """,
            (garage["garage_id"], garage["name"], garage.get("city"), 1 if garage.get("network") else 0),
        )
        count += 1
    return count


def seed_claims(conn):
    data = load_json("seed_claims.json")
    count = 0
    for claim in data.get("claims", []):
        estimate_lines = [
            line for line in claim.get("estimate", []) if isinstance(line, dict)
        ]
        estimate_total = (
            sum(int(line.get("amount_inr", 0)) for line in estimate_lines)
            if estimate_lines else None
        )
        estimate_status = "verified" if estimate_lines else "none"
        conn.execute(
            """
            INSERT INTO claims (claim_id, policy_no, claim_type, incident_date, reported_at,
                                garage_id, description, declarations, documents_submitted,
                                estimate, estimate_total_inr, estimate_source, estimate_status,
                                status, status_updated_at, reminders_sent,
                                last_reminder_at, approved_amount_inr)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'seed', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(claim_id) DO UPDATE SET
                policy_no = excluded.policy_no,
                claim_type = excluded.claim_type,
                incident_date = excluded.incident_date,
                reported_at = excluded.reported_at,
                garage_id = excluded.garage_id,
                description = excluded.description,
                declarations = excluded.declarations,
                documents_submitted = excluded.documents_submitted,
                estimate = excluded.estimate,
                estimate_total_inr = excluded.estimate_total_inr,
                estimate_source = excluded.estimate_source,
                estimate_status = excluded.estimate_status
            """,
            (
                claim["claim_id"],
                claim["policy_no"],
                claim.get("claim_type"),
                claim.get("incident_date"),
                claim.get("reported_at"),
                claim.get("garage_id"),
                claim.get("description"),
                json.dumps(claim.get("declarations", {})),
                json.dumps(claim.get("documents_submitted", [])),
                json.dumps(claim.get("estimate", [])),
                estimate_total,
                estimate_status,
                claim.get("status"),
                claim.get("status_updated_at"),
                claim.get("reminders_sent", 0),
                claim.get("last_reminder_at"),
                claim.get("approved_amount_inr"),
            ),
        )
        count += 1
    return count


def seed_claim_events(conn):
    """Backfill the two status facts we actually have for each seeded claim.

    Every seeded claim records when it was reported and when its status last
    changed. We do not know any intermediate states, so none are invented.
    If a seeded claim already has events, they are left alone: an adjuster may
    have added a real status update since the last seed, and a restart must not
    erase it. A reset deletes the claims first, so this runs fresh.
    """
    data = load_json("seed_claims.json")
    count = 0
    for claim in data.get("claims", []):
        claim_id = claim["claim_id"]
        existing = conn.execute(
            "SELECT COUNT(*) FROM claim_status_events WHERE claim_id = ?",
            (claim_id,),
        ).fetchone()[0]
        if existing:
            continue
        reported_at = claim.get("reported_at")
        if not reported_at:
            continue
        conn.execute(
            "INSERT INTO claim_status_events (claim_id, status, note, created_at) "
            "VALUES (?, ?, ?, ?)",
            (claim_id, "SUBMITTED", "Claim filed.", reported_at),
        )
        count += 1
        status_updated_at = claim.get("status_updated_at")
        status = claim.get("status") or "SUBMITTED"
        if status_updated_at and (status_updated_at != reported_at or status != "SUBMITTED"):
            conn.execute(
                "INSERT INTO claim_status_events (claim_id, status, note, created_at) "
                "VALUES (?, ?, ?, ?)",
                (claim_id, status, "Status updated.", status_updated_at),
            )
            count += 1
    return count


def seed_demo_admin(conn):
    """Create the demo staff login if it is missing.

    Existing accounts are left alone, so re-seeding never resets a password.
    The generated password is shown only when the account is first created.
    """
    existing = conn.execute(
        "SELECT id FROM users WHERE email = ?", (DEMO_ADMIN_EMAIL,)
    ).fetchone()
    if existing is not None:
        return 0
    password = secrets.token_urlsafe(24)
    password_hash = bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt()
    ).decode("utf-8")
    conn.execute(
        "INSERT INTO users (name, email, password_hash, created_at, role) "
        "VALUES (?, ?, ?, ?, 'ops')",
        (
            DEMO_ADMIN_NAME,
            DEMO_ADMIN_EMAIL,
            password_hash,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    print(
        f"Created demo ops login: {DEMO_ADMIN_EMAIL}\n"
        f"One-time generated password: {password}\n"
        "Save this password now; it will not be displayed again."
    )
    return 1


# ---- public entry points -------------------------------------------------

def clear_seeded_tables(conn):
    """Remove seeded data (not user accounts) so files can be reloaded cleanly."""
    conn.execute("DELETE FROM policy_links")
    conn.execute("DELETE FROM notifications")
    conn.execute("DELETE FROM claim_status_events")
    conn.execute("DELETE FROM claim_photos")
    conn.execute("DELETE FROM claim_estimate_files")
    conn.execute("DELETE FROM claims")
    conn.execute("DELETE FROM garages")
    conn.execute("DELETE FROM policies")
    # Claims are cleared, so their uploaded photos have no owner any more.
    shutil.rmtree(db.UPLOAD_DIR, ignore_errors=True)


def seed_all(conn, reset=False):
    """Load the JSON data into the given connection. Caller commits."""
    db.init_db(conn)
    if reset:
        clear_seeded_tables(conn)
    loaded = {
        "policies": seed_policies(conn),
        "garages": seed_garages(conn),
        "claims": seed_claims(conn),
        "claim_status_events": seed_claim_events(conn),
        "demo_admin": seed_demo_admin(conn),
    }
    # Seeded claims predate the rules engine, so give them a stored
    # recommendation now. This is idempotent and only fills engine columns, so
    # restarting never rewrites an adjuster's status or the claim's history.
    loaded["engine_decisions"] = len(engine.backfill_decisions(conn))
    return loaded


def table_counts(conn):
    return {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("users", "sessions", "policies", "garages", "claims",
                      "claim_status_events", "notifications", "policy_links")
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Seed ClaimDesk's SQLite database from JSON.")
    parser.add_argument("--reset", action="store_true",
                        help="wipe seeded tables and policy links before loading (users are kept)")
    args = parser.parse_args(argv)

    try:
        [load_json(name) for name in SOURCES]
    except FileNotFoundError as exc:
        sys.exit(f"error: {exc}")

    conn = db.connect()
    try:
        loaded = seed_all(conn, reset=args.reset)
        conn.commit()
        counts = table_counts(conn)
    finally:
        conn.close()

    mode = "reset + reseed" if args.reset else "upsert"
    print(f"ClaimDesk seed ({mode}) -> {db.DB_PATH}")
    for table in ("policies", "garages", "claims", "claim_status_events"):
        print(f"  {table:<18} loaded {loaded[table]:>3}  | rows now {counts[table]:>3}")
    print(f"  engine decisions        filled {loaded['engine_decisions']:>3}")
    print(f"  users kept {counts['users']:>16}  | sessions {counts['sessions']:>3}"
          f"  | policy links {counts['policy_links']}")
    if loaded["demo_admin"]:
        print(f"  demo staff login  {DEMO_ADMIN_EMAIL} (password shown once above)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
