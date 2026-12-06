"""Rule-based classification and extractive summaries.

Classification is deliberately simple and auditable: rules from
config/rules.json are evaluated in ascending priority order and the
first match wins. A rule matches on any single keyword, on a keyword
group (every keyword in the group must appear, which is how generic
announcement verbs such as "introducing" are kept from classifying an
item on their own), or on the item's source. An item that matches no
rule returns None and is recorded as an open item by the caller. The
classifier never guesses.
"""

import re


def _matches(keyword, haystack):
    return re.search(r"\b" + re.escape(keyword.lower()) + r"\b", haystack) is not None


def classify(item, rules):
    """Return the category name for an item, or None if no rule matches."""
    haystack = (item.get("title", "") + " " + item.get("text", "")).lower()
    for rule in sorted(rules["categories"], key=lambda c: c["priority"]):
        if item.get("source") in rule.get("sources", []):
            return rule["name"]
        for keyword in rule["keywords"]:
            if _matches(keyword, haystack):
                return rule["name"]
        for group in rule.get("keyword_groups", []):
            if all(_matches(keyword, haystack) for keyword in group):
                return rule["name"]
    return None


def summarize(item, max_chars=240):
    """Extractive one-line summary: the first sentence(s) of the item's
    own text, or its title when the source provides no text."""
    text = re.sub(r"\s+", " ", item.get("text", "")).strip()
    if not text:
        return item.get("title", "")
    sentences = re.split(r"(?<=[.!?])\s+", text)
    summary = sentences[0]
    idx = 1
    while len(summary) < 60 and idx < len(sentences):
        summary = summary + " " + sentences[idx]
        idx += 1
    if len(summary) > max_chars:
        summary = summary[:max_chars].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return summary
