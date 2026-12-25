from pathlib import Path
import sys
import io
import pandas as pd
import numpy as np
import streamlit as st
import plotly.express as px
import plotly.graph_objects as go

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from src.data_generator import generate_suppliers, CATEGORIES, REGIONS
from src.scoring import DEFAULT_WEIGHTS, DIMENSION_LABELS, calculate_scores

st.set_page_config(page_title="Fresh Supply | Procurement Intelligence", page_icon="🌱",
                   layout="wide", initial_sidebar_state="expanded")

# Clean enterprise styling
st.markdown("""
<style>
.block-container {padding-top: 1.25rem; padding-bottom: 2rem; max-width: 1500px;}
[data-testid="stSidebar"] {background: #102b25;}
[data-testid="stSidebar"] * {color: #f3f7f4 !important;}
.metric-card {background: #f4f8f5; border: 1px solid #e0ebe3; padding: 16px; border-radius: 12px;}
.small-muted {color: #64746a; font-size: 0.85rem;}
h1,h2,h3 {letter-spacing: -0.02em;}
.stTabs [data-baseweb="tab-list"] {gap: 10px;}
div[data-testid="stMetric"] {background:#f4f8f5;padding:12px;border-radius:10px;border:1px solid #e0ebe3;}
</style>
""", unsafe_allow_html=True)

@st.cache_data
def load_data():
    path = ROOT / "data" / "suppliers.csv"
    if path.exists():
        return pd.read_csv(path)
    df = generate_suppliers(120, 42)
    path.parent.mkdir(exist_ok=True)
    df.to_csv(path, index=False)
    return df

if "weights" not in st.session_state:
    st.session_state.weights = DEFAULT_WEIGHTS.copy()
if "scenario" not in st.session_state:
    st.session_state.scenario = "Balanced"

raw = load_data()

# Sidebar navigation and filters
st.sidebar.markdown("## 🌱 FRESH SUPPLY")
st.sidebar.caption("PROCUREMENT INTELLIGENCE CENTRE")
page = st.sidebar.radio("WORKSPACE", [
    "Executive dashboard", "Supplier directory", "Dynamic scorecard",
    "Supplier comparison", "Sustainable sourcing", "Risk intelligence"
])
st.sidebar.divider()
st.sidebar.caption("DEMO DATA")
st.sidebar.info("120 fictional suppliers · 6 regions · 6 categories")
st.sidebar.caption("All supplier records and disruption scenarios are synthetic.")

weights = st.session_state.weights
scored_all = calculate_scores(raw, weights)

def fmt_num(x):
    return f"{x:,.1f}"

def filtered_data(data):
    c1, c2 = st.columns(2)
    categories = c1.multiselect("Product category", CATEGORIES, default=CATEGORIES, key=f"{page}_cat")
    regions = c2.multiselect("Sourcing region", list(REGIONS), default=list(REGIONS), key=f"{page}_reg")
    return data[data["category"].isin(categories) & data["region"].isin(regions)].copy()

def score_table(data, columns=None):
    cols = columns or ["rank", "supplier_name", "country", "region", "category",
                       "composite_score", "quality_score", "delivery_score", "risk_level"]
    view = data[cols].copy()
    rename = {"rank":"Rank","supplier_name":"Supplier","country":"Country","region":"Region",
              "category":"Category","composite_score":"Overall score","quality_score":"Quality",
              "delivery_score":"Delivery","risk_level":"Risk"}
    return view.rename(columns=rename)

