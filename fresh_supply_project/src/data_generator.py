from __future__ import annotations

import numpy as np
import pandas as pd

REGIONS = {
    "Africa": ["Kenya", "South Africa", "Morocco", "Egypt", "Ghana"],
    "South America": ["Brazil", "Chile", "Peru", "Colombia", "Argentina"],
    "Europe": ["Netherlands", "Spain", "Italy", "Poland", "Greece"],
    "North America": ["United States", "Mexico", "Canada", "Costa Rica"],
    "Asia": ["India", "Thailand", "Vietnam", "China", "Malaysia"],
    "Oceania": ["Australia", "New Zealand", "Fiji"],
}
CATEGORIES = ["Fish", "Fruits", "Vegetables", "Meat", "Dairy", "Processed"]
PRODUCTS = {
    "Fish": ["Salmon", "Tuna", "Prawns", "Tilapia"],
    "Fruits": ["Apples", "Mangoes", "Bananas", "Grapes"],
    "Vegetables": ["Tomatoes", "Potatoes", "Onions", "Leafy greens"],
    "Meat": ["Chicken", "Beef", "Lamb", "Pork"],
    "Dairy": ["Milk", "Cheese", "Yogurt", "Butter"],
    "Processed": ["Frozen vegetables", "Canned fruit", "Juice", "Dried foods"],
}
PREFIX = {
    "Africa": "AF", "South America": "SA", "Europe": "EU",
    "North America": "NA", "Asia": "AS", "Oceania": "OC",
}

# Illustrative product-level reference prices in USD/kg. These are not market quotes.
PRODUCT_PRICE_USD_KG = {
    "Salmon": 8.4, "Tuna": 5.6, "Prawns": 6.8, "Tilapia": 3.1,
    "Apples": 1.5, "Mangoes": 1.2, "Bananas": 0.9, "Grapes": 2.4,
    "Tomatoes": 0.85, "Potatoes": 0.6, "Onions": 0.55, "Leafy greens": 1.1,
    "Chicken": 3.2, "Beef": 7.5, "Lamb": 8.1, "Pork": 4.8,
    "Milk": 1.0, "Cheese": 5.2, "Yogurt": 2.4, "Butter": 6.2,
    "Frozen vegetables": 1.8, "Canned fruit": 2.1, "Juice": 1.3, "Dried foods": 3.5,
}

# Archetypes create realistic trade-offs instead of making every strong supplier good at everything.
SUPPLIER_PROFILES = {
    "Service leader": {"quality": 4, "delivery": 12, "financial": 4, "price": -5, "sustainability": 1, "certification": 4, "risk": -8, "capacity": 1.15, "lead": -2, "carbon": -4},
    "Cost-efficient": {"quality": -2, "delivery": -1, "financial": 1, "price": 13, "sustainability": -4, "certification": -2, "risk": 2, "capacity": 1.10, "lead": 0, "carbon": 2},
    "Quality specialist": {"quality": 12, "delivery": 1, "financial": 2, "price": -4, "sustainability": 2, "certification": 15, "risk": -3, "capacity": 0.88, "lead": 1, "carbon": 0},
    "Sustainable producer": {"quality": 1, "delivery": 1, "financial": -2, "price": -5, "sustainability": 16, "certification": 7, "risk": -4, "capacity": 0.92, "lead": 1, "carbon": -13},
    "Growing supplier": {"quality": -1, "delivery": -3, "financial": -12, "price": 8, "sustainability": 2, "certification": -12, "risk": 7, "capacity": 0.62, "lead": 4, "carbon": 4},
    "Higher exposure": {"quality": -6, "delivery": -9, "financial": -7, "price": 7, "sustainability": -8, "certification": -10, "risk": 18, "capacity": 0.72, "lead": 6, "carbon": 12},
}
REGION_LEAD_DAYS = {
    "Africa": 13, "South America": 17, "Europe": 6,
    "North America": 8, "Asia": 10, "Oceania": 18,
}


