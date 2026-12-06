"""Quantitative metrics and qualitative coding over the accumulated dots.

Two deterministic layers, both computed from the baseline entries in
state (the dots), looking backwards across everything collected so far:

- Qualitative coding (config/qualitative.json): each dot is coded with a
  claim type, a direction where a rule supports one, the configured
  entities it mentions, and the analysis keywords it contains. Coding is
  rule-based. A dot that no claim-type rule covers is coded "uncoded"
  and counted; it is never force-coded.

- Quantitative metrics: per-category counts and shares, counts by
  source, publication velocity (dots per ISO week, from the dots'
  dates), keyword frequency across the corpus, coding coverage, and
  deltas against the previous run's metrics (category share movement in
  percentage points, dot count change).

No model of any kind is involved; every number here is a count.
"""

import re
from collections import Counter
from datetime import date

UNCODED = "uncoded"


def _matches(keyword, haystack):
    return re.search(r"\b" + re.escape(keyword.lower()) + r"\b", haystack) is not None


def _haystack(entry, extra_text=""):
    return (entry.get("title", "") + " " + entry.get("summary", "") + " " + extra_text).lower()


def extract_entities(entry, qual_cfg, extra_text=""):
    haystack = _haystack(entry, extra_text)
    return [name for name in qual_cfg.get("entities", []) if _matches(name, haystack)]


def extract_keywords(entry, qual_cfg, extra_text=""):
    haystack = _haystack(entry, extra_text)
    return [kw for kw in qual_cfg.get("keywords", []) if _matches(kw, haystack)]


def code_entry(entry, qual_cfg, extra_text=""):
    """Return the qualitative codes for one dot. Deterministic: claim
    types are evaluated in ascending priority order, first match wins;
    direction rules are evaluated in config order, first match wins."""
    haystack = _haystack(entry, extra_text)
    claim_type = UNCODED
    for rule in sorted(qual_cfg.get("claim_types", []), key=lambda r: r["priority"]):
        if any(_matches(kw, haystack) for kw in rule["keywords"]):
            claim_type = rule["name"]
            break
    direction = UNCODED
    for rule in qual_cfg.get("directions", []):
        if any(_matches(kw, haystack) for kw in rule["keywords"]):
            direction = rule["name"]
            break
    return {
        "claim_type": claim_type,
        "direction": direction,
        "entities": extract_entities(entry, qual_cfg, extra_text),
        "keywords": extract_keywords(entry, qual_cfg, extra_text),
        "coded": claim_type != UNCODED,
    }


def ensure_codes(entries, qual_cfg):
    """Persist codes onto entries that do not carry them yet (dots from
    earlier runs). Codes are computed from title and summary, which every
    stored dot has, so the result is the same in every run."""
    for entry in entries:
        if "claim_type" not in entry:
            codes = code_entry(entry, qual_cfg)
            entry["claim_type"] = codes["claim_type"]
            entry["direction"] = codes["direction"]
            entry["entities"] = codes["entities"]
            entry["keywords"] = codes["keywords"]


def _iso_week(date_str):
    try:
        d = date.fromisoformat(date_str)
    except (TypeError, ValueError):
        return None
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def compute_metrics(entries, qual_cfg, previous=None):
    """Compute the quantitative metrics block over all dots. `previous`
    is the metrics block stored by the previous run (or None); deltas
    are computed against it."""
    total = len(entries)
    category_counts = Counter(e["category"] for e in entries)
    source_counts = Counter(e["source"] for e in entries)
    category_shares = {
        name: (round(100.0 * count / total, 1) if total else 0.0)
        for name, count in sorted(category_counts.items())
    }
    weeks = Counter()
    for e in entries:
        week = _iso_week(e.get("date", ""))
        if week:
            weeks[week] += 1
    keyword_freq = Counter()
    claim_counts = Counter()
    direction_counts = Counter()
    uncoded = 0
    for e in entries:
        codes = code_entry(e, qual_cfg)
        keyword_freq.update(codes["keywords"])
        claim_counts[codes["claim_type"]] += 1
        direction_counts[codes["direction"]] += 1
        if not codes["coded"]:
            uncoded += 1
    dates = sorted(e["date"] for e in entries if e.get("date"))
    metrics = {
        "total_dots": total,
        "date_from": dates[0] if dates else "",
        "date_to": dates[-1] if dates else "",
        "category_counts": dict(sorted(category_counts.items())),
        "category_shares": category_shares,
        "source_counts": dict(sorted(source_counts.items())),
        "velocity_per_week": dict(sorted(weeks.items())),
        "keyword_frequency": dict(keyword_freq.most_common(15)),
        "claim_type_counts": dict(sorted(claim_counts.items())),
        "direction_counts": dict(sorted(direction_counts.items())),
        "uncoded_count": uncoded,
        "uncoded_share": round(100.0 * uncoded / total, 1) if total else 0.0,
        "deltas": {},
    }
    if previous:
        share_deltas = {}
        for name in sorted(set(category_shares) | set(previous.get("category_shares", {}))):
            share_deltas[name] = round(category_shares.get(name, 0.0) - previous.get("category_shares", {}).get(name, 0.0), 1)
        metrics["deltas"] = {
            "total_dots_change": total - previous.get("total_dots", 0),
            "category_share_points": share_deltas,
            "previous_category_shares": previous.get("category_shares", {}),
        }
    return metrics


def metrics_summary_text(metrics):
    if not metrics or not metrics.get("total_dots"):
        return "No dots in the baseline yet."
    top = max(metrics["category_shares"].items(), key=lambda kv: kv[1])
    return (
        f"Dots {metrics['total_dots']}; window {metrics['date_from']} to {metrics['date_to']}; "
        f"top category {top[0]} {top[1]}%; uncoded {metrics['uncoded_count']} ({metrics['uncoded_share']}%)"
    )
