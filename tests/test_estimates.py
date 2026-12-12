"""Isolated tests for the two-phase repair-estimate intake.

The customer never has to price parts. They either upload the garage's written
estimate, enter a single total, or say they have no estimate yet. Only verified
itemised lines may produce a payout (theft is the IDV exception).

Run from the project root in its own process:

    python -m unittest tests.test_estimates -v
"""
import atexit
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="claimdesk-estimate-test-"))
atexit.register(lambda: shutil.rmtree(TMP, ignore_errors=True))
os.environ["CLAIMDESK_DB"] = str(TMP / "claimdesk.db")
os.environ["CLAIMDESK_UPLOADS"] = str(TMP / "uploads")
sys.path.insert(0, str(ROOT))

with contextlib.redirect_stdout(io.StringIO()):
    import db
    import engine
    import ops_server
    import server


OPS_COOKIE = "cd_ops_session"


def pdf_bytes():
    # Only the magic bytes matter; the server checks the real file type.
    return b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


class EstimateIntakeTests(unittest.TestCase):
    def setUp(self):
        self.customer = server.app.test_client()
        with contextlib.redirect_stdout(io.StringIO()):
            response = self.customer.post("/api/admin/reset", json={})
        self.assertEqual(response.status_code, 200, response.get_json())

        email = f"estimate-{uuid.uuid4().hex[:10]}@example.com"
        response = self.customer.post("/api/customer/register", json={
            "name": "Estimate Tester",
            "email": email,
            "password": "Estimate-pass-123",
        })
        self.assertEqual(response.status_code, 201, response.get_json())

        conn = db.connect()
        try:
            admin = conn.execute(
                "SELECT id, name FROM users WHERE role = 'ops' ORDER BY id LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(admin, "the isolated seed must create an ops user")
        self.admin_name = admin["name"]

        self.ops = ops_server.app.test_client()
        token = server.start_session(admin["id"], scope="ops")
        self.ops.set_cookie(OPS_COOKIE, token)

    # ---- helpers ------------------------------------------------------

    def base_payload(self, **overrides):
        payload = {
            "policy_no": "MP-1002",
            "reg_no": "MH-12-CD-5678",
            "claim_type": "accident",
            "incident_date": (engine.now_ist().date() - timedelta(days=7)).isoformat(),
            "garage_id": "G-03",
            "description": "Reversed into a pole; rear bumper cracked.",
            "declarations": {
                "driver_had_valid_licence": True,
                "alcohol_involved": False,
                "commercial_use": False,
                "cause": "collision",
            },
            # The written estimate is deliberately absent; the intake choice
            # decides whether it is pending, total-only or uploaded.
            "documents_submitted": ["RC", "DRIVING_LICENCE", "PHOTOS"],
        }
        payload.update(overrides)
        return payload

    def file_claim(self, **overrides):
        response = self.customer.post("/api/customer/claims", json=self.base_payload(**overrides))
        body = response.get_json()
        self.assertEqual(response.status_code, 201, body)
        return body["claim"]

    def upload_estimate(self, claim_id):
        response = self.customer.post(
            f"/api/customer/claims/{claim_id}/estimate",
            data={"estimate": (io.BytesIO(pdf_bytes()), "garage-estimate.pdf")},
            content_type="multipart/form-data",
        )
        body = response.get_json()
        self.assertEqual(response.status_code, 201, body)
        return body

    def verify_estimate(self, claim_id, items, note="Estimate verified and itemised."):
        response = self.ops.post(
            f"/api/ops/claims/{claim_id}/estimate",
            json={"items": items, "note": note},
        )
        body = response.get_json()
        self.assertEqual(response.status_code, 200, body)
        return body

    def notification_templates(self, claim_id):
        conn = db.connect()
        try:
            rows = conn.execute(
                "SELECT template FROM notifications WHERE claim_id = ? ORDER BY id",
                (claim_id,),
            ).fetchall()
        finally:
            conn.close()
        return [row["template"] for row in rows]

    # ---- tests --------------------------------------------------------

    def test_no_estimate_keeps_claim_in_docs_pending_without_payout(self):
        claim = self.file_claim(estimate_mode="none")

        self.assertEqual(claim["status"], "DOCS_PENDING")
        self.assertEqual(claim["estimate_status"], "none")
        self.assertFalse(claim["estimate_usable"])
        self.assertIsNone(claim["estimated_payable_inr"])
        self.assertIn("REPAIR_ESTIMATE", claim["missing_documents"])
        self.assertIn("written repair estimate", claim["next_action"].lower())

        detail = self.customer.get(f"/api/customer/claims/{claim['claim_id']}").get_json()
        self.assertIsNone(detail["claim"]["estimated_payable_inr"])
        self.assertFalse(detail["claim"]["estimate_usable"])
        self.assertTrue(detail["claim"]["estimate_pending_reason"])
        self.assertTrue(detail["can_upload_estimate"])

    def test_total_only_cannot_be_split_so_it_needs_review(self):
        claim = self.file_claim(estimate_mode="total", estimate_total_inr=12000)

        # A single total cannot be split by part type, so no depreciation is
        # guessed and the payout stays pending.
        self.assertEqual(claim["status"], "MANUAL_REVIEW")
        self.assertEqual(claim["estimate_status"], "total_only")
        self.assertEqual(claim["estimate_total_inr"], 12000)
        self.assertFalse(claim["estimate_usable"])
        self.assertIsNone(claim["estimated_payable_inr"])
        # The total counts as the estimate being present; it is not "missing".
        self.assertNotIn("REPAIR_ESTIMATE", claim["missing_documents"])

        detail = self.customer.get(f"/api/customer/claims/{claim['claim_id']}").get_json()
        self.assertEqual(detail["estimate"], [])
        self.assertIn("itemised", detail["claim"]["estimate_pending_reason"].lower())

    def test_uploaded_estimate_waits_for_ops_then_reductions_apply(self):
        claim = self.file_claim(estimate_mode="upload")
        claim_id = claim["claim_id"]
        self.assertEqual(claim["status"], "DOCS_PENDING")
        self.assertIsNone(claim["estimated_payable_inr"])

        uploaded = self.upload_estimate(claim_id)
        self.assertEqual(uploaded["estimate_status"], "uploaded")
        self.assertTrue(uploaded["estimate_file"]["url"].endswith("/estimate/1"))

        detail = self.customer.get(f"/api/customer/claims/{claim_id}").get_json()
        self.assertEqual(detail["claim"]["status"], "DOCS_PENDING")
        self.assertEqual(detail["claim"]["estimate_status"], "uploaded")
        self.assertFalse(detail["claim"]["estimate_usable"])
        self.assertIsNone(detail["claim"]["estimated_payable_inr"])
        self.assertIn("verif", detail["claim"]["estimate_pending_reason"].lower())
        self.assertIsNotNone(detail["estimate_file"])

        verified = self.verify_estimate(claim_id, [
            {"item": "Rear bumper", "part_type": "metal", "amount_inr": 8000},
            {"item": "Labour", "part_type": "labour", "amount_inr": 2000},
        ])
        verified_claim = verified["claim"]
        self.assertTrue(verified["status_changed"])
        self.assertEqual(verified_claim["estimate_status"], "verified")
        self.assertEqual(verified_claim["status"], "FAST_TRACK_APPROVED")
        self.assertTrue(verified_claim["estimate_usable"])
        self.assertEqual(verified_claim["estimated_payable_inr"], 5800)
        self.assertLess(verified_claim["estimated_payable_inr"], 10000)
        self.assertFalse(verified_claim["payable_breakdown"]["zero_dep_applied"])

        metal = next(
            line for line in verified_claim["payable_breakdown"]["lines"]
            if line["part_type"] == "metal"
        )
        self.assertGreater(metal["depreciation_percent"], 0)
        self.assertLess(metal["after_depreciation_inr"], metal["amount_inr"])

        customer_view = self.customer.get(f"/api/customer/claims/{claim_id}").get_json()
        self.assertTrue(customer_view["claim"]["estimate_usable"])
        self.assertEqual(customer_view["claim"]["estimated_payable_inr"], 5800)
        self.assertEqual(customer_view["claim"]["status"], "FAST_TRACK_APPROVED")

        templates = self.notification_templates(claim_id)
        self.assertEqual(templates.count("ACK"), 1)
        self.assertEqual(templates.count("APPROVED"), 1)

        # Once verified, the customer cannot silently replace the itemised
        # lines with a new file.
        retry = self.customer.post(
            f"/api/customer/claims/{claim_id}/estimate",
            data={"estimate": (io.BytesIO(pdf_bytes()), "replacement.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(retry.status_code, 400, retry.get_json())

    def test_theft_is_idv_based_and_needs_no_repair_estimate(self):
        claim = self.file_claim(
            claim_type="theft",
            estimate_mode="none",
            documents_submitted=["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
            declarations={
                "driver_had_valid_licence": True,
                "alcohol_involved": False,
                "commercial_use": False,
                "cause": "collision",
            },
            description="The car was taken from the parking lot overnight.",
        )

        self.assertEqual(claim["status"], "SENIOR_REVIEW")
        self.assertEqual(claim["estimate_status"], "none")
        self.assertTrue(claim["estimate_usable"])
        self.assertEqual(claim["estimated_payable_inr"], 419000)  # IDV 420000 − 1000
        self.assertEqual(claim["missing_documents"], [])

        detail = self.customer.get(f"/api/customer/claims/{claim['claim_id']}").get_json()
        self.assertTrue(detail["claim"]["estimate_usable"])
        self.assertIsNone(detail["claim"]["estimate_pending_reason"])
        self.assertFalse(detail["can_upload_estimate"])

    def test_ops_verification_never_overwrites_an_adjuster_status(self):
        claim = self.file_claim(estimate_mode="total", estimate_total_inr=12000)
        claim_id = claim["claim_id"]
        self.assertEqual(claim["status"], "MANUAL_REVIEW")

        moved = self.ops.post(f"/api/ops/claims/{claim_id}/status", json={
            "status": "SENIOR_REVIEW",
            "note": "Escalated for a senior assessor to check the total.",
        })
        self.assertEqual(moved.status_code, 200, moved.get_json())
        self.assertEqual(moved.get_json()["claim"]["status"], "SENIOR_REVIEW")

        verified = self.verify_estimate(claim_id, [
            {"item": "Rear bumper", "part_type": "metal", "amount_inr": 8000},
            {"item": "Labour", "part_type": "labour", "amount_inr": 2000},
        ])
        self.assertFalse(verified["status_changed"])
        self.assertEqual(verified["claim"]["status"], "SENIOR_REVIEW")
        self.assertTrue(verified["claim"]["estimate_usable"])
        # The engine recommendation is refreshed separately from the status.
        self.assertEqual(verified["claim"]["engine_status"], verified["new_recommendation"])
        self.assertNotEqual(verified["claim"]["engine_status"], "SENIOR_REVIEW")

        conn = db.connect()
        try:
            last = conn.execute(
                "SELECT status, actor_name FROM claim_status_events "
                "WHERE claim_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
                (claim_id,),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(last["status"], "SENIOR_REVIEW")
        self.assertEqual(last["actor_name"], self.admin_name)


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
