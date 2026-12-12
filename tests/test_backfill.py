"""Isolated regression tests for the engine-decision backfill.

The test process points ClaimDesk at a throwaway SQLite file and upload folder
before importing the app, so running this never touches data/claimdesk.db.

Run from the project root:

    python -m unittest tests.test_backfill -v
"""
import atexit
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from datetime import timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="claimdesk-backfill-test-"))
atexit.register(lambda: shutil.rmtree(TMP, ignore_errors=True))
os.environ["CLAIMDESK_DB"] = str(TMP / "claimdesk.db")
os.environ["CLAIMDESK_UPLOADS"] = str(TMP / "uploads")
sys.path.insert(0, str(ROOT))

# Importing the app seeds the scratch database and runs the backfill. Keep the
# one-time demo-admin password out of the test output.
with contextlib.redirect_stdout(io.StringIO()):
    import db
    import engine
    import ops_server
    import seed
    import server


SEED_STATUS = {
    claim["claim_id"]: claim.get("status")
    for claim in json.loads((ROOT / "seed_claims.json").read_text(encoding="utf-8"))["claims"]
}


def snapshot(conn):
    rows = conn.execute(
        "SELECT claim_id, status, status_updated_at, approved_amount_inr, "
        "reminders_sent, last_reminder_at, triage_rule, engine_status, "
        "engine_evaluated_at, flags, estimated_payable_inr, triage_reason, "
        "payable_breakdown, ncb_at_stake_inr FROM claims ORDER BY claim_id"
    ).fetchall()
    return [tuple(row) for row in rows]


def table_counts(conn):
    return {
        "claims": conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0],
        "events": conn.execute("SELECT COUNT(*) FROM claim_status_events").fetchone()[0],
        "notifications": conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0],
    }


