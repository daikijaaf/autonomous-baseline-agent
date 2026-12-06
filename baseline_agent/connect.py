"""The connection layer: looking backwards across the accumulated dots.

Connections are computed deterministically from the codes and keywords
that the qualitative layer put on each dot. Three kinds:

- shared_entity: one configured entity appears in two or more dots.
  The connection records the entity and all of its dots; strength is
  the number of dots sharing the entity.
- shared_keywords_cross_category: two dots in different categories
  share two or more analysis keywords. The connection records the two
  dots and the shared keywords; strength is the number of shared
  keywords. Pairs are sorted by strength and capped so the sheet stays
  readable.
- thread: one configured entity appears in two or more dots at
  different times. The connection records the entity, its dots, the
  first and last dates, and the span in days; strength is the number
  of dots in the thread.

Connections are recomputed from the full baseline on every run, so the
sheet always reflects all dots collected so far.
"""

from collections import defaultdict
from datetime import date

MAX_PAIR_CONNECTIONS = 100
MIN_SHARED_KEYWORDS = 2


def _span_days(dots):
    dates = sorted(d for d in (e.get("date") for e in dots) if d)
    if len(dates) < 2:
        return 0, "", ""
    first = date.fromisoformat(dates[0])
    last = date.fromisoformat(dates[-1])
    return (last - first).days, dates[0], dates[-1]


def compute_connections(entries):
    connections = []

    by_entity = defaultdict(list)
    for entry in entries:
        for entity in entry.get("entities", []):
            by_entity[entity].append(entry)

    for entity in sorted(by_entity):
        dots = sorted(by_entity[entity], key=lambda e: (e["date"], e["title"]))
        if len(dots) < 2:
            continue
        urls = [e["url"] for e in dots]
        connections.append(
            {
                "connection_id": f"CE-{len(connections) + 1:03d}",
                "type": "shared_entity",
                "basis": f"Shared entity: {entity}",
                "dot_a": urls[0],
                "dot_b": urls[1],
                "dots": "; ".join(urls),
                "strength": len(dots),
                "detail": f"{len(dots)} dots mention {entity}, across categories: "
                + ", ".join(sorted({e['category'] for e in dots})),
            }
        )
        span, first, last = _span_days(dots)
        if span >= 1:
            connections.append(
                {
                    "connection_id": f"CT-{len(connections) + 1:03d}",
                    "type": "thread",
                    "basis": f"Entity over time: {entity}",
                    "dot_a": urls[0],
                    "dot_b": urls[-1],
                    "dots": "; ".join(urls),
                    "strength": len(dots),
                    "detail": f"{entity} appears in {len(dots)} dots from {first} to {last}, a span of {span} days",
                }
            )

    pairs = []
    ordered = sorted(entries, key=lambda e: (e["date"], e["title"]))
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            a, b = ordered[i], ordered[j]
            if a["category"] == b["category"]:
                continue
            shared = sorted(set(a.get("keywords", [])) & set(b.get("keywords", [])))
            if len(shared) >= MIN_SHARED_KEYWORDS:
                pairs.append((len(shared), a, b, shared))
    pairs.sort(key=lambda p: (-p[0], p[1]["title"], p[2]["title"]))
    for strength, a, b, shared in pairs[:MAX_PAIR_CONNECTIONS]:
        connections.append(
            {
                "connection_id": f"CK-{len(connections) + 1:03d}",
                "type": "shared_keywords_cross_category",
                "basis": "Shared keywords across categories: " + ", ".join(shared),
                "dot_a": a["url"],
                "dot_b": b["url"],
                "dots": a["url"] + "; " + b["url"],
                "strength": strength,
                "detail": f"{a['category']} dot '{a['title'][:60]}' and {b['category']} dot '{b['title'][:60]}' share {strength} keywords",
            }
        )

    return connections


def threads_by_entity(connections):
    """Entity threads (type 'thread') keyed by entity name, for the
    modeling layer."""
    threads = {}
    for conn in connections:
        if conn["type"] == "thread":
            entity = conn["basis"].replace("Entity over time: ", "")
            threads[entity] = conn
    return threads
