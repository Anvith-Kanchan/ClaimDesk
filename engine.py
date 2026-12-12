"""ClaimDesk Level 2 rules engine.

Pure-ish implementation of the SureDrive policy rules (Part A) and the claims
ops playbook (Part B).  The engine only reads the database to answer questions
that depend on other claims (duplicate suspicion, zero-dep usage); every
decision it returns is derived from the supplied claim and policy, never from
an LLM.

Keep the rule ids and wording in this file so the API response, the ops
decision panel and the tests all describe the same decision.
"""
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

# The brief fixes all timestamps in IST and says to omit the timezone suffix.
IST = timezone(timedelta(hours=5, minutes=30))

DEDUCTIBLE_INR = 1000
HIGH_VALUE_LIMIT_INR = 100_000
FAST_TRACK_LIMIT_INR = 25_000
METAL_LOSS_RATIO = Decimal("0.75")
EARLY_CLAIM_DAYS = 15
LATE_INTIMATION_DAYS = 7
DUPLICATE_WINDOW_DAYS = 3
REMINDER_INTERVAL_HOURS = 72
AUTO_CLOSE_DAYS = 15
SLA_BREACH_HOURS = 48
MAX_REMINDERS = 3

# Statuses that consume one of the two zero-dep approvals in a policy year.
APPROVED_STATUSES = ("FAST_TRACK_APPROVED", "APPROVED", "SETTLED")
# Claims ignored when looking for a suspected duplicate.
DUPLICATE_IGNORED_STATUSES = ("REJECTED", "AUTO_CLOSED")

# B1: documents required by claim type.
REQUIRED_DOCS = {
    "accident": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
    "theft": ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
    "flood": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "glass": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
}

# M-4: flat depreciation by part type. Metal is age-based and handled below.
FLAT_DEPRECIATION = {
    "plastic": Decimal("0.50"),
    "rubber": Decimal("0.50"),
    "fibreglass": Decimal("0.30"),
    "glass": Decimal("0.00"),
    "paint": Decimal("0.25"),
    "labour": Decimal("0.00"),
}

# M-4: metal depreciation by completed car age in months.
METAL_DEPRECIATION = (
    (6, Decimal("0.00")),
    (12, Decimal("0.05")),
    (24, Decimal("0.10")),
    (36, Decimal("0.15")),
    (48, Decimal("0.25")),
    (60, Decimal("0.35")),
)

# Canonical flag order. The API contract compares flags as a set, but a stable
# order keeps the ops panel and audit text readable.
FLAG_ORDER = [
    "POLICY_INACTIVE",
    "EXCLUSION",
    "EARLY_CLAIM",
    "LATE_INTIMATION",
    "DUPLICATE_SUSPECTED",
    "TOTAL_LOSS_CANDIDATE",
    "HIGH_VALUE",
    "ZERO_DEP_EXHAUSTED",
    "NCB_ADVISORY",
]

# Each winning rule owns exactly one status. Used when a decision written by an
# earlier build has a rule but predates the separate engine_status column.
RULE_STATUS = {
    "R1": "REJECT_RECOMMENDED",
    "R2": "REJECT_RECOMMENDED",
    "R3": "DOCS_PENDING",
    "R4": "SENIOR_REVIEW",
    "R5": "MANUAL_REVIEW",
    "R6": "CUSTOMER_CONFIRMATION_PENDING",
    "R7": "FAST_TRACK_APPROVED",
    "R8": "MANUAL_REVIEW",
}


# ---- time and number helpers -------------------------------------------

def now_ist():
    """Current wall-clock time in IST, as a naive datetime."""
    return datetime.now(IST).replace(tzinfo=None)