class BackfillTests(unittest.TestCase):
    def setUp(self):
        # Every test starts from a freshly reset scratch database. This is the
        # isolated DB set through CLAIMDESK_DB above, never the live one.
        self.client = server.app.test_client()
        with contextlib.redirect_stdout(io.StringIO()):
            response = self.client.post("/api/admin/reset", json={})
        self.assertEqual(response.status_code, 200)
        self.reset_body = response.get_json()

    def test_seeded_claims_get_decisions_without_status_changes(self):
        self.assertEqual(self.reset_body.get("decisions"), 13)
        conn = db.connect()
        try:
            rows = conn.execute("SELECT * FROM claims ORDER BY claim_id").fetchall()
            self.assertEqual(len(rows), 13)
            for row in rows:
                self.assertTrue(row["triage_rule"], row["claim_id"])
                self.assertTrue(row["engine_status"], row["claim_id"])
                self.assertTrue(row["triage_reason"], row["claim_id"])
                self.assertTrue(row["engine_evaluated_at"], row["claim_id"])
                self.assertEqual(row["status"], SEED_STATUS[row["claim_id"]], row["claim_id"])
            self.assertEqual(table_counts(conn)["events"], 26)
            self.assertEqual(table_counts(conn)["notifications"], 0)
        finally:
            conn.close()

    def test_rerunning_backfill_is_a_noop(self):
        conn = db.connect()
        try:
            before = snapshot(conn)
            filled = engine.backfill_decisions(conn)
            after = snapshot(conn)
            self.assertEqual(filled, [])
            self.assertEqual(before, after)
        finally:
            conn.commit()
            conn.close()

    def test_backfill_preserves_adjuster_decision_and_history(self):
        target = "CL-0101"
        decided_at = "2026-12-10T11:30:00"
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE claims SET status = 'SETTLED', status_updated_at = ?, "
                "approved_amount_inr = 43210, triage_rule = NULL, engine_status = NULL, "
                "engine_evaluated_at = NULL, flags = NULL, estimated_payable_inr = NULL, "
                "triage_reason = NULL, payable_breakdown = NULL, ncb_at_stake_inr = NULL "
                "WHERE claim_id = ?",
                (decided_at, target),
            )
            conn.execute(
                "INSERT INTO claim_status_events "
                "(claim_id, status, note, created_at, actor_name) "
                "VALUES (?, 'SETTLED', 'Adjuster settled the claim.', ?, 'Test Adjuster')",
                (target, decided_at),
            )
            conn.commit()
            events_before = conn.execute(
                "SELECT COUNT(*) FROM claim_status_events WHERE claim_id = ?", (target,)
            ).fetchone()[0]
            notifications_before = table_counts(conn)["notifications"]

            filled = engine.backfill_decisions(conn)
            conn.commit()
            row = conn.execute("SELECT * FROM claims WHERE claim_id = ?", (target,)).fetchone()
            events_after = conn.execute(
                "SELECT COUNT(*) FROM claim_status_events WHERE claim_id = ?", (target,)
            ).fetchone()[0]
            actor_event = conn.execute(
                "SELECT note FROM claim_status_events WHERE claim_id = ? AND actor_name = ?",
                (target, "Test Adjuster"),
            ).fetchone()

            self.assertIn(target, filled)
            self.assertEqual(row["status"], "SETTLED")
            self.assertEqual(row["approved_amount_inr"], 43210)
            self.assertEqual(row["status_updated_at"], decided_at)
            self.assertEqual(events_after, events_before)
            self.assertIsNotNone(actor_event)
            self.assertEqual(actor_event["note"], "Adjuster settled the claim.")
            self.assertTrue(row["engine_status"])
            self.assertEqual(table_counts(conn)["notifications"], notifications_before)
            self.assertEqual(engine.backfill_decisions(conn), [])
        finally:
            conn.commit()
            conn.close()

    def test_legacy_partial_decision_gets_recommendation_only(self):
        target = "CL-0101"
        conn = db.connect()
        try:
            stored = dict(conn.execute(
                "SELECT triage_rule, flags, estimated_payable_inr, triage_reason "
                "FROM claims WHERE claim_id = ?", (target,),
            ).fetchone())
            # Simulate a row written by the earlier Level 2 build: rule and
            # explanation exist, but the separate recommendation column does not.
            conn.execute(
                "UPDATE claims SET engine_status = NULL, engine_evaluated_at = NULL "
                "WHERE claim_id = ?", (target,),
            )
            conn.commit()

            filled = engine.backfill_decisions(conn)
            conn.commit()
            row = conn.execute(
                "SELECT triage_rule, flags, estimated_payable_inr, triage_reason, "
                "engine_status FROM claims WHERE claim_id = ?", (target,),
            ).fetchone()

            self.assertIn(target, filled)
            self.assertTrue(row["engine_status"])
            for key in ("triage_rule", "flags", "estimated_payable_inr", "triage_reason"):
                self.assertEqual(row[key], stored[key], key)
        finally:
            conn.commit()
            conn.close()

    def test_new_claim_is_triaged_and_backfill_adds_no_outbox_rows(self):
        practice = json.loads((ROOT / "data" / "practice_claims.json").read_text(encoding="utf-8"))
        response = self.client.post("/api/claims", json=practice["claims"][0])
        created = response.get_json()
        self.assertEqual(response.status_code, 201, created)
        for field in ("status", "flags", "estimated_payable_inr",
                      "missing_documents", "notifications"):
            self.assertIn(field, created)
        self.assertTrue(created.get("triage_rule"))

        conn = db.connect()
        try:
            row = conn.execute("SELECT * FROM claims WHERE claim_id = ?", ("PC-1",)).fetchone()
            self.assertEqual(row["engine_status"], created["status"])
            self.assertEqual(row["triage_rule"], created["triage_rule"])
            notifications_before = table_counts(conn)["notifications"]
            before = snapshot(conn)
            self.assertEqual(engine.backfill_decisions(conn), [])
            conn.commit()
            self.assertEqual(snapshot(conn), before)
            self.assertEqual(table_counts(conn)["notifications"], notifications_before)
        finally:
            conn.commit()
            conn.close()

    def test_level1_customer_flow_still_works(self):
        email = f"isolated-{uuid.uuid4().hex[:8]}@example.com"
        response = self.client.post("/api/customer/register", json={
            "name": "Isolated Customer", "email": email,
            "password": "Isolated-pass-123",
        })
        self.assertEqual(response.status_code, 201, response.get_json())

        response = self.client.get("/api/customer/dashboard")
        dashboard = response.get_json()
        claims = (dashboard.get("active_claims") or []) + (dashboard.get("history") or [])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(dashboard["summary"]["total"], 13)
        self.assertEqual(len(claims), 13)
        for claim in claims:
            self.assertTrue(claim["engine_status"], claim["claim_id"])
            self.assertTrue(claim["triage_rule"], claim["claim_id"])

        response = self.client.get("/api/customer/claims/CL-0101")
        detail = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(detail["claim"]["engine_status"])
        self.assertIn("engine_agrees_with_status", detail["claim"])
        self.assertTrue(detail["timeline"])

        response = self.client.post("/api/customer/claims", json={
            "policy_no": "MP-1001", "reg_no": "KA-01-AB-1234", "claim_type": "glass",
            "incident_date": (engine.now_ist().date() - timedelta(days=10)).isoformat(),
            "garage_id": "G-01",
            "description": "Windscreen cracked by a stone on the highway.",
            "declarations": {"driver_had_valid_licence": True, "alcohol_involved": False,
                             "commercial_use": False, "cause": "collision"},
            "documents_submitted": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
            "estimate": [{"item": "Windscreen", "part_type": "glass", "amount_inr": 6000},
                         {"item": "Labour", "part_type": "labour", "amount_inr": 1000}],
        })
        filed = response.get_json()
        self.assertEqual(response.status_code, 201, filed)
        claim_id = filed["claim"]["claim_id"]

        detail = self.client.get(f"/api/customer/claims/{claim_id}").get_json()
        self.assertEqual(detail["claim"]["engine_status"], detail["claim"]["status"])
        self.assertTrue(detail["claim"]["triage_rule"])
        self.assertGreaterEqual(len(detail["timeline"]), 2)

    def test_ops_detail_shows_status_and_recommendation(self):
        conn = db.connect()
        try:
            claim = ops_server.claim_row(conn, "CL-0101")
            payload = ops_server.detail_payload(conn, claim)
        finally:
            conn.close()

        decision = payload.get("decision")
        self.assertIsNotNone(decision)
        self.assertTrue(decision["recommended_status"])
        self.assertTrue(decision["recommended_status_label"])
        self.assertEqual(decision["current_status"], payload["claim"]["status"])
        self.assertIsInstance(decision["agrees_with_current_status"], bool)
        self.assertTrue(decision["reason"])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
