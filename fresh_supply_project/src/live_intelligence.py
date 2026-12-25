from __future__ import annotations

import hashlib
import re
from typing import Any

import pandas as pd
import requests

OPEN_METEO_API = "https://api.open-meteo.com/v1/forecast"
WEATHER_TIMEOUT_SECONDS = 18

# Capital/major-city grid points are proxies, not exact supplier farm or route locations.
COUNTRY_WEATHER_POINTS: dict[str, tuple[float, float, str]] = {
    "Kenya": (-1.2864, 36.8172, "Nairobi representative point"),
    "South Africa": (-26.2041, 28.0473, "Johannesburg representative point"),
    "Morocco": (33.5731, -7.5898, "Casablanca representative point"),
    "Egypt": (30.0444, 31.2357, "Cairo representative point"),
    "Ghana": (5.6037, -0.1870, "Accra representative point"),
    "Brazil": (-15.7939, -47.8828, "Brasilia representative point"),
    "Chile": (-33.4489, -70.6693, "Santiago representative point"),
    "Peru": (-12.0464, -77.0428, "Lima representative point"),
    "Colombia": (4.7110, -74.0721, "Bogota representative point"),
    "Argentina": (-34.6037, -58.3816, "Buenos Aires representative point"),
    "Netherlands": (52.3676, 4.9041, "Amsterdam representative point"),
    "Spain": (40.4168, -3.7038, "Madrid representative point"),
    "Italy": (41.9028, 12.4964, "Rome representative point"),
    "Poland": (52.2297, 21.0122, "Warsaw representative point"),
    "Greece": (37.9838, 23.7275, "Athens representative point"),
    "United States": (38.9072, -77.0369, "Washington DC representative point"),
    "Mexico": (19.4326, -99.1332, "Mexico City representative point"),
    "Canada": (45.4215, -75.6972, "Ottawa representative point"),
    "Costa Rica": (9.9281, -84.0907, "San Jose representative point"),
    "India": (28.6139, 77.2090, "New Delhi representative point"),
    "Thailand": (13.7563, 100.5018, "Bangkok representative point"),
    "Vietnam": (21.0278, 105.8342, "Hanoi representative point"),
    "China": (39.9042, 116.4074, "Beijing representative point"),
    "Malaysia": (3.1390, 101.6869, "Kuala Lumpur representative point"),
    "Australia": (-35.2809, 149.1300, "Canberra representative point"),
    "New Zealand": (-41.2866, 174.7756, "Wellington representative point"),
    "Fiji": (-18.1248, 178.4501, "Suva representative point"),
}
COUNTRY_ALIASES = {
    "United States": ["United States", "United States of America", "USA"],
}
CATEGORY_TERMS = {
    "Fish": ("fish", "seafood", "salmon", "tuna", "prawn", "tilapia"),
    "Fruits": ("fruit", "mango", "banana", "apple", "grape", "citrus"),
    "Vegetables": ("vegetable", "tomato", "potato", "onion", "leafy green"),
    "Meat": ("meat", "beef", "pork", "chicken", "lamb", "livestock"),
    "Dairy": ("dairy", "milk", "cheese", "yogurt", "butter"),
    "Processed": ("processed food", "frozen food", "canned food", "juice", "food processing"),
}
WEATHER_COLUMNS = [
    "country", "representative_location", "forecast_date", "attention",
    "weather_code", "precipitation_mm", "precipitation_probability_pct",
    "wind_speed_max_kmh", "current_temperature_c", "supplier_count",
    "supplier_names", "source",
]


def _contains_phrase(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(phrase.lower())}(?!\w)", text.lower()))


