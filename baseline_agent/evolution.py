"""Evolution machinery: gap measurement and bounded self-change.

The agent measures the gap between the goal's target state and its
measured state at the end of every run. The gap, not a clock, drives
behaviour:

- Source expansion and retirement. Sources have states (active,
  reserve, retired) in state.json. When the stored gap is large, the
  next run activates reserve sources from config/source_candidates.json
  in pool order, up to the configured maximum active count. A source
  that fails to fetch in 2 consecutive runs, or yields zero new dots
  in 3 consecutive runs, is retired. The agent never invents a source
  and never fetches a domain outside the allowlist and the pool.
- Rule promotion. When the share of items that matched no
  classification rule in a run exceeds the configured threshold, the
  agent mines the unclassified items for a frequent keyword and, only
  if the candidate would code at least the configured minimum number
  of them and does not collide with an existing category's keywords,
  promotes a new lowest-priority rule into config/rules.json, marked
  as agent-promoted and versioned. If no candidate qualifies, an open
  item is raised instead. This is the only way rules change at run
  time; the agent never edits its own code.
- Approach adaptation lives in the model step (see run.py): model
  generation thresholds move one step at a time between the floors and
  ceilings in config/evolution.json.

Every self-change is recorded in the Evolution Log with its reason.
"""

import re
from collections import Counter

TOKEN_RE = re.compile(r"[a-z][a-z0-9-]{3,}")


def log_entry(timestamp, kind, detail, reason, before="", after=""):
    return {"timestamp": timestamp, "kind": kind, "detail": detail, "reason": reason, "before": before, "after": after}


def compute_gap(state, target):
    """Compare the measured state with the goal's target state.
    Returns {conditions: {name: {target, current, met}}, unmet_count,
    unmet: [names]}."""
    metrics = state.get("metrics", {})
    category_counts = metrics.get("category_counts", {})
    conditions = {}

    def add(name, target_value, current, met):
        conditions[name] = {"target": target_value, "current": current, "met": bool(met)}

    if "min_dots" in target:
        current = metrics.get("total_dots", 0)
        add("min_dots", target["min_dots"], current, current >= target["min_dots"])
    if "min_dots_per_category" in target:
        current = min(category_counts.values()) if category_counts else 0
        add("min_dots_per_category", target["min_dots_per_category"], current,
            bool(category_counts) and current >= target["min_dots_per_category"])
    if "max_uncoded_share_percent" in target:
        current = metrics.get("uncoded_share", 0.0)
        add("max_uncoded_share_percent", target["max_uncoded_share_percent"], current,
            current <= target["max_uncoded_share_percent"])
    if "min_connections" in target:
        current = len(state.get("connections", []))
        add("min_connections", target["min_connections"], current, current >= target["min_connections"])
    if "min_models" in target:
        current = sum(1 for m in state.get("models", []) if m.get("status") == "active")
        add("min_models", target["min_models"], current, current >= target["min_models"])
    if "min_distinct_sources" in target:
        current = len(metrics.get("source_counts", {}))
        add("min_distinct_sources", target["min_distinct_sources"], current, current >= target["min_distinct_sources"])

    unmet = [name for name, cond in conditions.items() if not cond["met"]]
    return {"conditions": conditions, "unmet": unmet, "unmet_count": len(unmet)}


def gap_is_large(gap, evo_cfg):
    if not gap:
        return False
    threshold = evo_cfg["activation"]["gap_unmet_threshold"]
    if gap.get("unmet_count", 0) >= threshold:
        return True
    cond = gap.get("conditions", {}).get("max_uncoded_share_percent")
    return bool(cond and not cond["met"])


def init_source_states(state, goal, sources_cfg, candidates_cfg):
    """Ensure every known source has a state record. Goal sources start
    active; pool sources start as reserve. Existing records (including
    retired ones) are never reset."""
    states = state.setdefault("sources", {})
    for source in sources_cfg["sources"]:
        states.setdefault(source["id"], {"status": "reserve", "consecutive_failures": 0,
                                         "consecutive_zero_new": 0, "total_new": 0, "runs_collected": 0,
                                         "activated_date": "", "retired_reason": ""})
    for sid in goal["required_sources"] + goal.get("optional_sources", []):
        if states[sid]["status"] == "reserve" and not states[sid].get("activated_date"):
            states[sid]["status"] = "active"
    for source in candidates_cfg["sources"]:
        states.setdefault(source["id"], {"status": "reserve", "consecutive_failures": 0,
                                         "consecutive_zero_new": 0, "total_new": 0, "runs_collected": 0,
                                         "activated_date": "", "retired_reason": ""})
    return states