def generate_suppliers(n: int = 120, seed: int = 42) -> pd.DataFrame:
    """Generate reproducible, stratified fictional suppliers.

    For sample sizes divisible by six, region and category counts are balanced.
    At n=120 the design contains exactly 20 suppliers in each of six regions,
    20 in each of six categories, five in each of 24 products and 20 in each
    of six supplier profiles. Every region-category pair has at least three
    suppliers. All supplier attributes and commercial values are synthetic.
    """
    if n < 1:
        raise ValueError("n must be at least 1.")

    rng = np.random.default_rng(seed)
    rows = []
    regions = list(REGIONS)
    profile_names = list(SUPPLIER_PROFILES)
    certificate_names = ["GLOBALG.A.P.", "HACCP", "ISO 22000", "Organic", "Fairtrade"]

    # Build a balanced region-category grid. Repeated full rounds cover every
    # pair, while a cyclic remainder keeps regional and category totals equal.
    if n % 6 == 0:
        suppliers_per_region_and_category = n // 6
        full_rounds, remainder = divmod(suppliers_per_region_and_category, 6)
        region_category_pairs = []
        for _ in range(full_rounds):
            region_category_pairs.extend(
                (region, category)
                for region in regions
                for category in CATEGORIES
            )
        for offset in range(remainder):
            region_category_pairs.extend(
                (region, CATEGORIES[(region_index + offset) % len(CATEGORIES)])
                for region_index, region in enumerate(regions)
            )
        pair_order = rng.permutation(n)
        region_category_pairs = [region_category_pairs[int(index)] for index in pair_order]
        assigned_regions = [pair[0] for pair in region_category_pairs]
        assigned_categories = [pair[1] for pair in region_category_pairs]

        # Distribute each category's product range as evenly as possible.
        assigned_products: list[str | None] = [None] * n
        for category in CATEGORIES:
            positions = [i for i, value in enumerate(assigned_categories) if value == category]
            products = PRODUCTS[category]
            base_count, extra_count = divmod(len(positions), len(products))
            product_values = [
                product
                for product_index, product in enumerate(products)
                for _ in range(base_count + (1 if product_index < extra_count else 0))
            ]
            product_values = [product_values[int(index)] for index in rng.permutation(len(product_values))]
            for position, product in zip(positions, product_values):
                assigned_products[position] = product

        # Equal numbers of the six supplier archetypes, shuffled independently
        # so profile, region and product are not locked together by row number.
        profile_values = np.repeat(profile_names, n // len(profile_names))
        profile_values = rng.permutation(profile_values).tolist()
    else:
        # Retain flexible small-sample behaviour for targeted unit tests.
        assigned_regions = [regions[i % len(regions)] for i in range(n)]
        assigned_categories = [
            CATEGORIES[(i // len(regions)) % len(CATEGORIES)] for i in range(n)
        ]
        assigned_products = [
            str(rng.choice(PRODUCTS[category])) for category in assigned_categories
        ]
        profile_probabilities = [0.18, 0.18, 0.16, 0.16, 0.18, 0.14]
        profile_values = rng.choice(
            profile_names, size=n, p=profile_probabilities
        ).tolist()

    for i in range(n):
        region = assigned_regions[i]
        category = assigned_categories[i]
        product = str(assigned_products[i])
        profile_name = str(profile_values[i])
        country = str(rng.choice(REGIONS[region]))
        profile = SUPPLIER_PROFILES[profile_name]
        capability = rng.normal(0, 1.15)

        quality = np.clip(75 + capability * 7.5 + profile["quality"] + rng.normal(0, 8), 32, 99)
        delivery = np.clip(73 + capability * 6 + profile["delivery"] + rng.normal(0, 10), 28, 99)
        financial = np.clip(71 + capability * 5 + profile["financial"] + rng.normal(0, 12), 22, 99)
        sustainability = np.clip(66 + capability * 5 + profile["sustainability"] + rng.normal(0, 14), 18, 99)
        certification = np.clip(61 + capability * 4 + profile["certification"] + rng.normal(0, 16), 12, 100)

        # Lower price index means a lower illustrative price and a higher price score.
        price_index = np.clip(
            102 + rng.normal(0, 17) - capability * 1.5 - profile["price"], 55, 165
        )
        price_score = np.clip(100 - ((price_index - 55) / 110) * 100, 0, 100)

        on_time = np.clip(delivery + rng.normal(0, 6), 25, 100)
        rejection = np.clip((100 - quality) * 0.24 + rng.uniform(0, 4.5), 0.2, 24)
        delay_days = np.clip((100 - on_time) / 17 + rng.uniform(0, 1.8) + max(0, profile["lead"]) * 0.08, 0, 8)
        cold_chain = np.clip(67 + capability * 5 + (delivery - 73) * 0.28 + rng.normal(0, 13), 18, 100)
        traceability = np.clip(certification * 0.55 + rng.normal(25, 12), 10, 100)

        food_safety = int(rng.random() < np.clip(0.48 + certification / 210, 0.45, 0.94))
        ethical = int(rng.random() < np.clip(0.50 + sustainability / 240, 0.48, 0.94))
        cert_count = int(np.clip(round(certification / 22 + rng.normal(0, 1.0)), 0, 5))
        certs = "; ".join(rng.choice(certificate_names, size=cert_count, replace=False)) if cert_count else "None"

        profile_risk = profile["risk"]
        geopolitical = np.clip(rng.normal(34, 19) + (12 if region == "Africa" else 0) + profile_risk * 0.45, 3, 98)
        climate = np.clip(rng.normal(39, 22) + (13 if category in ["Fruits", "Vegetables"] else 0) + profile_risk * 0.35, 3, 98)
        currency = np.clip(rng.normal(36, 19) + (10 if region in ["Africa", "South America"] else 0) + profile_risk * 0.30, 3, 98)
        regulatory = np.clip(rng.normal(27, 17) + (12 if category in ["Meat", "Dairy", "Fish"] else 0) + profile_risk * 0.25, 3, 98)
        logistics = np.clip((100 - on_time) * 0.78 + rng.normal(13, 10) + profile_risk * 0.30, 3, 98)
        risk_score = np.clip(
            geopolitical * 0.22 + climate * 0.22 + currency * 0.16
            + regulatory * 0.18 + logistics * 0.22, 0, 100
        )
        risk_level = "High" if risk_score >= 65 else ("Medium" if risk_score >= 40 else "Low")

        indicative_price = max(
            0.05,
            PRODUCT_PRICE_USD_KG[product] * price_index / 100 * rng.normal(1.0, 0.055),
        )
        minimum_order = float(rng.choice([0.5, 1, 2, 3, 5, 10, 15, 20]))
        monthly_capacity = max(
            minimum_order,
            float(rng.lognormal(mean=4.35, sigma=0.72) * profile["capacity"]),
        )
        lead_time = int(np.clip(
            REGION_LEAD_DAYS[region] + rng.normal(0, 3.2) + profile["lead"], 1, 45
        ))
        payment_terms = int(rng.choice([15, 30, 45, 60], p=[0.18, 0.42, 0.28, 0.12]))
        contract_flexibility = np.clip(62 + (financial - 70) * 0.28 + rng.normal(0, 16), 12, 100)
        order_fill_rate = np.clip(0.72 * delivery + 0.28 * on_time + rng.normal(0, 4), 25, 100)
        carbon = np.clip(
            rng.normal(42, 17) + (13 if region in ["South America", "Oceania"] else 0) + profile["carbon"],
            5, 125,
        )

        rows.append({
            "supplier_id": f"SUP-{i + 1:04d}",
            "supplier_name": (
                f"{rng.choice(['Green', 'Fresh', 'Prime', 'Harvest', 'Golden', 'Nature', 'Valley', 'Global', 'Evergreen', 'Sunrise'])} "
                f"{rng.choice(['Fields', 'Foods', 'Growers', 'Produce', 'Farms', 'Cooperative', 'Trading', 'Harvesters'])} {i + 1:04d}"
            ),
            "supplier_profile": profile_name,
            "region": region,
            "country": country,
            "category": category,
            "product": product,
            "quality_score": round(float(quality), 1),
            "delivery_score": round(float(delivery), 1),
            "financial_stability": round(float(financial), 1),
            "price_competitiveness": round(float(price_score), 1),
            "sustainability_score": round(float(sustainability), 1),
            "certification_score": round(float(certification), 1),
            "price_index": round(float(price_index), 1),
            "estimated_unit_price_usd_per_kg": round(float(indicative_price), 2),
            "minimum_order_tonnes": round(minimum_order, 1),
            "monthly_capacity_tonnes": round(monthly_capacity, 1),
            "lead_time_days": lead_time,
            "on_time_delivery_pct": round(float(on_time), 1),
            "order_fill_rate_pct": round(float(order_fill_rate), 1),
            "rejection_rate_pct": round(float(rejection), 2),
            "avg_delay_days": round(float(delay_days), 2),
            "cold_chain_score": round(float(cold_chain), 1),
            "traceability_score": round(float(traceability), 1),
            "payment_terms_days": payment_terms,
            "contract_flexibility_score": round(float(contract_flexibility), 1),
            "carbon_kg_per_tonne": round(float(carbon), 1),
            "ethical_labour_verified": ethical,
            "food_safety_verified": food_safety,
            "certifications": certs,
            "geopolitical_risk": round(float(geopolitical), 1),
            "climate_risk": round(float(climate), 1),
            "currency_risk": round(float(currency), 1),
            "regulatory_risk": round(float(regulatory), 1),
            "logistics_risk": round(float(logistics), 1),
            "risk_score": round(float(risk_score), 1),
            "risk_level": risk_level,
            "data_type": "Synthetic",
        })

    return pd.DataFrame(rows)

if __name__ == "__main__":
    dataset = generate_suppliers()
    dataset.to_csv("data/suppliers.csv", index=False)
    print(f"Generated {len(dataset)} synthetic suppliers.")
