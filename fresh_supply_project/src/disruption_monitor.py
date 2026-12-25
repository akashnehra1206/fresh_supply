from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

import pandas as pd
import requests

GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"
REQUEST_TIMEOUT_SECONDS = 15
MAX_ARTICLES = 50

TOPIC_QUERIES = {
    "All signals": '("port closure" OR "shipping disruption" OR "shipping delay" OR "trade restriction" OR "export ban" OR "border closure" OR hurricane OR cyclone OR flood OR drought OR "crop failure" OR "food shortage")',
    "Logistics": '("port closure" OR "shipping disruption" OR "shipping delay" OR "freight disruption" OR "shipping route")',
    "Trade & geopolitical": '(sanctions OR "trade restriction" OR "export ban" OR "border closure" OR blockade)',
    "Weather & climate": '(hurricane OR cyclone OR flood OR drought OR wildfire OR "extreme heat" OR storm)',
    "Agriculture & food": '("crop failure" OR "crop disease" OR "harvest loss" OR "food shortage" OR "fertilizer shortage")',
}

ARTICLE_COLUMNS = [
    "attention", "topic", "title", "domain", "seendate",
    "sourcecountry", "url",
]


def classify_attention(title: str) -> str:
    """Provide a transparent headline-keyword triage label, not event verification."""
    headline = str(title or "").lower()
    high_attention = (
        "closure", "closed", "shutdown", "suspend", "blocked", "blockade",
        "sanction", "strike", "attack", "war", "disruption", "export ban",
        "crop failure", "outbreak", "halt",
    )
    watch = (
        "delay", "warning", "storm", "flood", "drought", "heat",
        "shortage", "restriction", "protest", "congestion", "cyclone",
        "hurricane", "wildfire",
    )
    def contains_term(terms: tuple[str, ...]) -> bool:
        return any(re.search(rf"\b{re.escape(term)}\b", headline) for term in terms)

    if contains_term(high_attention):
        return "High attention"
    if contains_term(watch):
        return "Watch"
    return "Monitor"


def infer_topic(title: str, selected_topic: str) -> str:
    if selected_topic != "All signals":
        return selected_topic
    headline = str(title or "").lower()
    if any(term in headline for term in ("port", "shipping", "freight", "vessel", "route")):
        return "Logistics"
    if any(term in headline for term in ("sanction", "trade restriction", "export ban", "border", "blockade")):
        return "Trade & geopolitical"
    if any(term in headline for term in ("hurricane", "cyclone", "flood", "drought", "wildfire", "storm", "heat")):
        return "Weather & climate"
    if any(term in headline for term in ("crop", "harvest", "food shortage", "fertilizer")):
        return "Agriculture & food"
    return "Other"


def parse_seen_date(value: Any) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.strptime(str(value), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return parsed.strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return str(value)


def fetch_disruption_articles(topic: str = "All signals", timespan: str = "7d") -> pd.DataFrame:
    """Fetch recent supply-chain news headlines from the GDELT DOC API.

    GDELT records news coverage, not confirmed operational events. Results are
    cached by Streamlit in the UI layer to avoid frequent external requests.
    """
    if topic not in TOPIC_QUERIES:
        raise ValueError(f"Unsupported disruption topic: {topic}")
    if timespan not in {"24h", "3d", "7d", "14d"}:
        raise ValueError("Timespan must be one of 24h, 3d, 7d or 14d.")

    response = requests.get(
        GDELT_DOC_API,
        params={
            "query": TOPIC_QUERIES[topic],
            "mode": "ArtList",
            "format": "json",
            "timespan": timespan,
            "maxrecords": MAX_ARTICLES,
            "sort": "DateDesc",
        },
        headers={"User-Agent": "FreshSupplyAcademicPrototype/1.0"},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    content_type = response.headers.get("content-type", "").lower()
    if "json" not in content_type:
        raise RuntimeError(f"News service returned an unexpected response: {response.text[:180]}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("News service returned invalid JSON.") from exc

    articles = payload.get("articles") or []
    rows = []
    seen_urls: set[str] = set()
    for article in articles:
        title = str(article.get("title") or "").strip()
        url = str(article.get("url") or "").strip()
        if not title or not url or url in seen_urls:
            continue
        seen_urls.add(url)
        rows.append({
            "attention": classify_attention(title),
            "topic": infer_topic(title, topic),
            "title": title,
            "domain": str(article.get("domain") or ""),
            "seendate": parse_seen_date(article.get("seendate")),
            "sourcecountry": str(article.get("sourcecountry") or ""),
            "url": url,
        })
    return pd.DataFrame(rows, columns=ARTICLE_COLUMNS)
