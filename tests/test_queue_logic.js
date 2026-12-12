const assert = require("node:assert/strict");
const test = require("node:test");
const { filterAndSortClaims } = require("../ops/queue_logic.js");

const claims = [
  {
    claim_id: "CL-3",
    group: "needs_action",
    priority: "urgent",
    holder_name: "Mira Shah",
    status_updated_at: "2026-12-10T09:00:00",
    reported_at: "2026-12-10T09:00:00",
  },
  {
    claim_id: "CL-2",
    group: "needs_action",
    priority: "high",
    holder_name: "Mira Shah",
    status_updated_at: "2026-12-09T09:00:00",
    reported_at: "2026-12-09T09:00:00",
  },
  {
    claim_id: "CL-1",
    group: "approved",
    priority: "high",
    holder_name: "Mira Shah",
    closed: true,
    status_updated_at: "2026-12-08T09:00:00",
    reported_at: "2026-12-08T09:00:00",
  },
  {
    claim_id: "CL-4",
    group: "needs_action",
    priority: "high",
    holder_name: "Asha Rao",
  },
];

test("combines status, priority, and search filters", () => {
  const result = filterAndSortClaims(claims, {
    group: "needs_action",
    priority: "high",
    search: "mira",
  });

  assert.deepEqual(result.map((claim) => claim.claim_id), ["CL-2"]);
});

test("default sort prioritizes urgency, then longest waiting", () => {
  const result = filterAndSortClaims(claims, { group: "all" });

  assert.deepEqual(result.map((claim) => claim.claim_id), [
    "CL-3", "CL-2", "CL-4", "CL-1",
  ]);
});

test("missing waiting timestamps sort after known timestamps", () => {
  const result = filterAndSortClaims(claims, {
    group: "needs_action",
    priority: "high",
    sort: "priority",
  });

  assert.deepEqual(result.map((claim) => claim.claim_id), ["CL-2", "CL-4"]);
});

test("equal priority and waiting time use claim ID as a stable tie-break", () => {
  const tied = [
    { claim_id: "CL-Z", priority: "high", reported_at: "2026-12-01T09:00:00" },
    { claim_id: "CL-A", priority: "high", reported_at: "2026-12-01T09:00:00" },
  ];

  const result = filterAndSortClaims(tied, { group: "all" });

  assert.deepEqual(result.map((claim) => claim.claim_id), ["CL-A", "CL-Z"]);
});
