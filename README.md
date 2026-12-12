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

`--reset` clears **policies, garages, all claims, all status events and policy
links**, then reloads the sample data from the JSON files. **User accounts and
sessions are kept**, but claims filed through the customer app are cleared too —
reset is intended to return the demo to its shipped sample state. The demo staff
login is recreated only if it is missing.

## End-to-end demo

1. Open the customer app, sign up, and file a claim.
2. Sign in to the ops app with a staff account; the claim appears in the queue.
3. Open the claim and move it to a new status with a note.
4. Return to the customer's tracking view: the new status, note and timestamp are
   shown in the timeline. Each new staff event also records which adjuster made
   the change.