def match_disruptions_to_suppliers(articles: pd.DataFrame, suppliers: pd.DataFrame) -> pd.DataFrame:
    """Match a headline only when its text names a supplier country or region.

    Publisher-country metadata is intentionally ignored. It identifies the
    publisher, not necessarily the location where an event happened.
    """
    if articles.empty:
        result = articles.copy()
        for column, dtype in [
            ("matched_countries", str), ("matched_regions", str),
            ("matched_categories", str), ("matched_supplier_count", int),
            ("matched_supplier_names", str), ("matched_supplier_ids", str), ("match_basis", str),
        ]:
            result[column] = pd.Series(dtype=dtype)
        return result

    rows: list[dict[str, Any]] = []
    countries = sorted(suppliers["country"].dropna().astype(str).unique(), key=len, reverse=True)
    regions = sorted(suppliers["region"].dropna().astype(str).unique(), key=len, reverse=True)

    for _, article in articles.iterrows():
        title = str(article.get("title", ""))
        text = title.lower()
        matched_countries = []
        for country in countries:
            aliases = COUNTRY_ALIASES.get(country, [country])
            if any(_contains_phrase(text, alias) for alias in aliases):
                matched_countries.append(country)
        matched_regions = [region for region in regions if _contains_phrase(text, region)]
        matched_categories = [
            category for category, terms in CATEGORY_TERMS.items()
            if any(_contains_phrase(text, term) for term in terms)
        ]

        candidates = suppliers.iloc[0:0].copy()
        basis: list[str] = []
        if matched_countries:
            candidates = suppliers[suppliers["country"].isin(matched_countries)].copy()
            basis.append("country explicitly named in headline")
        elif matched_regions:
            candidates = suppliers[suppliers["region"].isin(matched_regions)].copy()
            basis.append("region explicitly named in headline")
        if len(candidates) and matched_categories:
            candidates = candidates[candidates["category"].isin(matched_categories)]
            basis.append("product category inferred from headline")

        rows.append({
            **article.to_dict(),
            "matched_countries": "; ".join(matched_countries),
            "matched_regions": "; ".join(matched_regions),
            "matched_categories": "; ".join(matched_categories),
            "matched_supplier_count": int(len(candidates)),
            "matched_supplier_names": "; ".join(candidates["supplier_name"].astype(str).head(12)),
            "matched_supplier_ids": "; ".join(candidates["supplier_id"].astype(str)),
            "match_basis": "; ".join(basis) if basis else "No direct country or region mention; no supplier match",
        })
    return pd.DataFrame(rows)


def weather_attention(weather_code: int | None, precipitation_mm: float,
                      precipitation_probability_pct: float, wind_speed_max_kmh: float) -> str:
    severe_codes = {65, 67, 82, 95, 96, 99}
    watch_codes = {51, 53, 55, 61, 63, 71, 73, 75, 80, 81}
    if weather_code in severe_codes or precipitation_mm >= 50 or wind_speed_max_kmh >= 80:
        return "High attention"
    if (
        weather_code in watch_codes or precipitation_mm >= 25
        or precipitation_probability_pct >= 70 or wind_speed_max_kmh >= 50
    ):
        return "Watch"
    return "Monitor"


