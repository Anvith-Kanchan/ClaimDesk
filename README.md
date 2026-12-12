# ClaimDesk

ClaimDesk is a small motor-insurance claims app with three services that share one
SQLite database:

| Service | Command | URL |
|---|---|---|
| Customer UI | `python customer_server.py` | http://127.0.0.1:3000 |
| Backend API | `python run.py` | http://127.0.0.1:8000 |
| Ops / claims-staff UI | `python ops_server.py` | http://127.0.0.1:3001 |

The customer UI is a static app served on `:3000`; it calls the API on `:8000`
with credentialed requests. The ops app is a separate Flask app on `:3001`.
Both write to the same database at `data/claimdesk.db`.

## Runs on a laptop

No build step, no external services. A laptop with Python 3.9+ and a current
Chrome, Edge or Firefox is enough; the same three commands work on Windows,
macOS and Linux. The layout adapts from a 1366×768 laptop screen down to a
phone: the ops queue and claim detail become one column below 900 px, and the
customer wizard/tracking pages collapse their two-column sections. Uploaded
photos are stored on disk under `data/uploads/`, so they survive restarts too.

## Quick start

Install dependencies once:

```bash
pip install -r requirements.txt
```

First-time setup (creates the SQLite database, sample claims and a demo staff
login). The first seeding process prints a strong, randomly generated password
once; save it before closing that terminal:

```bash
python seed.py
```

Run each command in its own terminal, from the project root:

```bash
python run.py             # backend API on http://127.0.0.1:8000
python customer_server.py # customer UI on http://127.0.0.1:3000
python ops_server.py      # ops UI on http://127.0.0.1:3001
```

Then open:

- Customer app: http://127.0.0.1:3000
- Ops app: http://127.0.0.1:3001
- Backend health: http://127.0.0.1:8000/api/health

## Claims-staff account

Seeding creates one demo staff login so the ops app can be opened immediately:

| Email | Password |
|---|---|
| `admin@gmail.com` | Generated once during first-time setup |

The password is generated locally and shown only when the account is first
created. It is not stored in the repository or displayed again by seeding.
To set a new password for this account, run:

```bash
python ops_admin.py create --email admin@gmail.com --name "Admin"
```

Enter a strong password when prompted. Customer sign-up never creates an ops
account. Create additional staff accounts:

```bash
python ops_admin.py create --email you@example.com --name "Your Name"
```

To list existing staff accounts:

```bash
python ops_admin.py list
```

Sign in to the ops app at http://127.0.0.1:3001/login.

## Seed data and reset

The seeder loads policies, garages, a set of sample claims, and their status
events from `policies.json`, `garages.json` and `seed_claims.json`. It also
creates the demo staff login if it is missing. Existing accounts and passwords
are never overwritten by seeding.

Upsert the sample data without deleting anything:

```bash
python seed.py
```

Reset the seeded tables and reload them:

```bash
python seed.py --reset
```

`--reset` clears **policies, garages, all claims, all status events, the
notification outbox and policy links**, then reloads the sample data from the
JSON files. **User accounts and sessions are kept**, but claims filed through the
customer app are cleared too — reset is intended to return the demo to its
shipped sample state. Uploaded damage photos (`data/uploads/`) are deleted with
the claims. The demo staff login is recreated only if it is missing.

Stop the three services before running `--reset` so no request is mid-write.

## Level 2 automation

Every new claim is triaged the moment it is filed, using the playbook in the
buildathon brief. The engine is plain Python (`engine.py`) and never calls an
LLM.

- **Document check** lists exactly which documents the claim type still needs.
- **Payout** applies M-4 depreciation by part type and completed car age, the
  zero-dep add-on (first two approved claims in the policy year), the ₹1,000
  deductible, the IDV cap, and the theft rule (`IDV − ₹1,000`).
- **Flags** cover early claim, late intimation, duplicate suspicion, total-loss
  candidate, high value, zero-dep exhausted and the NCB advisory.
- **Triage** runs R1–R8 in order and stops at the first match:
  inactive policy, exclusion, missing documents, senior review (theft / total
  loss / high value), manual review (early, late, duplicate), NCB customer
  confirmation, network fast-track at ₹25,000 or less, then manual review.
- **Outbox** stores the ACK, DOCS_MISSING, APPROVED, NCB_ADVISORY, REMINDER,
  AUTO_CLOSED and SLA_BREACH messages. Rejections are never sent automatically;
  a human must confirm a rejection first.
- **SLA job** runs every five minutes in the backend and can be run on demand
  with an explicit IST `now`. It sends up to three 72-hour document reminders,
  auto-closes a DOCS_PENDING claim after 15 days and alerts the ops lead when a
  manual or senior review has waited more than 48 hours.

Ops see the winning rule, a plain reason, the flags, the payout breakdown and
the outbox on the claim detail. Customers see an understandable payout estimate,
the depreciation/deductible breakdown and, for an NCB advisory, the bonus at
stake before they decide.

### API contract

All timestamps are IST with no timezone suffix. The backend is
`http://127.0.0.1:8000`.

| Method | Path | Request | Response |
|---|---|---|---|
| `POST` | `/api/admin/reset` | `{}` | Resets claims, events, outbox and reference data to `seed_claims.json` (users/sessions kept). |
| `POST` | `/api/claims` | One claim object in the shape of `data/practice_claims.json` | `{"claim_id", "status", "flags", "estimated_payable_inr", "missing_documents", "notifications"}` plus the rule and reason. |
| `POST` | `/api/admin/run-sla` | `{"now": "2026-12-12T18:00:00"}` | `{"actions": [{"claim_id", "action": "REMINDER_SENT" \| "AUTO_CLOSED" \| "SLA_BREACH"}]}` |

