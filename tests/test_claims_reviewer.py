"""Tests for the Gemini-backed, read-only Claim Review Copilot."""
import json
import os
import sys
import types
import unittest
from unittest.mock import Mock, patch

import ops_server


class FakeAPITimeoutError(Exception):
    pass


class ClaimsReviewerTests(unittest.TestCase):
    def setUp(self):
        self.client = ops_server.app.test_client()
        ops_server.app.testing = True
        self.env = patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
        self.env.start()
        self.auth = patch.object(
            ops_server, "current_ops", return_value={"id": 1, "name": "Reviewer"}
        )
        self.auth.start()

    def tearDown(self):
        self.auth.stop()
        self.env.stop()

    def set_snapshot(self, status="MANUAL_REVIEW"):
        claim = {"claim_id": "CL-TEST", "status": status, "policy_no": "MP-TEST"}

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        self.db = patch.object(ops_server.backend, "db", return_value=Conn())
        self.db.start()
        self.addCleanup(self.db.stop)
        self.claim_row = patch.object(
            ops_server, "claim_row", return_value=claim
        )
        self.claim_row.start()
        self.addCleanup(self.claim_row.stop)
        self.detail = patch.object(
            ops_server,
            "detail_payload",
            return_value={
                "claim": {
                    "claim_id": "CL-TEST",
                    "policy_no": "MP-TEST",
                    "claim_type": "accident",
                    "incident_date": "2026-12-01",
                    "reported_at": "2026-12-02",
                    "status": status,
                    "description": "Rear bumper damaged; test@example.com; phone 9876543210",
                    "missing_documents": [],
                    "flags": ["DUPLICATE_SUSPECTED"],
                    "estimate_status": "verified",
                    "estimate_total_inr": 25000,
                    "estimated_payable_inr": 18000,
                    "triage_rule": "R5",
                    "triage_reason": "Duplicate suspected.",
                    "ncb_at_stake_inr": 1000,
                    "garage_network": True,
                },
                "policy": {
                    "policy_no": "MP-TEST",
                    "vehicle": "Test vehicle",
                    "reg_no": "PRIVATE-REGISTRATION",
                    "start_date": "2026-01-01",
                    "end_date": "2026-12-31",
                },
                "documents": [{"code": "RC", "required": True, "submitted": True}],
                "declarations": {"driver_had_valid_licence": True},
                "estimate": [{"part_type": "metal", "amount_inr": 25000}],
                "decision": {
                    "rule": "R5",
                    "reason": "Duplicate suspected.",
                    "flags": ["DUPLICATE_SUSPECTED"],
                    "estimated_payable_inr": 18000,
                    "ncb_at_stake_inr": 1000,
                    "missing_documents": [],
                    "recommended_status": "MANUAL_REVIEW",
                    "current_status": status,
                },
            },
        )
        self.detail.start()
        self.addCleanup(self.detail.stop)

    @staticmethod
    def result_message(recommendation="NO_RECOMMENDATION"):
        return {
            "claim_id": "CL-TEST",
            "eligibility": "ELIGIBLE",
            "assessment": "SUPPORTED",
            "recommendation": recommendation,
            "summary": "The human handler should compare the related claim dates.",
            "reasons": [{
                "statement": "The engine flagged possible duplicate activity.",
                "evidence_ids": ["engine.decision"],
                "clause_ids": [],
            }],
            "missing_information": [],
            "conflicts": [],
            "handler_next_steps": ["Compare incident dates."],
            "draft_customer_message": None,
        }

    def fake_openai(self, completions):
        fake_client = Mock()
        fake_client.chat.completions.create.side_effect = completions
        factory = Mock(return_value=fake_client)
        module = types.SimpleNamespace(
            OpenAI=factory,
            APITimeoutError=FakeAPITimeoutError,
        )
        return fake_client, factory, patch.dict(sys.modules, {"openai": module})

    def test_requires_api_key_and_eligible_status(self):
        self.set_snapshot()
        with patch.dict(os.environ, {}, clear=True):
            response = self.client.post("/api/ops/claims/CL-TEST/review")
        self.assertEqual(response.status_code, 503)

        self.set_snapshot(status="DOCS_PENDING")
        response = self.client.post("/api/ops/claims/CL-TEST/review")
        self.assertEqual(response.status_code, 409)

    def test_model_selects_read_only_tools_and_returns_grounded_advisory(self):
        self.set_snapshot()
        history_call = types.SimpleNamespace(
            id="history-1",
            function=types.SimpleNamespace(name="get_claim_history", arguments="{}"),
        )
        rules_call = types.SimpleNamespace(
            id="rules-2",
            function=types.SimpleNamespace(
                name="get_playbook_rules",
                arguments=json.dumps({"rule_ids": ["R5"]}),
            ),
        )
        assistant_history = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": history_call.id,
                    "type": "function",
                    "function": {"name": "get_claim_history", "arguments": "{}"},
                },
                {
                    "id": rules_call.id,
                    "type": "function",
                    "function": {
                        "name": "get_playbook_rules",
                        "arguments": json.dumps({"rule_ids": ["R5"]}),
                    },
                },
            ],
            "extra_content": {"google": {"thought_signature": "provider-signature"}},
        }
        tool_message = types.SimpleNamespace(
            content=None,
            tool_calls=[history_call, rules_call],
            model_dump=Mock(return_value=assistant_history),
        )
        tool_turn = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=tool_message)]
        )
        final_turn = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content=json.dumps(self.result_message()), tool_calls=None
            ))]
        )
        final_result = self.result_message()
        final_result["reasons"][0]["evidence_ids"] = ["engine.decision", "claim.history"]
        final_result["reasons"][0]["clause_ids"] = ["R5"]
        final_turn.choices[0].message.content = json.dumps(final_result)
        fake_client, openai_factory, openai_patch = self.fake_openai([tool_turn, final_turn])
        with openai_patch:
            with patch.object(
                ops_server, "_review_claim_history",
                return_value={"count": 1, "related_claims": [{"claim_id": "CL-OLD"}]},
            ) as history_tool:
                with patch.object(
                    ops_server,
                    "_review_execute_tool",
                    wraps=ops_server._review_execute_tool,
                ):
                    with patch.object(
                        ops_server.backend, "record_status_event"
                    ) as record_status:
                        response = self.client.post(
                            "/api/ops/claims/CL-TEST/review"
                        )

        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(fake_client.chat.completions.create.call_count, 2)
        self.assertEqual(
            fake_client.chat.completions.create.call_args_list[1].kwargs["tool_choice"],
            "none",
        )
        next_turn_messages = fake_client.chat.completions.create.call_args_list[1].kwargs["messages"]
        assistant_turn = next(
            message for message in next_turn_messages
            if message.get("role") == "assistant"
        )
        self.assertEqual(
            assistant_turn["extra_content"]["google"]["thought_signature"],
            "provider-signature",
        )
        history_tool.assert_called_once_with("CL-TEST", "MP-TEST")
        self.assertEqual(
            [item["tool"] for item in response.json["tool_activity"]],
            ["get_claim_snapshot", "get_claim_history", "get_playbook_rules"],
        )
        self.assertEqual(response.json["reasons"][0]["clause_ids"], ["R5"])
        provider_requests = str(fake_client.chat.completions.create.call_args_list)
        self.assertNotIn("test@example.com", provider_requests)
        self.assertNotIn("9876543210", provider_requests)
        self.assertNotIn("PRIVATE-REGISTRATION", provider_requests)
        self.assertNotIn("MP-TEST", provider_requests)
        self.assertIn("[redacted email]", provider_requests)
        self.assertIn("[redacted phone]", provider_requests)
        tool_names = {
            entry["function"]["name"] for entry in
            fake_client.chat.completions.create.call_args.kwargs["tools"]
        }
        self.assertEqual(tool_names, {"get_claim_history", "get_playbook_rules"})
        record_status.assert_not_called()
        self.assertEqual(
            openai_factory.call_args.kwargs["base_url"],
            "https://generativelanguage.googleapis.com/v1beta/openai/",
        )

    def test_rate_limit_is_reported_as_retryable_without_provider_details(self):
        self.set_snapshot()
        provider_error = RuntimeError("sensitive provider response")
        provider_error.status_code = 429
        fake_client, _, openai_patch = self.fake_openai([provider_error])
        with openai_patch:
            response = self.client.post("/api/ops/claims/CL-TEST/review")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["code"], "gemini_rate_limited")
        self.assertIn("Try again shortly", response.json["error"])
        self.assertNotIn("sensitive provider response", response.get_data(as_text=True))
        fake_client.chat.completions.create.assert_called_once()

    def test_timeout_is_reported_without_provider_details(self):
        self.set_snapshot()
        timeout_error = FakeAPITimeoutError("sensitive provider response")
        fake_client, _, openai_patch = self.fake_openai([timeout_error])
        with openai_patch:
            response = self.client.post("/api/ops/claims/CL-TEST/review")

        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json["code"], "gemini_timeout")
        self.assertIn("Try again shortly", response.json["error"])
        self.assertNotIn("sensitive provider response", response.get_data(as_text=True))
        fake_client.chat.completions.create.assert_called_once()

    def test_unretrieved_clause_and_unapproved_draft_are_not_accepted(self):
        self.set_snapshot()
        invalid = self.result_message("CONSIDER_APPROVAL")
        invalid["reasons"][0]["clause_ids"] = ["R5"]
        response_turn = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content=json.dumps(invalid), tool_calls=None
            ))]
        )
        fake_client, _, openai_patch = self.fake_openai([response_turn])
        with openai_patch:
            response = self.client.post("/api/ops/claims/CL-TEST/review")
        self.assertEqual(response.status_code, 502)
        self.assertIn("No claim data was changed", response.json["error"])
        fake_client.chat.completions.create.assert_called_once()

    def test_customer_draft_is_only_returned_for_information_request(self):
        self.set_snapshot()
        result = self.result_message("REQUEST_INFORMATION")
        result["draft_customer_message"] = "Please provide the itemized repair estimate."
        response_turn = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content=json.dumps(result), tool_calls=None
            ))]
        )
        _, _, openai_patch = self.fake_openai([response_turn])
        with openai_patch:
            response = self.client.post("/api/ops/claims/CL-TEST/review")
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(
            response.json["draft_customer_message"],
            "Please provide the itemized repair estimate.",
        )
        self.assertEqual(response.json["tool_activity"][0]["tool"], "get_claim_snapshot")


if __name__ == "__main__":
    unittest.main()
