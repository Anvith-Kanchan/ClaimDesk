"""ClaimDesk ops API — a separate app on its own port.

Runs alongside the customer app and shares the same SQLite database
(data/claimdesk.db) and claim-shaping helpers from server.py. It serves the
adjuster UI in ops/index.html and a small JSON API for the queue, claim detail
and the one status action.

Usage:  python ops_server.py          -> http://127.0.0.1:3001
        OPS_PORT=3101 python ops_server.py
"""
import functools
import json
import os
from datetime import datetime, timedelta

import bcrypt
from flask import Flask, g, jsonify, redirect, request, send_from_directory, url_for

import server as backend
import engine

OPS_DIR = os.path.join(backend.BASE_DIR, "ops")
OPS_COOKIE = "cd_ops_session"  # deliberately separate from the customer cookie
OPS_SESSION_DAYS = backend.SESSION_DAYS

# The staff actions this app allows. Triage itself runs in the backend when a
# claim is filed; ops only reviews the stored decision and moves the claim on.
# Each entry lists the statuses an adjuster may move a claim to, and the plain
# label shown on the action button.
TRANSITIONS = {
    "SUBMITTED": [
        ("MANUAL_REVIEW", "Send for review"),
        ("FAST_TRACK_APPROVED", "Approve claim"),
        ("DOCS_PENDING", "Request documents"),
    ],
    "DOCS_PENDING": [
        ("MANUAL_REVIEW", "Documents received"),
    ],
    "MANUAL_REVIEW": [
        ("SENIOR_REVIEW", "Escalate to senior review"),
        ("FAST_TRACK_APPROVED", "Approve claim"),
        ("DOCS_PENDING", "Request documents"),
    ],
    "SENIOR_REVIEW": [
        ("FAST_TRACK_APPROVED", "Approve claim"),
        ("REJECT_RECOMMENDED", "Recommend rejection"),
    ],
    "REJECT_RECOMMENDED": [
        ("REJECTED", "Reject claim"),
    ],
    "FAST_TRACK_APPROVED": [
        ("SETTLED", "Mark settled"),
    ],
    "CUSTOMER_CONFIRMATION_PENDING": [
        ("SETTLED", "Mark settled"),
    ],
    "AUTO_CLOSED": [],
    "SETTLED": [],
    "REJECTED": [],
}

NEEDS_ACTION = {
    "SUBMITTED", "DOCS_PENDING", "MANUAL_REVIEW", "SENIOR_REVIEW",
    "CUSTOMER_CONFIRMATION_PENDING", "REJECT_RECOMMENDED",
}
APPROVED = {"FAST_TRACK_APPROVED"}
CLOSED = {"SETTLED", "REJECTED", "AUTO_CLOSED"}

app = Flask(__name__, static_folder=None)


def json_body():
    return request.get_json(silent=True) or {}


# ---- ops authentication -------------------------------------------------
# Same primitives as the customer app (bcrypt hashes, hashed opaque tokens,
# server-side expiry) but a different cookie and an explicit scope + role
# check. A session is only valid for ops if it was issued by this app and
# belongs to an account whose role is 'ops'.