def iso_ts(value):
    """Format a datetime the way the contract specifies: IST, no suffix."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(IST).replace(tzinfo=None)
    return value.isoformat(timespec="seconds")


def parse_date(value):
    """Parse a date or the date part of an ISO timestamp."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if "T" in text:
        text = text.split("T", 1)[0]
    elif " " in text:
        text = text.split(" ", 1)[0]
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_datetime(value):
    """Parse an ISO timestamp as naive IST.

    Seeded rows are already naive IST.  Older customer rows were written with
    a UTC offset, so convert those back to IST before doing date arithmetic.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            day = parse_date(text)
            if day is None:
                return None
            parsed = datetime(day.year, day.month, day.day)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(IST).replace(tzinfo=None)
    return parsed


def round_rupees(value):
    """Round to the nearest rupee, half-up (the way money is normally shown)."""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def full_months(start, end):
    """Completed calendar months from ``start`` to ``end``.

    A month only counts when the same day-of-month has been reached, exactly as
    the M-4 table requires.  Returns a negative number if ``end`` is earlier.
    """
    if start is None or end is None:
        return 0
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return months


def metal_depreciation(age_months):
    for ceiling, rate in METAL_DEPRECIATION:
        if age_months <= ceiling:
            return rate
    return Decimal("0.40")


def depreciation_rate(part_type, age_months):
    """M-4 rate for one estimate line.

    ``total`` is only meaningful for theft, where the payout is IDV-based; if
    it ever arrives on a non-theft claim we treat it like a metal body part.
    Unknown part names get no depreciation rather than an invented rate.
    """
    key = str(part_type or "").strip().lower()
    if key == "metal" or key == "total":
        return metal_depreciation(age_months)
    return FLAT_DEPRECIATION.get(key, Decimal("0.00"))


# ---- JSON / row helpers -------------------------------------------------

def _mapping(row):
    return dict(row) if row is not None and not isinstance(row, dict) else (row or {})


def _json_load(value, fallback):
    if value is None or value == "":
        return fallback
    if isinstance(value, (list, dict)):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return fallback
    return parsed if isinstance(parsed, type(fallback)) else fallback


def _claim_field(claim, key, default=None):
    claim = _mapping(claim)
    return claim.get(key, default)


def _policy_field(policy, key, default=None):
    policy = _mapping(policy)
    return policy.get(key, default)


def _estimate_lines(claim):
    lines = _claim_field(claim, "estimate", [])
    if isinstance(lines, str):
        lines = _json_load(lines, [])
    if not isinstance(lines, list):
        return []
    clean = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        try:
            amount = int(line.get("amount_inr", 0))
        except (TypeError, ValueError):
            amount = 0
        clean.append({
            "item": str(line.get("item", "")).strip(),
            "part_type": str(line.get("part_type", "")).strip().lower(),
            "amount_inr": max(amount, 0),
        })
    return clean


ESTIMATE_USABLE_STATUSES = ("verified", "itemised")


def estimate_state(claim):
    """How usable the customer's repair estimate is.

    ``none``       no estimate was provided
    ``total_only`` one total was entered; it cannot be split by part type
    ``uploaded``   a written estimate was uploaded and awaits staff verification
    ``verified``   itemised lines are available (or the row predates the fields)
    """
    raw = str(_claim_field(claim, "estimate_status", "") or "").strip().lower()
    lines = _estimate_lines(claim)
    if raw in ESTIMATE_USABLE_STATUSES and lines:
        return "verified"
    if raw == "uploaded":
        return "uploaded"
    if raw == "total_only":
        return "total_only"
    # Seeded and practice claims predate the estimate fields. Existing itemised
    # lines are real data, so treat them as verified rather than re-asking.
    if lines:
        return "verified"
    return "none"


def estimate_usable(claim, claim_type=None):
    """True when the engine may calculate and show a payout.

    A theft payout is IDV-based and needs no repair estimate. Every other claim
    needs verified, itemised lines so the part-type reductions are real.
    """
    kind = str(claim_type or _claim_field(claim, "claim_type", "")).strip().lower()
    if kind == "theft":
        return True
    return estimate_state(claim) == "verified"


def estimate_gross(claim):
    """The customer's stated gross repair cost, itemised or total-only."""
    lines = _estimate_lines(claim)
    if lines:
        return sum(line["amount_inr"] for line in lines)
    try:
        return max(0, int(_claim_field(claim, "estimate_total_inr", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _documents(claim):
    docs = _claim_field(claim, "documents_submitted", [])
    if isinstance(docs, str):
        docs = _json_load(docs, [])
    if not isinstance(docs, list):
        return []
    return [str(doc) for doc in docs]


def _declarations(claim):
    value = _claim_field(claim, "declarations", {})
    if isinstance(value, str):
        value = _json_load(value, {})
    return value if isinstance(value, dict) else {}


def _flag_sort(flags):
    return sorted(set(flags), key=lambda flag: (
        FLAG_ORDER.index(flag) if flag in FLAG_ORDER else len(FLAG_ORDER),
        flag,
    ))


# ---- policy checks ------------------------------------------------------

def policy_active(policy, incident):
    start = parse_date(_policy_field(policy, "start_date"))
    end = parse_date(_policy_field(policy, "end_date"))
    if incident is None or start is None or end is None:
        return False
    return start <= incident <= end


def exclusion_reason(claim):
    """M-6.  Return a short plain reason, or None when no exclusion applies."""
    declarations = _declarations(claim)
    licence = declarations.get("driver_had_valid_licence")
    if licence is False or licence == 0:
        return "the driver did not have a valid licence"
    alcohol = declarations.get("alcohol_involved")
    if alcohol is True or alcohol == 1:
        return "alcohol or drugs were involved"
    commercial = declarations.get("commercial_use")
    if commercial is True or commercial == 1:
        return "the private car was used commercially"
    cause = str(declarations.get("cause", "")).strip().lower()
    if any(word in cause for word in ("mechanical", "electrical", "wear")):
        return "the cause was a mechanical or electrical breakdown, or wear and tear"
    return None


def missing_documents(claim_type, submitted):
    required = REQUIRED_DOCS.get(str(claim_type or "").lower(), [])
    return [doc for doc in required if doc not in submitted]


def ncb_at_stake(policy):
    """M-9.  ncb_percent x base_od_premium, rounded to the nearest rupee."""
    try:
        percent = Decimal(str(_policy_field(policy, "ncb_percent", 0) or 0))
        base = Decimal(str(_policy_field(policy, "base_od_premium_inr", 0) or 0))
    except (TypeError, ValueError):
        return 0
    return max(0, round_rupees(percent * base / Decimal(100)))


# ---- other-claim lookups ------------------------------------------------

def approved_claims_in_year(conn, policy, incident, exclude_claim_id=None):
    """Count approved claims for this policy whose incident is in the year."""
    start = parse_date(_policy_field(policy, "start_date"))
    end = parse_date(_policy_field(policy, "end_date"))
    if start is None or end is None:
        return 0
    placeholders = ",".join("?" for _ in APPROVED_STATUSES)
    rows = conn.execute(
        f"SELECT claim_id, incident_date, status FROM claims "
        f"WHERE policy_no = ? AND status IN ({placeholders})",
        (_policy_field(policy, "policy_no"), *APPROVED_STATUSES),
    ).fetchall()
    count = 0
    for row in rows:
        if exclude_claim_id and row["claim_id"] == exclude_claim_id:
            continue
        other = parse_date(row["incident_date"])
        if other is not None and start <= other <= end:
            count += 1
    return count


def duplicate_suspected(conn, claim, incident, exclude_claim_id=None):
    """B2.  Another live claim on the policy within 3 days of this incident."""
    if incident is None:
        return False
    policy_no = _claim_field(claim, "policy_no")
    placeholders = ",".join("?" for _ in DUPLICATE_IGNORED_STATUSES)
    rows = conn.execute(
        f"SELECT claim_id, incident_date FROM claims "
        f"WHERE policy_no = ? AND claim_id <> ? "
        f"AND status NOT IN ({placeholders})",
        (policy_no, exclude_claim_id or _claim_field(claim, "claim_id", ""),
         *DUPLICATE_IGNORED_STATUSES),
    ).fetchall()
    for row in rows:
        other = parse_date(row["incident_date"])
        if other is not None and abs((other - incident).days) <= DUPLICATE_WINDOW_DAYS:
            return True
    return False


def garage_is_network(conn, garage_id):
    if not garage_id:
        return False
    row = conn.execute(
        "SELECT network FROM garages WHERE garage_id = ?", (garage_id,)
    ).fetchone()
    return bool(row and row["network"])


# ---- payout -------------------------------------------------------------

def calculate_payout(claim, policy, incident, zero_dep_eligible):
    """Part A payout estimate with a per-line explanation.

    Theft is IDV-based.  Everything else sums each line after depreciation,
    subtracts the compulsory deductible, clamps to [0, IDV] and rounds once.
    """
    claim_type = str(_claim_field(claim, "claim_type", "")).strip().lower()
    lines = _estimate_lines(claim)
    gross = sum(line["amount_inr"] for line in lines)
    try:
        idv = int(_policy_field(policy, "idv_inr", 0) or 0)
    except (TypeError, ValueError):
        idv = 0
    idv = max(idv, 0)

    if claim_type == "theft":
        payable = max(0, min(idv - DEDUCTIBLE_INR, idv))
        return {
            "mode": "theft",
            "idv_inr": idv,
            "gross_estimate_inr": gross,
            "deductible_inr": DEDUCTIBLE_INR,
            "zero_dep_applied": False,
            "payable_inr": round_rupees(payable),
            "lines": [{
                "item": line["item"],
                "part_type": line["part_type"],
                "amount_inr": line["amount_inr"],
                "depreciation_percent": 0,
                "after_depreciation_inr": line["amount_inr"],
            } for line in lines],
            "note": "For theft the payout is the IDV minus the ₹1,000 deductible.",
        }

    car_age_months = full_months(
        parse_date(_policy_field(policy, "first_registration_date")), incident
    )
    explained = []
    total_after = Decimal("0")
    for line in lines:
        rate = Decimal("0") if zero_dep_eligible else depreciation_rate(
            line["part_type"], car_age_months
        )
        after = Decimal(line["amount_inr"]) * (Decimal("1") - rate)
        total_after += after
        explained.append({
            "item": line["item"],
            "part_type": line["part_type"],
            "amount_inr": line["amount_inr"],
            "depreciation_percent": int((rate * 100).to_integral_value()),
            "after_depreciation_inr": round_rupees(after),
        })

    raw = total_after - Decimal(DEDUCTIBLE_INR)
    payable = max(Decimal("0"), min(raw, Decimal(idv)))
    return {
        "mode": "estimate",
        "idv_inr": idv,
        "gross_estimate_inr": gross,
        "car_age_months": car_age_months,
        "deductible_inr": DEDUCTIBLE_INR,
        "zero_dep_applied": bool(zero_dep_eligible),
        "total_after_depreciation_inr": round_rupees(total_after),
        "payable_inr": round_rupees(payable),
        "lines": explained,
        "note": (
            "Zero-depreciation cover applied; no depreciation on parts."
            if zero_dep_eligible
            else "Depreciation applied by part type and car age."
        ),
    }


# ---- flags and triage ---------------------------------------------------

def compute_flags(conn, claim, policy, incident, reported, payout,
                  approved_count, exclude_claim_id=None, gross_override=None):
    """B2 flags.  Rule flags (POLICY_INACTIVE, EXCLUSION, NCB_ADVISORY) are
    added by :func:`triage` because they only apply when that rule wins.
    """
    flags = set()
    start = parse_date(_policy_field(policy, "start_date"))
    if start is not None and incident is not None:
        days_after_start = (incident - start).days
        if 0 <= days_after_start < EARLY_CLAIM_DAYS:
            flags.add("EARLY_CLAIM")

    if incident is not None and reported is not None:
        if (reported.date() - incident).days > LATE_INTIMATION_DAYS:
            flags.add("LATE_INTIMATION")

    if duplicate_suspected(conn, claim, incident, exclude_claim_id):
        flags.add("DUPLICATE_SUSPECTED")

    claim_type = str(_claim_field(claim, "claim_type", "")).strip().lower()
    gross = gross_override if gross_override is not None else estimate_gross(claim)
    try:
        idv = Decimal(str(_policy_field(policy, "idv_inr", 0) or 0))
    except (TypeError, ValueError):
        idv = Decimal("0")
    if claim_type != "theft" and idv > 0 and Decimal(gross) > METAL_LOSS_RATIO * idv:
        flags.add("TOTAL_LOSS_CANDIDATE")

    if payout > HIGH_VALUE_LIMIT_INR:
        flags.add("HIGH_VALUE")

    if bool(_policy_field(policy, "zero_dep_addon", False)) and approved_count >= 2:
        flags.add("ZERO_DEP_EXHAUSTED")

    return flags


def triage(conn, claim, policy):
    """Run the full Level 2 pipeline and return the API/UI decision object."""
    claim = _mapping(claim)
    policy = _mapping(policy)
    claim_id = claim.get("claim_id")
    incident = parse_date(claim.get("incident_date"))
    reported = parse_datetime(claim.get("reported_at")) or now_ist()
    claim_type = str(claim.get("claim_type", "")).strip().lower()
    state = estimate_state(claim)
    usable = estimate_usable(claim, claim_type)
    gross = estimate_gross(claim)

    active = policy_active(policy, incident)
    submitted = _documents(claim)
    missing = missing_documents(claim_type, submitted)
    exclusion = exclusion_reason(claim)
    approved_count = approved_claims_in_year(
        conn, policy, incident, exclude_claim_id=claim_id
    )
    zero_dep_eligible = bool(_policy_field(policy, "zero_dep_addon", False)) and approved_count < 2

    breakdown = calculate_payout(claim, policy, incident, zero_dep_eligible)
    base_payout = int(breakdown["payable_inr"]) if usable else 0
    ncb = ncb_at_stake(policy)
    network = garage_is_network(conn, claim.get("garage_id"))

    flags = compute_flags(
        conn, claim, policy, incident, reported,
        base_payout if usable else gross,
        approved_count, exclude_claim_id=claim_id, gross_override=gross,
    )

    rule = None
    status = None
    payout = base_payout if usable else None
    reason = ""
    customer_note = ""

    if not active:
        rule = "R1"
        status = "REJECT_RECOMMENDED"
        flags.add("POLICY_INACTIVE")
        payout = 0
        reason = (
            f"R1: policy {policy.get('policy_no') or claim.get('policy_no')} was not active "
            f"on {incident.isoformat() if incident else 'the incident date'} "
            f"(cover {policy.get('start_date')} to {policy.get('end_date')}) → reject recommended."
        )
        customer_note = "We are completing our review of this claim."
    elif exclusion:
        rule = "R2"
        status = "REJECT_RECOMMENDED"
        flags.add("EXCLUSION")
        payout = 0
        reason = f"R2: exclusion applies — {exclusion} → reject recommended."
        customer_note = "We are completing our review of this claim."
    elif missing:
        rule = "R3"
        status = "DOCS_PENDING"
        if missing == ["REPAIR_ESTIMATE"]:
            reason = (
                "R3: no repair estimate provided → documents pending."
            )
            customer_note = (
                "Upload your garage's written repair estimate. You don't need "
                "to price the parts yourself."
            )
        else:
            reason = (
                "R3: required documents missing — "
                f"{', '.join(missing)} → documents pending."
            )
            customer_note = (
                "We need these documents before the review can continue: "
                f"{', '.join(missing)}."
            )
    elif state == "uploaded" and not usable:
        rule = "R3"
        status = "DOCS_PENDING"
        reason = (
            "R3: written repair estimate uploaded, verification pending "
            "→ documents pending."
        )
        customer_note = (
            "We've received your garage's estimate. Our team will verify it "
            "before the review continues."
        )
    elif claim_type == "theft" or "TOTAL_LOSS_CANDIDATE" in flags or "HIGH_VALUE" in flags:
        rule = "R4"
        status = "SENIOR_REVIEW"
        reasons = []
        if claim_type == "theft":
            reasons.append("theft claim")
        if "TOTAL_LOSS_CANDIDATE" in flags:
            reasons.append(
                f"gross estimate exceeds 75% of IDV"
            )
        if "HIGH_VALUE" in flags:
            if usable:
                reasons.append(f"estimated payout ₹{base_payout:,} is above ₹1,00,000")
            else:
                reasons.append(f"stated repair total ₹{gross:,} is above ₹1,00,000")
        reason = f"R4: {'; '.join(reasons)} → senior review."
        customer_note = "A senior assessor is giving this claim a second review."
    elif flags & {"EARLY_CLAIM", "LATE_INTIMATION", "DUPLICATE_SUSPECTED"}:
        rule = "R5"
        status = "MANUAL_REVIEW"
        reasons = []
        if "EARLY_CLAIM" in flags:
            reasons.append("incident is within 15 days of policy start")
        if "LATE_INTIMATION" in flags:
            days = (reported.date() - incident).days if incident else 0
            reasons.append(f"reported {days} days after the incident")
        if "DUPLICATE_SUSPECTED" in flags:
            reasons.append("another live claim on this policy is within 3 days")
        reason = f"R5: {'; '.join(reasons)} → manual review."
        customer_note = "An assessor is reviewing this claim."
    elif usable and ncb > 0 and base_payout < ncb:
        rule = "R6"
        status = "CUSTOMER_CONFIRMATION_PENDING"
        flags.add("NCB_ADVISORY")
        reason = (
            f"R6: estimated payout ₹{base_payout:,} is less than the NCB at stake "
            f"₹{ncb:,} → customer confirmation needed."
        )
        customer_note = (
            f"Your estimated payout is ₹{base_payout:,}. Claiming may reduce your "
            f"no-claim bonus by ₹{ncb:,}, so please confirm whether you want to proceed."
        )
    elif usable and base_payout <= FAST_TRACK_LIMIT_INR and network:
        rule = "R7"
        status = "FAST_TRACK_APPROVED"
        reason = (
            f"R7: payout ₹{base_payout:,} ≤ ₹25,000 and the garage is in the network "
            "→ fast track approved."
        )
        customer_note = (
            f"Approved for ₹{base_payout:,}. You can book the repair at your network garage."
        )
    else:
        rule = "R8"
        status = "MANUAL_REVIEW"
        if not usable:
            if state == "total_only":
                why = (
                    "only a total repair amount was provided; itemised lines are "
                    "needed before depreciation can be applied"
                )
            elif state == "uploaded":
                why = "the written estimate is waiting for staff verification"
            else:
                why = "there is no usable repair estimate yet"
        elif not network:
            why = "the garage is outside the network"
        elif base_payout > FAST_TRACK_LIMIT_INR:
            why = f"payout ₹{base_payout:,} is above the ₹25,000 fast-track limit"
        else:
            why = "it needs an assessor's review"
        reason = f"R8: {why} → manual review."
        customer_note = "An assessor is reviewing this claim."

    notifications = ["ACK"]
    if status == "DOCS_PENDING":
        notifications.append("DOCS_MISSING")
    elif status == "FAST_TRACK_APPROVED":
        notifications.append("APPROVED")
    elif status == "CUSTOMER_CONFIRMATION_PENDING":
        notifications.append("NCB_ADVISORY")
    # REJECT_RECOMMENDED deliberately sends no customer message.

    breakdown = dict(breakdown)
    if payout is None:
        # No usable estimate means no number may be presented as a payout.
        breakdown["payable_inr"] = None
        breakdown["payout_pending"] = True
        breakdown["estimate_state"] = state
    elif int(payout) != base_payout:
        breakdown["calculated_payable_inr"] = base_payout
        breakdown["payable_inr"] = int(payout)
        breakdown["overridden_by_rule"] = rule

    ordered_flags = _flag_sort(flags)
    return {
        "claim_id": claim_id,
        "status": status,
        "flags": ordered_flags,
        "estimated_payable_inr": int(payout) if payout is not None else None,
        "missing_documents": missing,
        "notifications": notifications,
        "triage_rule": rule,
        "triage_reason": reason,
        "customer_note": customer_note,
        "ncb_at_stake_inr": ncb,
        "payable_breakdown": breakdown,
        "customer_pays_inr": max(
            0, int(breakdown["gross_estimate_inr"]) - int(payout or 0)
        ),
        "policy_active": active,
        "exclusion_reason": exclusion,
        "zero_dep_applied": bool(breakdown.get("zero_dep_applied")),
        "approved_claims_in_year": approved_count,
        "garage_network": network,
        "estimate_state": state,
        "estimate_usable": usable,
    }


# ---- persistence --------------------------------------------------------

def apply_result(conn, claim_id, result, evaluated_at, update_status=True):
    """Store the engine's decision on the claim row.

    The engine's recommendation lives in its own columns
    (``engine_status``/``engine_evaluated_at``). The operational ``status`` is
    only written when ``update_status`` is true, which is right for a freshly
    filed claim. A backfill passes ``False`` so an adjuster's decision, its
    approved amount and the claim history survive untouched.
    """
    engine_status = result["status"]
    engine_fields = (
        json.dumps(result["flags"]),
        result["estimated_payable_inr"],
        result["triage_rule"],
        result["triage_reason"],
        json.dumps(result["payable_breakdown"]),
        result["ncb_at_stake_inr"],
        engine_status,
        evaluated_at,
        claim_id,
    )
    if update_status:
        conn.execute(
            "UPDATE claims SET status = ?, status_updated_at = ?, flags = ?, "
            "estimated_payable_inr = ?, triage_rule = ?, triage_reason = ?, "
            "payable_breakdown = ?, ncb_at_stake_inr = ?, engine_status = ?, "
            "engine_evaluated_at = ? WHERE claim_id = ?",
            (engine_status, evaluated_at, *engine_fields),
        )
    else:
        conn.execute(
            "UPDATE claims SET flags = ?, estimated_payable_inr = ?, "
            "triage_rule = ?, triage_reason = ?, payable_breakdown = ?, "
            "ncb_at_stake_inr = ?, engine_status = ?, engine_evaluated_at = ? "
            "WHERE claim_id = ?",
            engine_fields,
        )


def claims_without_decision(conn):
    """Claims that do not have a complete engine result yet.

    A legacy Level 2 row can have a rule but no recommendation (the separate
    ``engine_status`` column was added later), so both are checked.
    """
    return conn.execute(
        "SELECT * FROM claims "
        "WHERE triage_rule IS NULL OR triage_rule = '' "
        "OR engine_status IS NULL OR engine_status = '' "
        "ORDER BY claim_id"
    ).fetchall()


def backfill_decisions(conn, evaluated_at=None):
    """Run the rules engine for claims that have no stored decision yet.

    Seeded (and any pre-engine) claims get the same recommendation, flags and
    payout breakdown as a freshly filed claim, but *only* the engine-owned
    columns are written. The operational status, approved amount, status
    events, reminders and outbox are never touched, so:

      * an adjuster's decision always wins over the engine's suggestion;
      * re-running the backfill is a no-op once every claim has a decision;
      * no retrospective notifications are queued (and none can be duplicated).

    Returns the claim ids that were filled in.
    """
    at = iso_ts(parse_datetime(evaluated_at) if evaluated_at else now_ist())
    filled = []
    for claim in claims_without_decision(conn):
        rule = str(claim["triage_rule"] or "").strip()
        if rule and not claim["engine_status"] and rule in RULE_STATUS:
            # A decision from an earlier build already has the rule, flags and
            # payout. Only record the recommendation that rule implies; every
            # stored field is left exactly as it was.
            conn.execute(
                "UPDATE claims SET engine_status = ?, "
                "engine_evaluated_at = COALESCE(engine_evaluated_at, ?) "
                "WHERE claim_id = ?",
                (RULE_STATUS[rule], at, claim["claim_id"]),
            )
            filled.append(claim["claim_id"])
            continue
        policy = conn.execute(
            "SELECT * FROM policies WHERE policy_no = ?", (claim["policy_no"],)
        ).fetchone()
        if policy is None:
            # A claim without its policy cannot be judged; leave it untouched.
            continue
        result = triage(conn, claim, policy)
        apply_result(conn, claim["claim_id"], result, at, update_status=False)
        filled.append(claim["claim_id"])
    return filled


NOTIFICATION_AUDIENCE = {
    "ACK": "customer",
    "DOCS_MISSING": "customer",
    "APPROVED": "customer",
    "NCB_ADVISORY": "customer",
    "REMINDER": "customer",
    "AUTO_CLOSED": "customer",
    "SLA_BREACH": "ops_lead",
}


def notification_payload(result, template):
    payload = {
        "claim_id": result.get("claim_id"),
        "template": template,
        "status": result.get("status"),
        "estimated_payable_inr": result.get("estimated_payable_inr"),
        "ncb_at_stake_inr": result.get("ncb_at_stake_inr"),
    }
    if template == "DOCS_MISSING":
        payload["missing_documents"] = result.get("missing_documents", [])
    if template == "APPROVED":
        payload["amount_inr"] = result.get("estimated_payable_inr")
    if template == "NCB_ADVISORY":
        payload["payout_inr"] = result.get("estimated_payable_inr")
        payload["ncb_at_stake_inr"] = result.get("ncb_at_stake_inr")
    if template in {"REMINDER", "AUTO_CLOSED"}:
        payload["missing_documents"] = result.get("missing_documents", [])
    return payload


def add_notification(conn, claim_id, template, created_at, payload=None):
    conn.execute(
        "INSERT INTO notifications (claim_id, audience, template, payload, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            claim_id,
            NOTIFICATION_AUDIENCE.get(template, "customer"),
            template,
            json.dumps(payload or {"claim_id": claim_id, "template": template}),
            created_at,
        ),
    )


def record_notifications(conn, result, created_at, only_new=False):
    """Write the outbox rows for a decision.

    ``only_new`` skips templates the claim already has. It is used when an
    estimate is verified and triage is re-run, so the ACK or DOCS_MISSING row
    from filing cannot be duplicated.
    """
    templates = result.get("notifications", [])
    if only_new:
        existing = {
            row["template"] for row in conn.execute(
                "SELECT template FROM notifications WHERE claim_id = ?",
                (result["claim_id"],),
            ).fetchall()
        }
        templates = [template for template in templates if template not in existing]
    for template in templates:
        add_notification(
            conn, result["claim_id"], template, created_at,
            notification_payload(result, template),
        )
    return templates


# ---- SLA job ------------------------------------------------------------

def _sla_base(claim):
    return (
        parse_datetime(claim["last_reminder_at"])
        or parse_datetime(claim["status_updated_at"])
        or parse_datetime(claim["reported_at"])
    )


def _sla_status_base(claim):
    return parse_datetime(claim["status_updated_at"]) or parse_datetime(claim["reported_at"])


def run_sla(conn, now):
    """B5.  Return the list of actions taken at ``now``.

    The caller commits.  Reminders do not change status_updated_at (S2 measures
    auto-close from the last status change); auto-close does.  SLA breaches are
    deduplicated until the claim's status changes again.
    """
    now = parse_datetime(now) or now_ist()
    now_text = iso_ts(now)
    actions = []

    rows = conn.execute(
        "SELECT claim_id, status, reported_at, status_updated_at, reminders_sent, "
        "last_reminder_at, sla_breach_sent_at FROM claims ORDER BY claim_id"
    ).fetchall()

    for claim in rows:
        status = claim["status"]
        if status == "DOCS_PENDING":
            reminders = int(claim["reminders_sent"] or 0)
            if reminders < MAX_REMINDERS:
                base = _sla_base(claim)
                if base is not None and now - base >= timedelta(hours=REMINDER_INTERVAL_HOURS):
                    conn.execute(
                        "UPDATE claims SET reminders_sent = ?, last_reminder_at = ? "
                        "WHERE claim_id = ?",
                        (reminders + 1, now_text, claim["claim_id"]),
                    )
                    add_notification(
                        conn, claim["claim_id"], "REMINDER", now_text,
                        {
                            "claim_id": claim["claim_id"],
                            "template": "REMINDER",
                            "reminders_sent": reminders + 1,
                        },
                    )
                    actions.append({
                        "claim_id": claim["claim_id"],
                        "action": "REMINDER_SENT",
                    })
            else:
                base = _sla_status_base(claim)
                if base is not None and now - base >= timedelta(days=AUTO_CLOSE_DAYS):
                    conn.execute(
                        "UPDATE claims SET status = 'AUTO_CLOSED', status_updated_at = ? "
                        "WHERE claim_id = ?",
                        (now_text, claim["claim_id"]),
                    )
                    add_notification(
                        conn, claim["claim_id"], "AUTO_CLOSED", now_text,
                        {
                            "claim_id": claim["claim_id"],
                            "template": "AUTO_CLOSED",
                            "reason": "15 days passed with documents still missing",
                        },
                    )
                    _record_auto_close_event(conn, claim["claim_id"], now_text)
                    actions.append({
                        "claim_id": claim["claim_id"],
                        "action": "AUTO_CLOSED",
                    })
        elif status in {"MANUAL_REVIEW", "SENIOR_REVIEW"}:
            base = _sla_status_base(claim)
            if base is None or now - base <= timedelta(hours=SLA_BREACH_HOURS):
                continue
            last_breach = parse_datetime(claim["sla_breach_sent_at"])
            if last_breach is not None and last_breach >= base:
                continue
            conn.execute(
                "UPDATE claims SET sla_breach_sent_at = ? WHERE claim_id = ?",
                (now_text, claim["claim_id"]),
            )
            add_notification(
                conn, claim["claim_id"], "SLA_BREACH", now_text,
                {
                    "claim_id": claim["claim_id"],
                    "template": "SLA_BREACH",
                    "status": status,
                    "hours_since_update": round(
                        (now - base).total_seconds() / 3600, 1
                    ),
                },
            )
            actions.append({
                "claim_id": claim["claim_id"],
                "action": "SLA_BREACH",
            })

    return actions


def _record_auto_close_event(conn, claim_id, at):
    conn.execute(
        "INSERT INTO claim_status_events (claim_id, status, note, created_at) "
        "VALUES (?, 'AUTO_CLOSED', ?, ?)",
        (
            claim_id,
            "Automatically closed after 15 days with documents still missing.",
            at,
        ),
    )
