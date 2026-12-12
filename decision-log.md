# Decision log

**Retrospective draft, recorded 12 Dec 2026 at 16:28 IST.** These entries are
reconstructed from the current code and buildathon brief. The original decision
times were not present in the supplied materials; `16:28` is the recording
time, not a claim about when each implementation decision was first made.
Review the wording as the product owner before submitting it as your own log.

- **16:28:** I kept separate customer and ops apps with one backend and SQLite
  database rather than a customer/ops toggle or separate databases, because the
  two roles need different workflows while acting on the same claim record.
- **16:28:** I used bcrypt password hashes and separate customer/staff sessions
  rather than storing credentials or sharing one role cookie, because customer
  and adjuster access have different scopes.
- **16:28:** I used a deterministic Python rules engine for R1–R8 rather than an
  LLM, because hidden claims need repeatable outcomes and an explainable rule.
- **16:28:** I kept `engine_status` separate from the operational claim status
  rather than letting a backfill overwrite an adjuster's action, because the
  recommendation must not silently become the human decision.
- **16:28:** I accept a written estimate, a total-only amount, or no estimate,
  but calculate repair payout only from verified itemised lines, because one
  total cannot support part-specific depreciation.
- **16:28:** I made queue priority visible and sortable, with a reason, rather
  than changing status or adding a hidden score, because priority should guide
  attention without changing claim decisions.
- **16:28:** I deferred Level 3 rather than adding an unapproved agent, because
  the brief requires a product-owner go-ahead after Levels 1 and 2 work.

## Owner confirmation before submission

- Replace the recording-time labels if the original decision timestamps are
  available; do not present these as contemporaneous entries.
- Confirm that these reconstructed choices match the decisions you personally
  made and can explain.
- Record any later answer to the product questions in
  [`product-note.md`](product-note.md) as a new, accurately timed decision.

The format follows the brief's 5–8-line requirement and the rationale-focused
approach described by [Architectural Decision Records](https://adr.github.io/).