def fetch_weather_signals(countries: list[str]) -> pd.DataFrame:
    """Fetch a short-range forecast for selected country representative points."""
    selected = [country for country in dict.fromkeys(countries) if country in COUNTRY_WEATHER_POINTS]
    if not selected:
        return pd.DataFrame(columns=WEATHER_COLUMNS)
    points = [COUNTRY_WEATHER_POINTS[country] for country in selected]
    response = requests.get(
        OPEN_METEO_API,
        params={
            "latitude": ",".join(str(point[0]) for point in points),
            "longitude": ",".join(str(point[1]) for point in points),
            "current": "temperature_2m,precipitation,weather_code,wind_speed_10m,wind_gusts_10m",
            "daily": "weather_code,precipitation_sum,precipitation_probability_max,wind_speed_10m_max",
            "forecast_days": 3,
            "timezone": "auto",
        },
        headers={"User-Agent": "FreshSupplyAcademicPrototype/1.0"},
        timeout=WEATHER_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    locations = payload if isinstance(payload, list) else [payload]
    rows: list[dict[str, Any]] = []

    for index, country in enumerate(selected):
        if index >= len(locations):
            continue
        location = locations[index]
        daily = location.get("daily", {})
        current = location.get("current", {})
        precipitation = [float(value or 0) for value in daily.get("precipitation_sum", [])]
        probabilities = [float(value or 0) for value in daily.get("precipitation_probability_max", [])]
        winds = [float(value or 0) for value in daily.get("wind_speed_10m_max", [])]
        codes = [int(value) if value is not None else None for value in daily.get("weather_code", [])]
        max_index = int(max(range(len(precipitation)), key=lambda i: precipitation[i])) if precipitation else 0
        max_precip = max(precipitation, default=0.0)
        max_probability = max(probabilities, default=0.0)
        max_wind = max(winds, default=0.0)
        code = codes[max_index] if codes and max_index < len(codes) else (
            int(current["weather_code"]) if current.get("weather_code") is not None else None
        )
        rows.append({
            "country": country,
            "representative_location": COUNTRY_WEATHER_POINTS[country][2],
            "forecast_date": str(daily.get("time", [""])[max_index]) if daily.get("time") else "",
            "attention": weather_attention(code, max_precip, max_probability, max_wind),
            "weather_code": code,
            "precipitation_mm": round(max_precip, 1),
            "precipitation_probability_pct": round(max_probability, 1),
            "wind_speed_max_kmh": round(max_wind, 1),
            "current_temperature_c": round(float(current.get("temperature_2m", 0) or 0), 1),
            "supplier_count": 0,
            "supplier_names": "",
            "source": "Open-Meteo",
        })
    return pd.DataFrame(rows, columns=WEATHER_COLUMNS)


def enrich_weather_with_suppliers(weather: pd.DataFrame, suppliers: pd.DataFrame) -> pd.DataFrame:
    if weather.empty:
        return weather.copy()
    result = weather.copy()
    counts = suppliers.groupby("country")["supplier_id"].count().to_dict()
    names = suppliers.groupby("country")["supplier_name"].apply(
        lambda values: "; ".join(values.astype(str).head(12))
    ).to_dict()
    result["supplier_count"] = result["country"].map(counts).fillna(0).astype(int)
    result["supplier_names"] = result["country"].map(names).fillna("")
    return result


def build_alert_register(matched_articles: pd.DataFrame, weather: pd.DataFrame) -> pd.DataFrame:
    """Create deduplicated in-app alerts linked to potentially exposed suppliers."""
    rows: list[dict[str, Any]] = []
    if not matched_articles.empty:
        for _, item in matched_articles.iterrows():
            if int(item.get("matched_supplier_count", 0) or 0) <= 0:
                continue
            if str(item.get("attention", "Monitor")) == "Monitor":
                continue
            title = str(item.get("title", ""))
            country = str(item.get("matched_countries") or item.get("matched_regions") or "Unspecified")
            url = str(item.get("url", ""))
            alert_id = "NEWS-" + hashlib.sha1(f"{title}|{country}|{url}".encode()).hexdigest()[:10]
            rows.append({
                "alert_id": alert_id, "alert_type": "News signal",
                "attention": str(item.get("attention", "Monitor")), "signal": title,
                "country_or_region": country,
                "potential_supplier_count": int(item.get("matched_supplier_count", 0)),
                "potential_supplier_names": str(item.get("matched_supplier_names", "")),
                "evidence_basis": str(item.get("match_basis", "")),
                "observed_at": str(item.get("seendate", "")),
                "source": str(item.get("domain", "")), "url": url,
            })
    if not weather.empty:
        for _, item in weather.iterrows():
            if int(item.get("supplier_count", 0) or 0) <= 0:
                continue
            if str(item.get("attention", "Monitor")) == "Monitor":
                continue
            country = str(item["country"])
            signal = (
                f"3-day forecast: {item['precipitation_mm']:.1f} mm maximum daily precipitation, "
                f"{item['wind_speed_max_kmh']:.1f} km/h maximum wind"
            )
            alert_id = "WX-" + hashlib.sha1(
                f"{country}|{item['forecast_date']}|{signal}".encode()
            ).hexdigest()[:10]
            rows.append({
                "alert_id": alert_id, "alert_type": "Weather forecast",
                "attention": str(item["attention"]), "signal": signal,
                "country_or_region": country,
                "potential_supplier_count": int(item["supplier_count"]),
                "potential_supplier_names": str(item["supplier_names"]),
                "evidence_basis": str(item["representative_location"]) + "; country-level proxy only",
                "observed_at": str(item["forecast_date"]), "source": "Open-Meteo",
                "url": "https://open-meteo.com/",
            })

    columns = [
        "alert_id", "alert_type", "attention", "signal", "country_or_region",
        "potential_supplier_count", "potential_supplier_names", "evidence_basis",
        "observed_at", "source", "url",
    ]
    if not rows:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows, columns=columns).drop_duplicates(
        subset=["alert_id"]
    ).sort_values(["attention", "potential_supplier_count"], ascending=[True, False]).reset_index(drop=True)