Example:

```bash
curl -s -X POST http://127.0.0.1:8000/api/claims \
  -H "Content-Type: application/json" \
  -d '{"claim_id":"PC-1","policy_no":"MP-1006","claim_type":"accident","incident_date":"2026-12-01","reported_at":"2026-12-01T20:00:00","garage_id":"G-01","declarations":{"driver_had_valid_licence":true,"alcohol_involved":false,"commercial_use":false,"cause":"collision"},"documents_submitted":["RC","DRIVING_LICENCE","REPAIR_ESTIMATE","PHOTOS"],"estimate":[{"item":"Rear bumper","part_type":"plastic","amount_inr":7000},{"item":"Paint","part_type":"paint","amount_inr":3000},{"item":"Labour","part_type":"labour","amount_inr":2000}]}'
```

Run the practice checker against the backend (it resets before each claim and
prints one line per practice claim):

```bash
python check_practice.py http://127.0.0.1:8000
```

The expected result is **7/7**. The checker ends with a reset and a run of the
SLA job at `2026-12-12T18:00:00`; check those actions against the SLA rules.

To change the scheduled SLA interval, set `SLA_INTERVAL_SECONDS` (default
`300`) before starting the backend.

## End-to-end demo

1. Open the customer app, sign up, and file a claim. In step 3 you can attach up
   to six JPG/PNG/WebP damage photos (5 MB each); they upload with the claim.
   Ready-made dummy documents (RC, driving licence, repair estimate and two
   damage photos) are in [`sample_docs/`](sample_docs/README.md). On submit, the
   engine documents, prices and triages the claim immediately; the success screen
   shows the status and estimated payout.
2. Sign in to the ops app with a staff account; the claim appears in the queue
   with its rule chip, status and photo count.
3. Open the claim. The **Automated triage** panel shows the winning rule (for
   example `R7: payout ₹6,750 ≤ ₹25,000 and the garage is in the network`), the
   flags, the payout breakdown and the outbox. The **Damage photos** panel shows
   the uploaded images; the documents list marks Photos as received.
4. Move the claim to a new status with a note. To approve, pick **Approve claim**,
   confirm the approved payout amount (prefilled from the engine's payout) and
   send; the customer sees the approval and the amount immediately.
5. Return to the customer's tracking view: the new status, note and timestamp
   are shown in the timeline, along with the estimated payout breakdown and any
   NCB advisory. The photos are still there, and customers can add more.
6. Each new staff event also records which adjuster made the change.

## Level 1 manual checklist

Use sample policy `MP-1001` / registration `KA-01-AB-1234` when filing, or any
other policy shown on the customer dashboard.

- [ ] **Both apps and the backend run on their own ports.** Start the three
      commands above and open `:3000`, `:3001` and `:8000/api/health`. All three
      respond.
- [ ] **A customer files a claim and it appears in the ops queue.** Sign up at
      `:3000`, file a claim, then refresh the ops queue at `:3001`. The new
      `CL-xxxx` claim is listed.
- [ ] **A customer uploads damage photos and ops sees them.** Add photos in
      wizard step 3 (or later from the tracking page). Open the claim in ops and
      check the **Damage photos** panel thumbnails and the queue photo count.
- [ ] **Ops acts on a claim and the customer sees the update.** In ops, choose a
      new status, add a note and send — or pick **Approve claim** and confirm the
      payout amount. Reopen the claim in the customer app; the status, note and
      (after approval) the approved amount are shown.
- [ ] **Data survives a restart.** Stop all three services, start them again, and
      sign back in. Claims, status changes and photos are still present.
- [ ] **A reset restores the seed data.** Stop the services, run
      `python seed.py --reset`, then start them again. The 13 sample claims and
      their seeded status events are back, with no uploaded photos. (The
      scheduled SLA job may then act on the older document-pending claims; that
      is expected.)
- [ ] **The README runs it in three commands or fewer.** The three service
      commands above are the only commands needed after `pip install` and the
      one-time `python seed.py`.

## Level 2 manual checklist

- [ ] **The practice claims match.** Run
      `python check_practice.py http://127.0.0.1:8000`; it prints `PRACTICE: 7/7`
      and then one or more SLA actions.
- [ ] **Documents are checked by claim type.** File an accident claim without a
      repair estimate. Ops shows **Documents needed**, and the customer's
      documents list names the repair estimate as still needed.
- [ ] **The payout is explainable.** Open a new claim in ops. The **Automated
      triage** panel shows the rule, reason, flags, per-line depreciation, the
      ₹1,000 deductible and the estimated payout. The customer tracking page
      shows the same estimate in plain language.
- [ ] **A small network claim fast-tracks.** File a small accident claim at a
      garage marked `(network)`; the status is **Approved** with rule `R7`.
- [ ] **An exclusion only recommends rejection.** File a claim whose cause is
      mechanical breakdown. Ops sees **Decision pending** with rule `R2` and flag
      `EXCLUSION`; no rejection message is in the outbox.
- [ ] **The SLA job works on demand.** After a reset, run
      `curl -s -X POST http://127.0.0.1:8000/api/admin/run-sla -H "Content-Type: application/json" -d '{"now":"2026-12-12T18:00:00"}'`.
      It returns actions for the seeded DOCS_PENDING and review claims; running
      it again at the same `now` does not repeat the reminder or breach.