def export_button(data, filename="fresh_supply_supplier_ranking.xlsx"):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        data.to_excel(writer, index=False, sheet_name="Supplier data")
    st.download_button("⬇ Download Excel", buffer.getvalue(), filename,
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

st.sidebar.divider()
st.sidebar.markdown("**Fresh Supply**")
st.sidebar.caption("Academic prototype · Synthetic data · v1.0")

if page == "Executive dashboard":
    st.title("Procurement intelligence overview")
    st.caption("A decision-support view of supplier performance, sourcing exposure and procurement priorities.")
    data = filtered_data(scored_all)
    m1,m2,m3,m4 = st.columns(4)
    m1.metric("Suppliers in view", f"{len(data)}")
    m2.metric("Average score", f"{data.composite_score.mean():.1f}" if len(data) else "—")
    m3.metric("High-risk suppliers", f"{(data.risk_level=='High').sum()}" if len(data) else "—")
    m4.metric("Regions represented", f"{data.region.nunique()}" if len(data) else "—")
    st.subheader("Supplier performance")
    left,right = st.columns([1.25,1])
    with left:
        top = data.nsmallest(10, "rank").sort_values("composite_score")
        fig = px.bar(top, x="composite_score", y="supplier_name", orientation="h",
                     color="composite_score", color_continuous_scale=["#b7d9c4","#176b4b"],
                     labels={"composite_score":"Composite score","supplier_name":"Supplier"})
        fig.update_layout(height=390, coloraxis_showscale=False, margin=dict(l=10,r=10,t=20,b=10))
        st.plotly_chart(fig, use_container_width=True)
    with right:
        region = data.groupby("region",as_index=False).agg(suppliers=("supplier_id","count"), avg_score=("composite_score","mean"))
        fig = px.bar(region, x="region", y="suppliers", color="avg_score",
                     color_continuous_scale="Greens", labels={"region":"Region","suppliers":"Suppliers","avg_score":"Average score"})
        fig.update_layout(height=390, margin=dict(l=10,r=10,t=20,b=10))
        st.plotly_chart(fig, use_container_width=True)
    st.subheader("Top-ranked suppliers")
    st.dataframe(score_table(data.nsmallest(8,"rank")), use_container_width=True, hide_index=True)
    st.info("Decision support only: validate supplier claims, food-safety status and current operational conditions before procurement.")

elif page == "Supplier directory":
    st.title("Supplier directory")
    st.caption("Search and filter the synthetic supplier universe.")
    data = filtered_data(scored_all)
    search = st.text_input("Search supplier, country or product")
    if search:
        mask = data.astype(str).apply(lambda col: col.str.contains(search, case=False, na=False)).any(axis=1)
        data = data[mask]
    min_score = st.slider("Minimum composite score", 0, 100, 0)
    risk = st.multiselect("Risk classification", ["Low","Medium","High"], default=["Low","Medium","High"])
    data = data[(data.composite_score >= min_score) & data.risk_level.isin(risk)]
    st.write(f"**{len(data)} suppliers found**")
    st.dataframe(score_table(data.sort_values("rank")), use_container_width=True, hide_index=True)
    export_button(data, "fresh_supply_supplier_directory.xlsx")

elif page == "Dynamic scorecard":
    st.title("Dynamic supplier scorecard")
    st.caption("Configure sourcing priorities. All six weights must total 100%. Rankings recalculate when weights change.")
    preset_cols = st.columns(4)
    presets = {
        "Balanced": DEFAULT_WEIGHTS,
        "Quality first": {"quality_score":35,"delivery_score":25,"financial_stability":10,"price_competitiveness":5,"sustainability_score":10,"certification_score":15},
        "Cost optimised": {"quality_score":15,"delivery_score":20,"financial_stability":10,"price_competitiveness":35,"sustainability_score":10,"certification_score":10},
        "Sustainability first": {"quality_score":20,"delivery_score":15,"financial_stability":10,"price_competitiveness":5,"sustainability_score":35,"certification_score":15}
    }
    for col, name in zip(preset_cols, presets):
        if col.button(name, use_container_width=True):
            st.session_state.weights = presets[name].copy()
            # Update widget state as well, otherwise Streamlit retains old slider values.
            for key, value in presets[name].items():
                st.session_state[f"weight_{key}"] = int(value)
            st.session_state.scenario = name
            st.rerun()
    st.markdown(f"**Active scenario:** {st.session_state.scenario}")
    edited = {}
    c1,c2 = st.columns(2)
    for i,(key,label) in enumerate(DIMENSION_LABELS.items()):
        target = c1 if i < 3 else c2
        with target:
            edited[key] = st.slider(label, 0, 60, int(st.session_state.weights[key]), 1, key=f"weight_{key}")
    total = sum(edited.values())
    if total == 100:
        st.success("Weight total: 100% · Valid configuration")
        st.session_state.weights = edited
        st.session_state.scenario = "Custom"
    else:
        st.warning(f"Weight total: {total}% · Adjust weights to exactly 100% to apply.")
    st.progress(min(total/100,1.0))
    st.divider()
    if total == 100:
        ranked = calculate_scores(raw, edited)
        old = calculate_scores(raw, DEFAULT_WEIGHTS)
        merged = ranked[["supplier_id","supplier_name","composite_score","rank"]].merge(
            old[["supplier_id","rank"]], on="supplier_id", suffixes=("_new","_default"))
        merged["rank_change"] = merged["rank_default"] - merged["rank_new"]
        a,b,c = st.columns(3)
        a.metric("Top supplier", ranked.iloc[0].supplier_name)
        b.metric("Top score", f"{ranked.iloc[0].composite_score:.2f}")
        c.metric("Suppliers re-ranked", f"{(merged.rank_change != 0).sum()}")
        st.subheader("Updated supplier ranking")
        st.dataframe(score_table(ranked.head(20)), use_container_width=True, hide_index=True)
        st.subheader("Impact of changing priorities")
        movers = merged.reindex(merged.rank_change.abs().sort_values(ascending=False).index).head(10)
        fig = px.bar(movers, x="supplier_name", y="rank_change",
                     color="rank_change", color_continuous_scale="RdYlGn",
                     labels={"supplier_name":"Supplier","rank_change":"Places improved (+) / declined (-)"})
        fig.update_layout(height=320, margin=dict(l=10,r=10,t=20,b=10), coloraxis_showscale=False)
        st.plotly_chart(fig, use_container_width=True)
        export_button(ranked, "fresh_supply_dynamic_ranking.xlsx")

elif page == "Supplier comparison":
    st.title("Supplier comparison")
    st.caption("Compare up to three suppliers across the six weighted dimensions.")
    options = raw.supplier_name.tolist()
    selected = st.multiselect("Choose suppliers", options, default=options[:2], max_selections=3)
    if len(selected) >= 2:
        comp = scored_all[scored_all.supplier_name.isin(selected)]
        metrics = list(DIMENSION_LABELS)
        fig = go.Figure()
        for _, row in comp.iterrows():
            fig.add_trace(go.Scatterpolar(r=[row[m] for m in metrics], theta=[DIMENSION_LABELS[m] for m in metrics],
                                          fill="toself", name=row.supplier_name))
        fig.update_layout(polar=dict(radialaxis=dict(visible=True,range=[0,100])),
                          height=480, margin=dict(l=30,r=30,t=30,b=30), legend=dict(orientation="h"))
        st.plotly_chart(fig, use_container_width=True)
        show_cols = ["supplier_name","country","category","composite_score"] + metrics + ["risk_score","risk_level"]
        st.dataframe(comp[show_cols].rename(columns={"supplier_name":"Supplier","composite_score":"Overall score",
                      "risk_score":"Risk score","risk_level":"Risk"}), use_container_width=True, hide_index=True)
    else:
        st.info("Select at least two suppliers to compare.")

elif page == "Sustainable sourcing":
    st.title("Sustainable sourcing")
    st.caption("Evaluate supplier sustainability and selected ethical / food-safety indicators.")
    data = filtered_data(scored_all)
    min_esg = st.slider("Minimum sustainability score", 0, 100, 75)
    ethical_only = st.checkbox("Only suppliers with verified ethical labour indicator")
    food_only = st.checkbox("Only suppliers with verified food-safety indicator")
    max_carbon = st.slider("Maximum carbon footprint (kg CO₂e per tonne)", 10, 120, 80)
    data = data[data.sustainability_score >= min_esg]
    data = data[data.carbon_kg_per_tonne <= max_carbon]
    if ethical_only: data = data[data.ethical_labour_verified == 1]
    if food_only: data = data[data.food_safety_verified == 1]
    a,b,c = st.columns(3)
    a.metric("Qualifying suppliers", len(data))
    b.metric("Average sustainability", f"{data.sustainability_score.mean():.1f}" if len(data) else "—")
    c.metric("Average carbon footprint", f"{data.carbon_kg_per_tonne.mean():.1f}" if len(data) else "—")
    st.dataframe(data[["supplier_name","country","category","sustainability_score","carbon_kg_per_tonne",
                       "ethical_labour_verified","food_safety_verified","certifications"]].rename(columns={
        "supplier_name":"Supplier","sustainability_score":"Sustainability","carbon_kg_per_tonne":"kg CO₂e/tonne",
        "ethical_labour_verified":"Ethical indicator","food_safety_verified":"Food safety indicator"}),
        use_container_width=True, hide_index=True)
    st.caption("The indicators are simulated fields, not independently audited ESG certifications or verified emissions disclosures.")

elif page == "Risk intelligence":
    st.title("Supplier risk intelligence")
    st.caption("Illustrative risk exposure model. Scores are synthetic and are not live geopolitical or weather feeds.")
    data = filtered_data(scored_all)
    risk_filter = st.multiselect("Risk level", ["Low","Medium","High"], default=["Medium","High"])
    data = data[data.risk_level.isin(risk_filter)]
    a,b,c = st.columns(3)
    a.metric("Suppliers shown", len(data))
    b.metric("High risk", int((data.risk_level=="High").sum()))
    c.metric("Average risk score", f"{data.risk_score.mean():.1f}" if len(data) else "—")
    risk_cols = ["geopolitical_risk","climate_risk","currency_risk","regulatory_risk","logistics_risk"]
    risk_labels = ["Geopolitical","Climate","Currency","Regulatory","Logistics"]
    region_risk = data.groupby("region",as_index=False).risk_score.mean()
    fig = px.bar(region_risk, x="region", y="risk_score", color="risk_score",
                 color_continuous_scale="Reds", labels={"region":"Region","risk_score":"Average risk score"})
    st.plotly_chart(fig, use_container_width=True)
    st.subheader("Supplier risk register")
    display = data[["supplier_name","country","category","risk_score","risk_level"]+risk_cols].sort_values("risk_score",ascending=False)
    st.dataframe(display.rename(columns={"supplier_name":"Supplier","risk_score":"Overall risk",
        "risk_level":"Risk","geopolitical_risk":"Geopolitical","climate_risk":"Climate",
        "currency_risk":"Currency","regulatory_risk":"Regulatory","logistics_risk":"Logistics"}),
        use_container_width=True, hide_index=True)
    st.warning("Illustrative alert: suppliers with a High classification should trigger procurement review and contingency planning. No real-time event is being reported.")

st.divider()
st.caption("FRESH SUPPLY · Academic prototype · All supplier records, scores and risk indicators are synthetic. This tool supports, but does not replace, procurement due diligence.")
