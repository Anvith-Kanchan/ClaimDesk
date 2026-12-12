(function (root, factory) {
  const logic = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = logic;
  } else {
    root.ClaimQueueLogic = logic;
  }
}(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const PRIORITY_RANK = { urgent: 0, high: 1, normal: 2, low: 3 };

  function timestamp(value) {
    if (!value) return null;
    const parsed = Date.parse(value);
    return Number.isNaN(parsed) ? null : parsed;
  }

  function compareOldestValue(a, b) {
    if (a === null && b !== null) return 1;
    if (b === null && a !== null) return -1;
    if (a !== null && b !== null && a !== b) return a - b;
    return 0;
  }

  function compareId(a, b) {
    return String(a.claim_id || "").localeCompare(String(b.claim_id || ""));
  }

  function compareOldest(a, b) {
    return compareOldestValue(timestamp(a.reported_at), timestamp(b.reported_at))
      || compareId(a, b);
  }

  function compareWaiting(a, b) {
    const closedOrder = Number(Boolean(a.closed)) - Number(Boolean(b.closed));
    if (closedOrder) return closedOrder;
    const aUpdated = timestamp(a.status_updated_at || a.reported_at);
    const bUpdated = timestamp(b.status_updated_at || b.reported_at);
    return compareOldestValue(aUpdated, bUpdated)
      || compareOldest(a, b);
  }

  function comparePriority(a, b) {
    const aRank = PRIORITY_RANK[a.priority] ?? PRIORITY_RANK.normal;
    const bRank = PRIORITY_RANK[b.priority] ?? PRIORITY_RANK.normal;
    return aRank - bRank || compareWaiting(a, b);
  }

  function compareNewest(a, b) {
    const aReported = timestamp(a.reported_at);
    const bReported = timestamp(b.reported_at);
    if (aReported === null && bReported !== null) return 1;
    if (bReported === null && aReported !== null) return -1;
    return (aReported === null ? 0 : bReported - aReported) || compareId(a, b);
  }

  function compareAmount(a, b) {
    return (Number(b.estimate_total_inr) || 0) - (Number(a.estimate_total_inr) || 0)
      || compareId(a, b);
  }

  function filterAndSortClaims(claims, options) {
    const config = options || {};
    const group = config.group || "needs_action";
    const priority = config.priority || "all";
    const query = String(config.search || "").trim().toLowerCase();
    const filtered = claims.filter((claim) => {
      if (group !== "all" && claim.group !== group) return false;
      if (priority !== "all" && claim.priority !== priority) return false;
      if (!query) return true;
      return [
        claim.claim_id,
        claim.policy_no,
        claim.vehicle,
        claim.reg_no,
        claim.holder_name,
        claim.description,
        claim.claim_type_label,
      ].some((value) => String(value || "").toLowerCase().includes(query));
    });

    switch (config.sort || "priority") {
      case "waiting":
        filtered.sort(compareWaiting);
        break;
      case "oldest":
        filtered.sort(compareOldest);
        break;
      case "newest":
        filtered.sort(compareNewest);
        break;
      case "amount":
        filtered.sort(compareAmount);
        break;
      default:
        filtered.sort(comparePriority);
    }
    return filtered;
  }

  return { filterAndSortClaims };
}));
