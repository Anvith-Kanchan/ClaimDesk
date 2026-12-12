# Product note: ClaimDesk

**Name:** Anvith Kanchan  
**Status:** Retrospective working draft, written 12 Dec 2026 after the brief's
11:30 product-note cutoff. It is not evidence of an on-time submission.

## 1. Who I'm building for

**Customer:** A policyholder who has just had a collision and is worried about
what to do, what evidence is needed, and whether the repair will be covered.
They need the next safe, manageable step—not an insurance vocabulary test.

**Ops person:** An adjuster on a busy queue who needs to spot claims needing
attention, understand the reason quickly, and make the human decision without
reconstructing the claim from scattered notes.

## 2. My bet

ClaimDesk makes the next step and the reason for it visible. The customer can
file in stages, upload a garage's written estimate instead of guessing part
prices, see missing documents and follow status history. The adjuster sees the
engine rule, payout breakdown and a priority reason on the claim. Priority
orders work; it does not approve or reject a claim.

## 3. My two screens

```text
CUSTOMER                         OPS
Vehicle + policy                 Queue: Needs action | Approved | Closed
File claim: Incident > Evidence  Search | Priority: all | Sort: priority first
Estimate: upload / total / later URGENT  Review >48h — why: SLA breached
Status: Documents needed         HIGH     Possible total loss — R4
Next: upload garage estimate     Claim detail: evidence | rule | payout | history
Timeline: filed > docs needed    Human action: status + note
```

The customer's most important element is a plain next action beside the current
status. The adjuster's is a reasoned priority plus the evidence and rule behind
the recommendation.

## 4. Assumptions and questions for the product owner

1. **Immediate safety is outside the claims workflow for now.** The app does not
   dispatch help or provide emergency response. Should the filing flow first
   direct a customer to local emergency services when someone may be injured or
   in danger, and who will approve the exact wording and local contact details?
2. **NCB advisory is informational, not an automatic decision.** The UI compares
   estimated payout with NCB at stake, but does not give the customer a
   yes/no/withdraw action. What customer choices and resulting claim statuses
   should R6 support?
3. **A total-only repair amount is not enough to calculate payout.** The current
   flow sends it to manual review without guessing depreciation. Should the
   customer instead be asked to upload an itemised garage estimate before the
   claim can move forward?

## Plan and cuts

Keep Level 1 and the deterministic Level 2 engine reliable and explainable.
Keep the ops priority purely informational. Defer an AI agent, real outbound
notifications, emergency dispatch and production multi-customer isolation;
Level 3 also requires the brief's explicit go-ahead.

## Research notes

The buildathon's rules remain the authority for claim decisions
([rules and API contract](data/2-Rules-and-API-Contract.txt)). External research
informed documentation and safety framing, not policy logic:

- The [NAIC auto-claim guide](https://content.naic.org/article/what-you-should-know-about-filing-auto-claim)
  puts safety first after a collision, then describes collecting incident
  details, filing, adjuster review and asking for written explanations. This
  supports keeping emergency response distinct from claim intake and making
  ClaimDesk's reasons visible.
- [GitHub's repository guidance](https://docs.github.com/en/repositories/creating-and-managing-repositories/best-practices-for-repositories)
  recommends a README that helps people understand and navigate a project;
  that is why the README leads with setup, architecture and usage.
- [Mermaid flowchart syntax](https://mermaid.js.org/syntax/flowchart.html)
  documents a compact text-based way to show nodes and connections; used for
  the README architecture diagram.
- [Architectural Decision Records](https://adr.github.io/) describes capturing
  a choice with its rationale and maintaining the records as a decision log;
  the log below makes the trade-offs explicit.
