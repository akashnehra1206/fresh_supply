from __future__ import annotations
import numpy as np
import pandas as pd

REGIONS = {
    "Africa": ["Kenya", "South Africa", "Morocco", "Egypt", "Ghana"],
    "South America": ["Brazil", "Chile", "Peru", "Colombia", "Argentina"],
    "Europe": ["Netherlands", "Spain", "Italy", "Poland", "Greece"],
    "North America": ["United States", "Mexico", "Canada", "Costa Rica"],
    "Asia": ["India", "Thailand", "Vietnam", "China", "Malaysia"],
    "Oceania": ["Australia", "New Zealand", "Fiji"]
}
CATEGORIES = ["Fish", "Fruits", "Vegetables", "Meat", "Dairy", "Processed"]
PRODUCTS = {
    "Fish": ["Salmon", "Tuna", "Prawns", "Tilapia"],
    "Fruits": ["Apples", "Mangoes", "Bananas", "Grapes"],
    "Vegetables": ["Tomatoes", "Potatoes", "Onions", "Leafy greens"],
    "Meat": ["Chicken", "Beef", "Lamb", "Pork"],
    "Dairy": ["Milk", "Cheese", "Yogurt", "Butter"],
    "Processed": ["Frozen vegetables", "Canned fruit", "Juice", "Dried foods"]
}
PREFIX = {
    "Africa": "AF", "South America": "SA", "Europe": "EU",
    "North America": "NA", "Asia": "AS", "Oceania": "OC"
}

def generate_suppliers(n: int = 120, seed: int = 42) -> pd.DataFrame:
    """Generate reproducible fictional supplier records. All values are synthetic."""
    rng = np.random.default_rng(seed)
    rows = []
    regions = list(REGIONS)
    for i in range(n):
        region = regions[i % len(regions)]
        category = CATEGORIES[(i // len(regions)) % len(CATEGORIES)]
        country = rng.choice(REGIONS[region])
        product = rng.choice(PRODUCTS[category])

        # Latent supplier capability creates plausible correlations between measures.
        capability = rng.normal(0, 1)
        quality = np.clip(78 + capability * 8 + rng.normal(0, 7), 45, 99)
        delivery = np.clip(80 + capability * 6 + rng.normal(0, 9), 40, 99)
        financial = np.clip(75 + capability * 5 + rng.normal(0, 10), 35, 99)
        sustainability = np.clip(70 + capability * 6 + rng.normal(0, 12), 30, 99)
        certification = np.clip(68 + capability * 5 + rng.normal(0, 13), 20, 100)

        # A lower unit price index means cheaper sourcing; convert to a higher-is-better score.
        price_index = np.clip(100 + rng.normal(0, 13) - capability * 2, 65, 145)
        price_score = np.clip(100 - ((price_index - 65) / 80) * 100, 0, 100)

        on_time = np.clip(delivery + rng.normal(0, 4), 35, 100)
        rejection = np.clip((100 - quality) * 0.22 + rng.uniform(0, 4), 0.2, 18)
        delay_days = np.clip((100 - on_time) / 18 + rng.uniform(0, 1.2), 0, 5)
        carbon = np.clip(rng.normal(42, 15) + (12 if region in ["South America", "Oceania"] else 0), 8, 110)
        ethical = int(rng.random() < (0.72 + sustainability / 500))
        food_safety = int(rng.random() < (0.55 + certification / 250))
        cert_names = ["GLOBALG.A.P.", "HACCP", "ISO 22000", "Organic", "Fairtrade"]
        cert_count = int(np.clip(round(certification / 22 + rng.normal(0, 0.8)), 0, 5))
        certs = "; ".join(rng.choice(cert_names, size=cert_count, replace=False)) if cert_count else "None"

        # Separate risk factors: lower values mean lower exposure.
        geopolitical = np.clip(rng.normal(35, 18) + (12 if region == "Africa" else 0), 5, 95)
        climate = np.clip(rng.normal(42, 20) + (10 if category in ["Fruits", "Vegetables"] else 0), 5, 98)
        currency = np.clip(rng.normal(38, 17) + (8 if region in ["Africa", "South America"] else 0), 5, 95)
        regulatory = np.clip(rng.normal(28, 15) + (10 if category in ["Meat", "Dairy", "Fish"] else 0), 5, 90)
        logistics = np.clip((100 - on_time) * 0.75 + rng.normal(12, 8), 5, 95)
        risk_score = np.clip(
            geopolitical * .22 + climate * .22 + currency * .16 +
            regulatory * .18 + logistics * .22, 0, 100
        )
        risk_level = "High" if risk_score >= 65 else ("Medium" if risk_score >= 40 else "Low")

        rows.append({
            "supplier_id": f"SUP-{i+1:03d}",
            "supplier_name": f"{rng.choice(['Green', 'Fresh', 'Prime', 'Harvest', 'Golden', 'Nature', 'Valley', 'Global'])} "
                             f"{rng.choice(['Fields', 'Foods', 'Growers', 'Produce', 'Farms', 'Cooperative', 'Trading'])} {i+1:03d}",
            "region": region, "country": country, "category": category, "product": product,
            "quality_score": round(quality, 1), "delivery_score": round(delivery, 1),
            "financial_stability": round(financial, 1), "price_competitiveness": round(price_score, 1),
            "sustainability_score": round(sustainability, 1), "certification_score": round(certification, 1),
            "price_index": round(price_index, 1), "on_time_delivery_pct": round(on_time, 1),
            "rejection_rate_pct": round(rejection, 2), "avg_delay_days": round(delay_days, 2),
            "carbon_kg_per_tonne": round(carbon, 1), "ethical_labour_verified": ethical,
            "food_safety_verified": food_safety, "certifications": certs,
            "geopolitical_risk": round(geopolitical, 1), "climate_risk": round(climate, 1),
            "currency_risk": round(currency, 1), "regulatory_risk": round(regulatory, 1),
            "logistics_risk": round(logistics, 1), "risk_score": round(risk_score, 1),
            "risk_level": risk_level, "data_type": "Synthetic"
        })
    return pd.DataFrame(rows)

if __name__ == "__main__":
    df = generate_suppliers()
    df.to_csv("data/suppliers.csv", index=False)
    print(f"Generated {len(df)} synthetic suppliers.")
