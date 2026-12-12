"""Check your ClaimDesk API against the practice claims.

Uses only the Python standard library. Start your app, then run:
  python3 check_practice.py http://localhost:8000

For each practice claim it calls POST /api/admin/reset, then POST /api/claims,
and compares your response with data/practice_expected.json.
The judges run a script like this one on HIDDEN claims you haven't seen,
so passing here is necessary, but not sufficient. Don't hard-code answers.
"""
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
FIELDS = ['status', 'flags', 'estimated_payable_inr', 'missing_documents', 'notifications']
SORTED = {"flags", "missing_documents"}


def post(base, path, body=None):
    req = urllib.request.Request(base.rstrip("/") + path, method="POST",
                                 data=json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def same(field, got, want):
    if field == "estimated_payable_inr" or field == "customer_pays_inr":
        try:
            return abs(int(got) - int(want)) <= 1
        except (TypeError, ValueError):
            return False
    if field in SORTED:
        return sorted(got or []) == sorted(want or [])
    return got == want


def main(base):
    claims = {c["claim_id"]: c for c in json.load(open(HERE / "data" / "practice_claims.json"))["claims"]}
    expected = json.load(open(HERE / "data" / "practice_expected.json"))["expected"]
    passed = 0
    for exp in expected:
        cid = exp["claim_id"]
        try:
            post(base, "/api/admin/reset")
            got = post(base, "/api/claims", claims[cid])
        except Exception as e:  # noqa: BLE001
            print(f"{cid:<6} ERROR  {e}")
            continue
        diffs = [f"{f}: got {got.get(f)!r}, want {exp.get(f)!r}" for f in FIELDS if not same(f, got.get(f), exp.get(f))]
        if diffs:
            print(f"{cid:<6} FAIL   " + "; ".join(diffs))
        else:
            passed += 1
            print(f"{cid:<6} PASS")
    try:
        post(base, "/api/admin/reset")
        sla = post(base, "/api/admin/run-sla", {"now": "2026-12-12T18:00:00"})
        print(f"\nrun-sla answered with {len(sla.get('actions', []))} action(s). Check them against the SLA rules yourself.")
    except Exception as e:  # noqa: BLE001
        print(f"\nrun-sla ERROR  {e}")
    print(f"\nPRACTICE: {passed}/{len(expected)} claims match")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 check_practice.py http://localhost:8000")
    main(sys.argv[1])
