"""Fetching and parsing for the allowlisted public sources.

Two modes are supported:
- live: fetch over HTTP with urllib.
- snapshot: read the saved response for the source from the fixtures
  directory, so the pipeline runs with no network at all.

Every fetcher returns a list of item dicts with the keys:
date (YYYY-MM-DD), title, source, url, text.
A source that fails raises SourceError; the caller isolates the
failure so one dead feed does not kill the run.
"""

import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape

USER_AGENT = "baseline-agent/0.1 (public feed reader)"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
DC_NS = {"dc": "http://purl.org/dc/elements/1.1/"}
CONTENT_NS = {"content": "http://purl.org/rss/1.0/modules/content/"}


class SourceError(Exception):
    """Raised when a single source cannot be fetched or parsed."""


def strip_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def _parse_date(value):
    if not value:
        return None
    value = value.strip()
    try:
        dt = parsedate_to_datetime(value)
        if dt is not None:
            return dt.date().isoformat()
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.date().isoformat()
    except ValueError:
        return None


def _fetch_bytes(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _load_raw(source, mode, fixtures_dir, timeout):
    """Return the raw response bytes for an RSS or Atom source."""
    if mode == "snapshot":
        path = fixtures_dir / source["fixture"]
        if not path.exists():
            raise SourceError(f"no fixture file for source {source['id']}")
        return path.read_bytes()
    try:
        return _fetch_bytes(source["url"], timeout)
    except Exception as exc:
        raise SourceError(f"fetch failed: {exc}") from exc


def parse_feed(xml_bytes, source_name):
    """Parse RSS 2.0, RSS 1.0 (RDF), or Atom into item dicts."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise SourceError(f"XML parse failed: {exc}") from exc

    items = []
    if root.tag.endswith("feed"):  # Atom
        for entry in root.findall("atom:entry", ATOM_NS):
            title = (entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip()
            url = ""
            for link in entry.findall("atom:link", ATOM_NS):
                if link.get("rel") in (None, "alternate"):
                    url = link.get("href", "")
                    break
            date = _parse_date(
                entry.findtext("atom:published", default="", namespaces=ATOM_NS)
                or entry.findtext("atom:updated", default="", namespaces=ATOM_NS)
            )
            text = entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or entry.findtext(
                "atom:content", default="", namespaces=ATOM_NS
            )
            if title and url:
                items.append(
                    {"date": date, "title": title, "source": source_name, "url": url, "text": strip_html(text)}
                )
        return items

    # RSS 2.0 uses channel/item; RSS 1.0 (RDF) uses top-level item.
    nodes = root.findall(".//item")
    for node in nodes:
        title = (node.findtext("title") or "").strip()
        url = (node.findtext("link") or "").strip()
        date = _parse_date(node.findtext("pubDate") or node.findtext("dc:date", namespaces=DC_NS))
        text = node.findtext("description") or node.findtext("content:encoded", namespaces=CONTENT_NS) or ""
        if title and url:
            items.append(
                {"date": date, "title": title, "source": source_name, "url": url, "text": strip_html(text)}
            )
    return items


def _hn_keyword_match(title, keywords):
    lowered = title.lower()
    for kw in keywords:
        if re.search(r"\b" + re.escape(kw.lower()) + r"\b", lowered):
            return True
    return False


def _hn_item_to_record(raw, source_name):
    if not raw or raw.get("deleted") or raw.get("dead"):
        return None
    if raw.get("type") not in (None, "story"):
        return None
    title = (raw.get("title") or "").strip()
    if not title:
        return None
    url = raw.get("url") or f"https://news.ycombinator.com/item?id={raw.get('id')}"
    date = None
    if raw.get("time"):
        date = datetime.fromtimestamp(raw["time"], tz=timezone.utc).date().isoformat()
    return {"date": date, "title": title, "source": source_name, "url": url, "text": strip_html(raw.get("text") or "")}


def fetch_hackernews(source, mode, fixtures_dir, timeout, keywords, scan_limit):
    """Return (items, item_level_failures)."""
    if mode == "snapshot":
        path = fixtures_dir / source["fixture"]
        if not path.exists():
            raise SourceError(f"no fixture file for source {source['id']}")
        raw_items = json.loads(path.read_text(encoding="utf-8"))
        items = []
        for raw in raw_items:
            rec = _hn_item_to_record(raw, source["name"])
            if rec and _hn_keyword_match(rec["title"], keywords):
                items.append(rec)
        return items, 0

    try:
        top = json.loads(_fetch_bytes(source["url"], timeout))
    except Exception as exc:
        raise SourceError(f"fetch failed: {exc}") from exc
    items = []
    failures = 0
    for story_id in top[:scan_limit]:
        try:
            raw = json.loads(_fetch_bytes(source["item_url_template"].format(id=story_id), timeout))
        except Exception:
            failures += 1
            continue
        rec = _hn_item_to_record(raw, source["name"])
        if rec and _hn_keyword_match(rec["title"], keywords):
            items.append(rec)
    return items, failures


def fetch_source(source, mode, fixtures_dir, limits, hn_keywords):
    """Fetch one source. Returns (items, extra_failures)."""
    timeout = limits["request_timeout_seconds"]
    if source["type"] == "json_api":
        return fetch_hackernews(source, mode, fixtures_dir, timeout, hn_keywords, limits["hn_story_scan"])
    raw = _load_raw(source, mode, fixtures_dir, timeout)
    return parse_feed(raw, source["name"]), 0