def current_ops():
    """Resolve the signed-in claims-staff member, or None."""
    token = request.cookies.get(OPS_COOKIE)
    if not token:
        return None
    token_hash = backend.hash_token(token)
    with backend.db() as conn:
        row = conn.execute(
            "SELECT u.id, u.name, u.email, u.role, s.expires_at "
            "FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.scope = 'ops'",
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        if datetime.fromisoformat(row["expires_at"]) <= backend.now_utc():
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            return None
        if row["role"] != "ops":
            return None
    return row


def require_ops(fn):
    """Reject the request with 401 unless a valid ops session is present."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_ops()
        if user is None:
            return jsonify({"error": "authentication required"}), 401
        g.ops_user = user
        return fn(*args, **kwargs)

    return wrapper


def ops_session_cookie(response, token):
    response.set_cookie(
        OPS_COOKIE,
        token,
        max_age=OPS_SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="Lax",
        secure=False,  # local dev over http; flip to True when served over https
        path="/",
    )
    return response


def queue_group(status):
    if status in NEEDS_ACTION:
        return "needs_action"
    if status in APPROVED:
        return "approved"
    return "closed"


PRIORITY_RANK = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
REVIEW_STATUSES = {"MANUAL_REVIEW", "SENIOR_REVIEW"}
HIGH_PRIORITY_FLAGS = {
    "HIGH_VALUE": "High-value claim",
    "TOTAL_LOSS_CANDIDATE": "Possible total-loss claim",
    "DUPLICATE_SUSPECTED": "Possible duplicate claim",
}


def claim_priority(claim, now=None):
    """Return a queue priority and its reason without changing claim state."""
    claim = dict(claim)
    status = str(claim.get("status") or "")
    if status in APPROVED or status in CLOSED:
        return {
            "priority": "low",
            "priority_reason": "Approved or closed; no active action is due.",
        }

    now = engine.parse_datetime(now) or engine.now_ist()
    updated_at = (
        engine.parse_datetime(claim.get("status_updated_at"))
        or engine.parse_datetime(claim.get("reported_at"))
    )
    waiting = now - updated_at if updated_at is not None else None

    if (
        status in REVIEW_STATUSES
        and waiting is not None
        and waiting > timedelta(hours=engine.SLA_BREACH_HOURS)
    ):
        return {
            "priority": "urgent",
            "priority_reason": (
                f"Review has exceeded the {engine.SLA_BREACH_HOURS}-hour SLA."
            ),
        }

    try:
        reminders_sent = max(0, int(claim.get("reminders_sent") or 0))
    except (TypeError, ValueError):
        reminders_sent = 0

    if (
        status == "DOCS_PENDING"
        and waiting is not None
        and reminders_sent >= engine.MAX_REMINDERS
    ):
        close_window = (
            timedelta(days=engine.AUTO_CLOSE_DAYS)
            - timedelta(hours=engine.REMINDER_INTERVAL_HOURS)
        )
        if waiting >= close_window:
            if waiting >= timedelta(days=engine.AUTO_CLOSE_DAYS):
                close_reason = (
                    f"the {engine.AUTO_CLOSE_DAYS}-day auto-close point has passed"
                )
            else:
                close_reason = (
                    "the auto-close point is within "
                    f"{engine.REMINDER_INTERVAL_HOURS // 24} days"
                )
            return {
                "priority": "urgent",
                "priority_reason": (
                    f"Required documents are missing; {close_reason}."
                ),
            }

    try:
        flags = claim.get("flags") or []
        if isinstance(flags, str):
            flags = json.loads(flags)
        flags = set(flags) if isinstance(flags, list) else set()
    except (TypeError, ValueError):
        flags = set()

    high_reasons = []
    if status == "SENIOR_REVIEW":
        high_reasons.append("Senior review needed")
    high_reasons.extend(
        reason for flag, reason in HIGH_PRIORITY_FLAGS.items() if flag in flags
    )
    if high_reasons:
        return {
            "priority": "high",
            "priority_reason": "; ".join(high_reasons) + ".",
        }

    reason = (
        "Open claim; waiting time is unavailable."
        if waiting is None
        else "Open claim with no higher-priority trigger."
    )
    return {"priority": "normal", "priority_reason": reason}


def queue_priority_sort_key(claim):
    """Sort higher priorities first, then longest-waiting with stable ties."""
    updated_at = (
        engine.parse_datetime(claim.get("status_updated_at"))
        or engine.parse_datetime(claim.get("reported_at"))
    )
    reported_at = engine.parse_datetime(claim.get("reported_at"))
    return (
        PRIORITY_RANK.get(claim.get("priority"), PRIORITY_RANK["normal"]),
        updated_at is None,
        updated_at or datetime.max,
        reported_at is None,
        reported_at or datetime.max,
        str(claim.get("claim_id") or ""),
    )


def claim_row(conn, claim_id):
    return conn.execute(
        "SELECT c.*, g.name AS garage_name, g.city AS garage_city, "
        "g.network AS garage_network, p.make_model, p.reg_no, p.holder_first_name, "
        "p.start_date AS cover_start, p.end_date AS cover_end, "
        "u.name AS user_name, u.email AS user_email "
        "FROM claims c "
        "LEFT JOIN garages g ON g.garage_id = c.garage_id "
        "LEFT JOIN policies p ON p.policy_no = c.policy_no "
        "LEFT JOIN users u ON u.id = c.user_id "
        "WHERE c.claim_id = ?",
        (claim_id,),
    ).fetchone()


def timeline_for(conn, claim, claim_out):
    events = conn.execute(
        "SELECT status, note, created_at, actor_user_id, actor_name "
        "FROM claim_status_events "
        "WHERE claim_id = ? ORDER BY created_at, id",
        (claim["claim_id"],),
    ).fetchall()
    return backend.build_timeline(claim, claim_out, events, include_actor=True)


def detail_payload(conn, claim):
    policies = conn.execute("SELECT * FROM policies").fetchall()
    policy_map = {row["policy_no"]: dict(row) for row in policies}
    claim_out = backend.serialize_claim(claim, policy_map)
    submitted = json.loads(claim["documents_submitted"] or "[]")
    declarations = json.loads(claim["declarations"] or "{}")
    estimate = json.loads(claim["estimate"] or "[]")
    required = set(backend.REQUIRED_DOCS.get(claim["claim_type"] or "", []))

    documents = [
        {
            "code": code,
            "label": label,
            "required": code in required,
            "submitted": code in submitted,
        }
        for code, label in backend.DOC_LABELS.items()
    ]

    timeline, timeline_source = timeline_for(conn, claim, claim_out)
    transitions = [
        {"status": status, "label": label}
        for status, label in TRANSITIONS.get(claim["status"], [])
    ]
    estimate_file = backend.latest_estimate_file(conn, claim["claim_id"])

    flags = json.loads(claim["flags"] or "[]")
    breakdown = json.loads(claim["payable_breakdown"] or "null")
    outbox = [
        {
            "id": row["id"],
            "audience": row["audience"],
            "template": row["template"],
            "created_at": row["created_at"],
            "payload": json.loads(row["payload"] or "{}"),
        }
        for row in conn.execute(
            "SELECT id, audience, template, payload, created_at FROM notifications "
            "WHERE claim_id = ? ORDER BY id DESC LIMIT 12",
            (claim["claim_id"],),
        ).fetchall()
    ]
    decision = None
    if claim["triage_rule"]:
        recommended_status = backend.column(claim, "engine_status")
        recommended_meta = backend.STATUS_META.get(recommended_status or "", {})
        current_meta = backend.STATUS_META.get(claim["status"], {})
        decision = {
            "rule": claim["triage_rule"],
            "reason": claim["triage_reason"],
            "flags": flags,
            "estimated_payable_inr": claim["estimated_payable_inr"],
            "ncb_at_stake_inr": claim["ncb_at_stake_inr"],
            "breakdown": breakdown,
            "missing_documents": claim_out["missing_documents"],
            # Recommendation and reality are shown side by side. The engine
            # never gets to relabel a status an adjuster has since set.
            "recommended_status": recommended_status,
            "recommended_status_label": recommended_meta.get(
                "label", recommended_status or ""
            ),
            "current_status": claim["status"],
            "current_status_label": current_meta.get("label", claim["status"]),
            "agrees_with_current_status": bool(
                recommended_status and recommended_status == claim["status"]
            ),
            "evaluated_at": backend.column(claim, "engine_evaluated_at"),
        }

    return {
        "claim": claim_out,
        "status_summary": backend.PLAIN_STATUS.get(claim["status"], claim_out["next_action"]),
        "customer": {
            "name": claim["user_name"] or claim["holder_first_name"],
            "email": claim["user_email"],
            "holder_first_name": claim["holder_first_name"],
        },
        "policy": {
            "policy_no": claim["policy_no"],
            "vehicle": claim["make_model"],
            "reg_no": claim["reg_no"],
            "start_date": claim["cover_start"],
            "end_date": claim["cover_end"],
        },
        "documents": documents,
        "photos": [
            backend.photo_out(row, f"/api/ops/claims/{claim['claim_id']}/photos")
            for row in backend.claim_photos(conn, claim["claim_id"])
        ],
        "declarations": declarations,
        "estimate": estimate,
        "estimate_file": backend.estimate_file_out(
            estimate_file,
            f"/api/ops/claims/{claim['claim_id']}/estimate",
        ),
        "can_verify_estimate": claim["status"] not in CLOSED
            and str(claim["claim_type"] or "").strip().lower() != "theft",
        "timeline": timeline,
        "timeline_source": timeline_source,
        "allowed_transitions": transitions,
        "note_required": True,
        "decision": decision,
        "outbox": outbox,
    }


@app.get("/")
def ops_portal():
    if current_ops() is None:
        return redirect(url_for("login_page"))
    return send_from_directory(OPS_DIR, "index.html")


@app.get("/queue_logic.js")
def queue_logic_asset():
    return send_from_directory(
        OPS_DIR, "queue_logic.js", mimetype="application/javascript"
    )


@app.get("/login")
def login_page():
    if current_ops() is not None:
        return redirect(url_for("ops_portal"))
    return send_from_directory(OPS_DIR, "login.html")


@app.get("/api/ops/health")
def health():
    return jsonify({"ok": True, "service": "claimdesk-ops"})


@app.post("/api/ops/login")
def ops_login():
    body = json_body()
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))

    with backend.db() as conn:
        row = conn.execute(
            "SELECT id, name, email, password_hash, role FROM users WHERE email = ?",
            (email,),
        ).fetchone()

    invalid = (jsonify({"error": "Invalid email or password."}), 401)
    if row is None or row["role"] != "ops":
        return invalid
    if not bcrypt.checkpw(password.encode("utf-8"), row["password_hash"].encode("utf-8")):
        return invalid

    token = backend.start_session(row["id"], scope="ops")
    response = jsonify({"user": {"id": row["id"], "name": row["name"], "email": row["email"]}})
    return ops_session_cookie(response, token)


@app.post("/api/ops/logout")
def ops_logout():
    token = request.cookies.get(OPS_COOKIE)
    if token:
        with backend.db() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash = ?",
                (backend.hash_token(token),),
            )
    response = jsonify({"ok": True})
    response.delete_cookie(OPS_COOKIE, path="/")
    return response


@app.get("/api/ops/me")
@require_ops
def ops_me():
    return jsonify({
        "user": {
            "id": g.ops_user["id"],
            "name": g.ops_user["name"],
            "email": g.ops_user["email"],
            "role": g.ops_user["role"],
        }
    })


@app.get("/api/ops/queue")
@require_ops
def queue():
    with backend.db() as conn:
        claims = conn.execute(
            "SELECT c.*, g.name AS garage_name, g.city AS garage_city, "
            "g.network AS garage_network, p.make_model, p.reg_no, p.holder_first_name, "
            "u.name AS user_name, u.email AS user_email "
            "FROM claims c "
            "LEFT JOIN garages g ON g.garage_id = c.garage_id "
            "LEFT JOIN policies p ON p.policy_no = c.policy_no "
            "LEFT JOIN users u ON u.id = c.user_id "
            "ORDER BY c.reported_at ASC"
        ).fetchall()
        policies = conn.execute("SELECT * FROM policies").fetchall()
        policy_map = {row["policy_no"]: dict(row) for row in policies}
        photo_counts = {
            row["claim_id"]: row["n"]
            for row in conn.execute(
                "SELECT claim_id, COUNT(*) AS n FROM claim_photos GROUP BY claim_id"
            )
        }

    items = []
    priority_now = engine.now_ist()
    counts = {"all": 0, "needs_action": 0, "approved": 0, "closed": 0}
    for claim in claims:
        item = backend.serialize_claim(claim, policy_map)
        item["holder_name"] = claim["user_name"] or claim["holder_first_name"]
        item["holder_email"] = claim["user_email"]
        item["group"] = queue_group(claim["status"])
        item["missing_count"] = len(item["missing_documents"])
        item["photo_count"] = photo_counts.get(claim["claim_id"], 0)
        item.update(claim_priority(claim, priority_now))
        counts["all"] += 1
        counts[item["group"]] += 1
        items.append(item)

    items.sort(key=queue_priority_sort_key)
    return jsonify({"claims": items, "counts": counts})


@app.get("/api/ops/claims/<claim_id>")
@require_ops
def claim_detail(claim_id):
    with backend.db() as conn:
        claim = claim_row(conn, claim_id)
        if claim is None:
            return jsonify({"error": "Claim not found."}), 404
        payload = detail_payload(conn, claim)
    return jsonify(payload)


@app.get("/api/ops/claims/<claim_id>/photos/<int:photo_id>")
@require_ops
def ops_claim_photo(claim_id, photo_id):
    """Serve one damage photo to a signed-in claims adjuster."""
    with backend.db() as conn:
        row = conn.execute(
            "SELECT * FROM claim_photos WHERE claim_id = ? AND id = ?",
            (claim_id, photo_id),
        ).fetchone()
    if row is None:
        return jsonify({"error": "Photo not found."}), 404
    return send_from_directory(
        os.path.join(backend.UPLOAD_DIR, row["claim_id"]),
        row["stored_name"],
        mimetype=row["content_type"],
        max_age=0,
    )


@app.get("/api/ops/claims/<claim_id>/estimate/<int:file_id>")
@require_ops
def ops_claim_estimate(claim_id, file_id):
    """Serve the customer's uploaded written estimate to claims staff."""
    with backend.db() as conn:
        row = conn.execute(
            "SELECT * FROM claim_estimate_files WHERE claim_id = ? AND id = ?",
            (claim_id, file_id),
        ).fetchone()
    if row is None:
        return jsonify({"error": "Estimate file not found."}), 404
    return send_from_directory(
        os.path.join(backend.UPLOAD_DIR, row["claim_id"], "estimates"),
        row["stored_name"],
        mimetype=row["content_type"],
        max_age=0,
    )


@app.post("/api/ops/claims/<claim_id>/estimate")
@require_ops
def verify_estimate(claim_id):
    """Replace an uploaded/total estimate with verified itemised lines.

    The engine then recomputes the recommendation. The operational status only
    moves while the claim is still waiting on the engine (SUBMITTED or
    DOCS_PENDING); an adjuster's later status is never overwritten.
    """
    body = json_body()
    items = body.get("items")
    if not isinstance(items, list) or not items:
        return jsonify({"error": "Add at least one itemised estimate line."}), 400
    clean = []
    total = 0
    for line in items[:100]:
        if not isinstance(line, dict):
            return jsonify({"error": "Each estimate line needs an item, part type and amount."}), 400
        item = str(line.get("item", "")).strip()
        part_type = str(line.get("part_type", "")).strip().lower()
        try:
            amount = int(line.get("amount_inr"))
        except (TypeError, ValueError):
            amount = 0
        if not item or len(item) > 120:
            return jsonify({"error": "Each estimate line needs a short item name."}), 400
        if part_type not in backend.ALLOWED_PART_TYPES:
            return jsonify({"error": "Choose a valid part type for every line."}), 400
        if amount <= 0 or amount > 50_000_000:
            return jsonify({"error": "Each amount must be a whole rupee value above zero."}), 400
        total += amount
        clean.append({"item": item, "part_type": part_type, "amount_inr": amount})
    if total > 100_000_000:
        return jsonify({"error": "That estimate total looks too high."}), 400

    note = str(body.get("note", "")).strip() or "Estimate verified and itemised."
    if len(note) < 3 or len(note) > 280:
        return jsonify({"error": "Keep the customer note between 3 and 280 characters."}), 400

    with backend.db() as conn:
        claim = claim_row(conn, claim_id)
        if claim is None:
            return jsonify({"error": "Claim not found."}), 404
        if claim["status"] in CLOSED:
            return jsonify({"error": "This claim is closed, so its estimate can no longer change."}), 400
        if (str(claim["claim_type"] or "").strip().lower() != "theft"
                and any(line["part_type"] == "total" for line in clean)):
            return jsonify({
                "error": "Choose an actual part type for each line; a single total cannot be depreciated."
            }), 400

        submitted = json.loads(claim["documents_submitted"] or "[]")
        if "REPAIR_ESTIMATE" not in submitted:
            submitted.append("REPAIR_ESTIMATE")
        verified_at = engine.iso_ts(engine.now_ist())
        source = claim["estimate_source"] or "ops"
        if source == "seed":
            source = "ops"
        conn.execute(
            "UPDATE claims SET estimate = ?, estimate_total_inr = ?, "
            "estimate_status = 'verified', estimate_source = ?, "
            "estimate_verified_at = ?, estimate_verified_by = ?, "
            "documents_submitted = ? WHERE claim_id = ?",
            (
                json.dumps(clean), total, source, verified_at,
                g.ops_user["name"], json.dumps(submitted), claim_id,
            ),
        )
        result, changed = backend.refresh_decision(
            conn, claim_id, note=note,
            actor_user_id=g.ops_user["id"], actor_name=g.ops_user["name"],
            notify=True,
        )
        claim = claim_row(conn, claim_id)
        payload = detail_payload(conn, claim)

    payload["ok"] = True
    payload["status_changed"] = bool(changed)
    payload["new_recommendation"] = result["status"] if result else None
    return jsonify(payload)


@app.post("/api/ops/claims/<claim_id>/status")
@require_ops
def update_status(claim_id):
    body = json_body()
    desired = str(body.get("status", "")).strip().upper()
    note = str(body.get("note", "")).strip()

    with backend.db() as conn:
        claim = claim_row(conn, claim_id)
        if claim is None:
            return jsonify({"error": "Claim not found."}), 404

        allowed = {status for status, _ in TRANSITIONS.get(claim["status"], [])}
        if desired not in allowed:
            return jsonify({
                "error": f"You can't move this claim from {claim['status']} to {desired or 'that status'}."
            }), 400
        if len(note) < 3:
            return jsonify({"error": "Add a short note for the customer."}), 400
        if len(note) > 280:
            return jsonify({"error": "Keep the note under 280 characters."}), 400

        approved_amount = None
        if desired == "FAST_TRACK_APPROVED":
            raw_amount = body.get("approved_amount_inr")
            try:
                approved_amount = int(raw_amount)
            except (TypeError, ValueError):
                return jsonify({"error": "Enter the approved payout amount in rupees."}), 400
            if approved_amount <= 0:
                return jsonify({"error": "The approved amount must be greater than zero."}), 400
            if approved_amount > 100_000_000:
                return jsonify({"error": "That approved amount looks too high."}), 400

        updated_at = engine.iso_ts(engine.now_ist())
        if approved_amount is None:
            conn.execute(
                "UPDATE claims SET status = ?, status_updated_at = ? WHERE claim_id = ?",
                (desired, updated_at, claim_id),
            )
        else:
            conn.execute(
                "UPDATE claims SET status = ?, status_updated_at = ?, approved_amount_inr = ? "
                "WHERE claim_id = ?",
                (desired, updated_at, approved_amount, claim_id),
            )
        backend.record_status_event(
            conn, claim_id, desired, note, updated_at,
            actor_user_id=g.ops_user["id"], actor_name=g.ops_user["name"],
        )

        claim = claim_row(conn, claim_id)
        payload = detail_payload(conn, claim)

    payload["ok"] = True
    return jsonify(payload)


if __name__ == "__main__":
    app.run(
        host=os.environ.get("OPS_HOST", "127.0.0.1"),
        port=int(os.environ.get("OPS_PORT", "3001")),
        debug=False,
    )