def decide_activation(state, gap, candidates_cfg, evo_cfg):
    """Return the reserve source ids to activate at the start of this
    run, in pool order, when the stored gap is large. Bounded by the
    configured maximum active-source count."""
    if not gap_is_large(gap, evo_cfg):
        return []
    max_active = evo_cfg["activation"]["max_active_sources"]
    states = state.get("sources", {})
    active_count = sum(1 for s in states.values() if s["status"] == "active")
    to_activate = []
    for source in candidates_cfg["sources"]:
        if active_count >= max_active:
            break
        record = states.get(source["id"], {})
        if record.get("status") == "reserve":
            to_activate.append(source["id"])
            active_count += 1
    return to_activate


def update_source_states(state, run_stats, evo_cfg, timestamp):
    """Update per-source streaks after a run that collected, and retire
    sources that crossed the configured thresholds. run_stats maps
    source id to {attempted: bool, failed: bool, new_dots: int} for the
    sources collected this run. Returns Evolution Log entries."""
    entries = []
    limits = evo_cfg["retirement"]
    states = state.get("sources", {})
    for sid, record in sorted(states.items()):
        if record["status"] != "active":
            continue
        stats = run_stats.get(sid)
        if not stats or not stats["attempted"]:
            continue
        record["runs_collected"] += 1
        if stats["failed"]:
            record["consecutive_failures"] += 1
        else:
            record["consecutive_failures"] = 0
        if stats["new_dots"] > 0:
            record["consecutive_zero_new"] = 0
            record["total_new"] += stats["new_dots"]
        else:
            record["consecutive_zero_new"] += 1
        reason = ""
        if record["consecutive_failures"] >= limits["consecutive_fetch_failures"]:
            reason = f"Fetch failed in {record['consecutive_failures']} consecutive runs (limit {limits['consecutive_fetch_failures']})"
        elif record["consecutive_zero_new"] >= limits["consecutive_zero_new_runs"]:
            reason = f"Yielded zero new dots in {record['consecutive_zero_new']} consecutive runs (limit {limits['consecutive_zero_new_runs']})"
        if reason:
            record["status"] = "retired"
            record["retired_reason"] = reason
            entries.append(log_entry(timestamp, "source retired", f"Source {sid} retired", reason, "active", "retired"))
    return entries


def mine_promotion(unclassified, rules, evo_cfg, run_date):
    """Mine unclassified items (title and summary) for a promotable
    classification rule. Returns (rule, info) or (None, info). A
    candidate keyword must appear in at least the configured minimum
    number of unclassified items and must not collide with an existing
    category's keywords, neither as an exact keyword nor as a token
    inside one."""
    cfg = evo_cfg["promotion"]
    existing_keywords = set()
    existing_tokens = set()
    for category in rules["categories"]:
        for kw in category["keywords"]:
            existing_keywords.add(kw.lower())
            existing_tokens.update(TOKEN_RE.findall(kw.lower()))
    stopwords = set(cfg.get("stopwords", []))
    doc_counts = Counter()
    for item in unclassified:
        text = (item.get("title", "") + " " + item.get("summary", "")).lower()
        for token in set(TOKEN_RE.findall(text)):
            if token in stopwords or token in existing_keywords or token in existing_tokens:
                continue
            doc_counts[token] += 1
    needed = max(cfg["min_keyword_frequency"], cfg["min_unclassified_coded"])
    candidates = [(tok, n) for tok, n in doc_counts.items() if n >= needed]
    if not candidates:
        return None, {"reason": f"No keyword appeared in at least {needed} unclassified items without colliding with an existing category keyword",
                      "unclassified_count": len(unclassified)}
    candidates.sort(key=lambda kv: (-kv[1], kv[0]))
    token, count = candidates[0]
    rule = {
        "definition": f"Agent-promoted rule ({run_date}): items mentioning '{token}' that no earlier rule classified. Promoted because {count} unclassified items mentioned it.",
        "keywords": [token],
        "name": f"Promoted: {token}",
        "priority": max(c["priority"] for c in rules["categories"]) + 1,
        "promoted_by": "agent",
        "promoted_date": run_date,
        "sources": [],
    }
    return rule, {"keyword": token, "would_code": count, "unclassified_count": len(unclassified)}


def next_run_plan_text(gap, evo_cfg, base_max_items):
    """Describe, from the gap, how the next run's form will differ."""
    if not gap:
        return "No gap has been measured yet; the next run uses the standard collection form."
    if gap.get("unmet_count", 0) == 0:
        return ("The gap is closed. The next run contracts: goal-required sources only, "
                f"max_items back to the goal's {base_max_items}, optional enrichment expected to drop under deadline pressure.")
    if gap_is_large(gap, evo_cfg):
        return ("The gap is large. The next run expands: reserve sources are activated in pool order "
                f"(up to {evo_cfg['activation']['max_active_sources']} active sources) and max_items rises "
                f"toward the ceiling of {evo_cfg['gap']['max_items_ceiling']}.")
    return ("The gap is partly closed. The next run holds the standard form: goal sources, "
            f"max_items {base_max_items}, no activation.")
