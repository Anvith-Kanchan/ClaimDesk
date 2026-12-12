"""Isolated tests for ops queue priority classification and ordering."""
import atexit
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="claimdesk-priority-test-"))
atexit.register(lambda: shutil.rmtree(TMP, ignore_errors=True))
os.environ["CLAIMDESK_DB"] = str(TMP / "claimdesk.db")
os.environ["CLAIMDESK_UPLOADS"] = str(TMP / "uploads")
sys.path.insert(0, str(ROOT))

with contextlib.redirect_stdout(io.StringIO()):
    import engine
    import ops_server


NOW = datetime(2026, 12, 12, 12, 0)
OPS_COOKIE = "cd_ops_session"


def claim(claim_id, status, *, updated_at=NOW, reported_at=NOW,
          reminders_sent=0, flags=(), priority="normal"):
    return {
        "claim_id": claim_id,
        "status": status,
        "status_updated_at": engine.iso_ts(updated_at) if updated_at else None,
        "reported_at": engine.iso_ts(reported_at) if reported_at else None,
        "reminders_sent": reminders_sent,
        "flags": list(flags),
        "priority": priority,
    }


class ClaimPriorityTests(unittest.TestCase):
    def test_ops_queue_includes_priority_and_serves_filter_logic(self):
        client = ops_server.app.test_client()
        with ops_server.backend.db() as conn:
            staff = conn.execute(
                "SELECT id FROM users WHERE role = 'ops' ORDER BY id LIMIT 1"
            ).fetchone()
        self.assertIsNotNone(staff)
        token = ops_server.backend.start_session(staff["id"], scope="ops")
        client.set_cookie(OPS_COOKIE, token)

        response = client.get("/api/ops/queue")
        self.assertEqual(response.status_code, 200, response.get_json())
        claims = response.get_json()["claims"]
        self.assertTrue(claims)
        for item in claims:
            self.assertIn(item["priority"], ops_server.PRIORITY_RANK)
            self.assertTrue(item["priority_reason"])

        asset = client.get("/queue_logic.js")
        try:
            self.assertEqual(asset.status_code, 200)
            self.assertIn(b"filterAndSortClaims", asset.data)
        finally:
            asset.close()

    def test_review_priority_changes_only_after_sla_breach(self):
        on_boundary = claim(
            "CL-1", "MANUAL_REVIEW",
            updated_at=NOW - timedelta(hours=engine.SLA_BREACH_HOURS),
        )
        breached = claim(
            "CL-2", "MANUAL_REVIEW",
            updated_at=NOW - timedelta(hours=engine.SLA_BREACH_HOURS, seconds=1),
        )

        self.assertEqual(ops_server.claim_priority(on_boundary, NOW)["priority"], "normal")
        result = ops_server.claim_priority(breached, NOW)
        self.assertEqual(result["priority"], "urgent")
        self.assertIn("48-hour SLA", result["priority_reason"])

    def test_documents_pending_near_auto_close_needs_all_reminders(self):
        near_close = claim(
            "CL-3", "DOCS_PENDING",
            updated_at=NOW - timedelta(days=12),
            reminders_sent=engine.MAX_REMINDERS,
        )
        not_near_close = claim(
            "CL-4", "DOCS_PENDING",
            updated_at=NOW - timedelta(days=12) + timedelta(hours=1),
            reminders_sent=engine.MAX_REMINDERS,
        )
        reminders_remaining = claim(
            "CL-5", "DOCS_PENDING",
            updated_at=NOW - timedelta(days=14),
            reminders_sent=engine.MAX_REMINDERS - 1,
        )

        self.assertEqual(ops_server.claim_priority(near_close, NOW)["priority"], "urgent")
        self.assertEqual(ops_server.claim_priority(not_near_close, NOW)["priority"], "normal")
        self.assertEqual(ops_server.claim_priority(reminders_remaining, NOW)["priority"], "normal")

    def test_senior_review_and_risk_flags_are_high(self):
        senior = claim("CL-6", "SENIOR_REVIEW")
        flagged = claim(
            "CL-7", "MANUAL_REVIEW",
            flags=("HIGH_VALUE", "TOTAL_LOSS_CANDIDATE", "DUPLICATE_SUSPECTED"),
        )

        self.assertEqual(ops_server.claim_priority(senior, NOW)["priority"], "high")
        result = ops_server.claim_priority(flagged, NOW)
        self.assertEqual(result["priority"], "high")
        self.assertIn("High-value claim", result["priority_reason"])
        self.assertIn("Possible total-loss claim", result["priority_reason"])
        self.assertIn("Possible duplicate claim", result["priority_reason"])

    def test_approved_or_closed_claims_stay_low_even_with_risk_flags(self):
        for status in ("FAST_TRACK_APPROVED", "SETTLED", "REJECTED", "AUTO_CLOSED"):
            with self.subTest(status=status):
                result = ops_server.claim_priority(
                    claim("CL-8", status, flags=("HIGH_VALUE",)), NOW
                )
                self.assertEqual(result["priority"], "low")

    def test_missing_timestamps_are_normal_with_an_explanation(self):
        result = ops_server.claim_priority(
            claim("CL-9", "MANUAL_REVIEW", updated_at=None, reported_at=None),
            NOW,
        )

        self.assertEqual(result["priority"], "normal")
        self.assertIn("unavailable", result["priority_reason"])

    def test_queue_sort_is_priority_then_wait_then_stable_tie_break(self):
        items = [
            claim("Z-OLD", "MANUAL_REVIEW", updated_at=NOW - timedelta(days=3), priority="high"),
            claim("A-OLD", "MANUAL_REVIEW", updated_at=NOW - timedelta(days=3), priority="high"),
            claim("URGENT", "MANUAL_REVIEW", updated_at=NOW - timedelta(days=1), priority="urgent"),
            claim("MISSING", "MANUAL_REVIEW", updated_at=None, reported_at=None, priority="high"),
            claim("NEW", "MANUAL_REVIEW", updated_at=NOW - timedelta(hours=1), priority="high"),
        ]

        ordered = sorted(items, key=ops_server.queue_priority_sort_key)
        self.assertEqual(
            [item["claim_id"] for item in ordered],
            ["URGENT", "A-OLD", "Z-OLD", "NEW", "MISSING"],
        )
