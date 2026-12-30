from __future__ import annotations

from pathlib import Path
import io
import json
import os
import sys
from typing import Any

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

from src.data_generator import CATEGORIES, REGIONS, generate_suppliers
from src.scoring import DEFAULT_WEIGHTS, DIMENSION_LABELS, calculate_scores, calculate_evidence_aware_scores
from src.ai_advisor import ask_procurement_advisor, build_supplier_context
from src.decision_engine import assess_perishability, build_award_pack, build_risk_watchlist, recommend_suppliers
from src.document_intelligence import build_document_context, extract_document_text
from src.esg_engine import rank_sustainable_suppliers
from src.disruption_monitor import fetch_disruption_articles
from src.predictive_risk import build_predictive_risk_demo, load_phase3_validation_history
from src.real_data import (
    build_real_supplier_scorecard,
    derive_supplier_performance_from_tables,
    goods_receipt_template,
    market_price_template,
    prepare_market_price_data,
    purchase_order_template,
    quality_inspection_template,
    supplier_template,
    validate_procurement_tables,
)
from src.live_intelligence import (
    build_alert_register,
    enrich_weather_with_suppliers,
    fetch_weather_signals,
    match_disruptions_to_suppliers,
)
from src.persistence import (
    check_database_connection,
    create_database_engine,
    get_control_database_url,
    list_import_batches,
    load_market_price_observations,
    load_procurement_tables,
    save_market_price_import,
    save_procurement_import,
)
from src.mysql_security import build_mysql_tls_connect_args
from src.identity import (
    TenantAccessError,
    resolve_authenticated_access,
    role_can_write,
)
from src.tenant_database import (
    TenantDatabaseAccessError,
    resolve_tenant_database_route,
    resolve_tenant_database_url,
)


@st.cache_data(ttl=900, show_spinner=False)
def cached_disruption_articles(topic: str, time_window: str) -> pd.DataFrame:
    return fetch_disruption_articles(topic, time_window)


@st.cache_data(ttl=900, show_spinner=False)
def cached_weather_signals(countries: tuple[str, ...]) -> pd.DataFrame:
    forecast = fetch_weather_signals(list(countries))
    return enrich_weather_with_suppliers(forecast, load_data())

@st.cache_resource(show_spinner=False)
def cached_database_engine(
    database_url: str,
    tls_mode: str,
    ca_pem: str | None,
    ca_path: str | None,
):
    connect_args = build_mysql_tls_connect_args(
        mode=tls_mode,
        ca_pem=ca_pem,
        ca_path=ca_path,
    )
    return create_database_engine(database_url, connect_args=connect_args)


def app_config_value(key: str, default: str | None = None) -> str | None:
    """Read non-secret app settings from environment first, then Streamlit secrets."""
    value = os.getenv(key)
    if value is not None:
        return value
    try:
        secret_value = st.secrets.get(key)
    except Exception:
        secret_value = None
    return str(secret_value) if secret_value is not None else default


def configured_control_database_url() -> str | None:
    """Resolve only the control-plane connection from server-side configuration."""
    return get_control_database_url() or app_config_value("FRESH_SUPPLY_CONTROL_DATABASE_URL")


def configured_secret(secret_ref: str) -> str | None:
    """Resolve a tenant DB URL from an environment variable or Streamlit secrets."""
    return app_config_value(secret_ref)


def configured_database_engine(database_url: str):
    """Create/reuse a database engine with the environment's MySQL TLS policy."""
    default_tls_mode = "required" if AUTH_MODE == "oidc" else "disabled"
    tls_mode = str(app_config_value("FRESH_SUPPLY_MYSQL_TLS_MODE", default_tls_mode)).strip().lower()
    if AUTH_MODE == "oidc" and tls_mode != "required":
        raise ValueError("OIDC workspaces require FRESH_SUPPLY_MYSQL_TLS_MODE=required.")
    ca_pem = app_config_value("FRESH_SUPPLY_MYSQL_SSL_CA_PEM")
    ca_path = app_config_value("FRESH_SUPPLY_MYSQL_SSL_CA_PATH")
    return cached_database_engine(database_url, tls_mode, ca_pem, ca_path)


@st.cache_data(show_spinner=False)
def cached_predictive_risk_demo() -> dict[str, Any]:
    return build_predictive_risk_demo(history=load_phase3_validation_history())

st.set_page_config(
    page_title="Fresh Supply | Procurement Intelligence",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Authentication and tenant context
# ---------------------------------------------------------------------------
AUTH_MODE = str(app_config_value("FRESH_SUPPLY_AUTH_MODE", "disabled")).strip().lower()
PERSISTENCE_ENABLED = str(app_config_value("FRESH_SUPPLY_ENABLE_PERSISTENCE", "")).strip().lower() in {"1", "true", "yes"}
CONTROL_DATABASE_URL = configured_control_database_url()
CURRENT_TENANT_DATABASE_URL: str | None = None
CURRENT_TENANT_ID: str | None = None
CURRENT_ACTOR_ID = "demo-user"
CURRENT_ROLE = "viewer"
CURRENT_CAN_WRITE = False


def stop_with_auth_message(message: str, *, show_logout: bool = False) -> None:
    st.error(message)
    if show_logout and hasattr(st, "logout"):
        st.button("Sign out", on_click=st.logout)
    st.stop()


if AUTH_MODE == "development":
    # This bypass is deliberately restricted to the Codespaces devcontainer.
    # Do not set this mode in Streamlit Community Cloud or a customer environment.
    if app_config_value("FRESH_SUPPLY_ENVIRONMENT") != "codespaces":
        stop_with_auth_message("Development authentication is only allowed inside the configured Codespaces environment.")
    if not PERSISTENCE_ENABLED or not CONTROL_DATABASE_URL:
        stop_with_auth_message("Codespaces control-plane persistence is enabled without a configured MySQL database.")
    CURRENT_TENANT_ID = str(app_config_value("FRESH_SUPPLY_TENANT_ID", "")).strip()
    if CURRENT_TENANT_ID != "codespaces-development":
        stop_with_auth_message("The Codespaces development tenant is missing or invalid.")
    CURRENT_ACTOR_ID = os.getenv("FRESH_SUPPLY_ACTOR_ID", "codespaces-user").strip() or "codespaces-user"
    CURRENT_ROLE = "viewer"
    CURRENT_CAN_WRITE = False

elif AUTH_MODE == "oidc":
    if not PERSISTENCE_ENABLED or not CONTROL_DATABASE_URL:
        stop_with_auth_message("OIDC access requires a configured control-plane database and enabled persistence.")
    try:
        auth_configuration = st.secrets.get("auth")
    except Exception:
        auth_configuration = None
    if not auth_configuration:
        stop_with_auth_message(
            "Sign-in is not configured. Add the Streamlit [auth] OIDC settings to the app's secret store."
        )

    try:
        logged_in = bool(st.user.is_logged_in)
    except Exception:
        logged_in = False

    if not logged_in:
        st.title("Fresh Supply")
        st.subheader("Sign in to your procurement workspace")
        st.caption("Access is invitation-only. Your account must be assigned to an active customer workspace.")
        st.button("Continue with your work account", on_click=st.login, type="primary")
        st.stop()

    try:
        identity_claims = st.user.to_dict()
        database_engine_for_auth = configured_database_engine(CONTROL_DATABASE_URL)
        access = resolve_authenticated_access(database_engine_for_auth, identity_claims)
    except TenantAccessError as exc:
        stop_with_auth_message(str(exc), show_logout=True)
    except Exception:
        stop_with_auth_message(
            "We could not verify your workspace access. Please sign out and try again, or contact your workspace administrator.",
            show_logout=True,
        )

    if not access.memberships:
        stop_with_auth_message(
            f"No active Fresh Supply workspace is assigned to {access.email}. Ask your administrator for an invitation.",
            show_logout=True,
        )

    selected_access = access.memberships[0]
    if len(access.memberships) > 1:
        labels = {
            f"{membership.tenant_name} · {membership.role} · {membership.tenant_id}": membership
            for membership in access.memberships
        }
        selected_label = st.sidebar.selectbox("Workspace", list(labels))
        selected_access = labels[selected_label]

    CURRENT_TENANT_ID = selected_access.tenant_id
    CURRENT_ACTOR_ID = access.identity_id
    CURRENT_ROLE = selected_access.role
    CURRENT_CAN_WRITE = role_can_write(CURRENT_ROLE)
    st.sidebar.caption(f"Signed in as {access.email}")
    st.sidebar.caption(f"Access role: {CURRENT_ROLE.replace('_', ' ').title()}")
    st.sidebar.button("Sign out", on_click=st.logout)

elif AUTH_MODE == "disabled":
    if PERSISTENCE_ENABLED:
        stop_with_auth_message(
            "Persistent storage is enabled without an authentication mode. Use Codespaces development mode or configure OIDC."
        )
else:
    stop_with_auth_message("FRESH_SUPPLY_AUTH_MODE must be 'disabled', 'development' or 'oidc'.")


# Resolve tenant routing only after authentication (OIDC) or the fixed,
# Codespaces-only development identity has been established. The control-plane
# connection is never used by procurement save/load functions.
if PERSISTENCE_ENABLED:
    if not CONTROL_DATABASE_URL or not CURRENT_TENANT_ID or not CURRENT_ACTOR_ID:
        stop_with_auth_message("Persistence is enabled without a verified control-plane identity and tenant.")
    try:
        control_engine_for_routing = configured_database_engine(CONTROL_DATABASE_URL)
        tenant_route = resolve_tenant_database_route(
            control_engine_for_routing,
            identity_id=CURRENT_ACTOR_ID,
            tenant_id=CURRENT_TENANT_ID,
        )
        CURRENT_ROLE = tenant_route.role
        CURRENT_CAN_WRITE = role_can_write(CURRENT_ROLE)
        CURRENT_TENANT_DATABASE_URL = resolve_tenant_database_url(
            tenant_route,
            secret_resolver=configured_secret,
        )
    except TenantDatabaseAccessError as exc:
        stop_with_auth_message(str(exc), show_logout=AUTH_MODE == "oidc")
    except Exception:
        stop_with_auth_message(
            "The workspace database could not be securely resolved. Contact the platform administrator.",
            show_logout=AUTH_MODE == "oidc",
        )


# ---------------------------------------------------------------------------
# Design system
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
      @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
      :root { --ink:#17251f; --muted:#718078; --green:#176b4b; --mint:#e8f2eb; --line:#e5ebe6; }
      html, body, [class*="css"] { font-family:'DM Sans',sans-serif; }
      .stApp { background:linear-gradient(180deg,#f8faf8 0%,#f3f6f3 100%); color:var(--ink); }
      [data-testid="stHeader"] { background:rgba(248,250,248,.96) !important; }
      [data-testid="stToolbar"] { background:transparent !important; }
      [data-testid="stAppViewContainer"] { background:transparent; }
      [data-testid="stMain"] { background:transparent; }
      [data-testid="stMultiSelect"] [data-baseweb="tag"] {
        background:#e5f1e8 !important; color:#20583d !important;
        border:1px solid #c9dfcf !important; border-radius:8px !important;
      }
      [data-testid="stMultiSelect"] [data-baseweb="tag"] span,
      [data-testid="stMultiSelect"] [data-baseweb="tag"] svg { color:#20583d !important; fill:#20583d !important; }
      [data-testid="stMultiSelect"] [data-baseweb="select"] > div,
      [data-testid="stSelectbox"] [data-baseweb="select"] > div {
        background:#fff !important; border-color:#dce6de !important; border-radius:11px !important;
      }
      [data-testid="stTextInput"] input, [data-testid="stNumberInput"] input {
        background:#fff !important; border-color:#dce6de !important; border-radius:10px !important;
      }
      [data-testid="stSlider"] [role="slider"] { background:#26734d !important; }
      [data-testid="stProgress"] > div > div { background:#26734d !important; }
      [data-testid="stRadio"] label, [data-testid="stCheckbox"] label { color:#2b4035; }
      [data-testid="stTabs"] button[aria-selected="true"] { color:#176b4b !important; }
      .stSelectbox label, .stMultiSelect label, .stTextInput label,
      .stSlider label, .stFileUploader label { color:#405349 !important; font-weight:650 !important; }
      div[data-testid="stAlert"] { border-radius:12px; }
      [data-testid="stDataFrame"] { border:1px solid #e3ebe4; border-radius:12px; overflow:hidden; }
      [data-testid="stPlotlyChart"] { background:#fff; border:1px solid #e7eee8; border-radius:15px; padding:8px; }
      .stButton button, [data-testid="stDownloadButton"] button {
        border-radius:10px !important; transition:all .15s ease;
      }
      .stButton button[kind="primary"] { background:#176b4b !important; border-color:#176b4b !important; }
      @media (max-width: 900px) {
        .block-container { padding-left:1rem; padding-right:1rem; }
        [data-testid="stHorizontalBlock"] { gap:.65rem; }
      }
      .block-container { max-width:1540px; padding-top:1.45rem; padding-bottom:3rem; }
      [data-testid="stSidebar"] { background:#142a23; border-right:1px solid #294239; }
      [data-testid="stSidebar"] * { color:#edf5ef !important; }
      [data-testid="stSidebar"] [data-testid="stRadio"] label { padding:.35rem .55rem; border-radius:8px; }
      h1,h2,h3 { font-family:'Manrope',sans-serif; letter-spacing:-.035em; color:#17251f; }
      h1 { font-size:2.05rem !important; font-weight:800 !important; }
      h2 { font-size:1.35rem !important; font-weight:750 !important; }
      h3 { font-size:1.05rem !important; font-weight:700 !important; }
      [data-testid="stMetric"] { background:white; border:1px solid var(--line); border-radius:15px; padding:17px 18px; box-shadow:0 3px 12px rgba(20,42,35,.035); }
      [data-testid="stMetricLabel"] { color:#68776f !important; font-size:.82rem; font-weight:600; }
      [data-testid="stMetricValue"] { color:#152b22 !important; font-family:'Manrope',sans-serif; font-weight:800; }
      [data-testid="stVerticalBlockBorderWrapper"] { border-color:var(--line) !important; border-radius:16px !important; }
      .hero { padding:24px 28px; border-radius:20px; color:#f2f8f3; background:radial-gradient(circle at 85% 15%,rgba(119,181,144,.35),transparent 28%),linear-gradient(115deg,#142e25,#1e5a40 68%,#2c7651); margin-bottom:18px; box-shadow:0 12px 32px rgba(21,67,48,.13); }
      .hero-kicker { text-transform:uppercase; letter-spacing:.16em; font-size:.72rem; font-weight:700; color:#c4e1cd; }
      .hero-title { font-family:'Manrope',sans-serif; font-size:2rem; line-height:1.12; font-weight:800; margin:.35rem 0 .5rem; color:#fff; }
      .hero-copy { color:#dcece1; max-width:760px; font-size:.95rem; }
      .eyebrow { color:#708078; font-size:.72rem; letter-spacing:.13em; text-transform:uppercase; font-weight:700; }
      .insight { background:#fff; border:1px solid var(--line); border-left:4px solid #3d8b63; border-radius:12px; padding:14px 16px; }
      .insight strong { color:#1d5139; }
      .pill { display:inline-block; padding:4px 9px; background:#e8f2eb; color:#1d6848; border-radius:99px; font-size:.72rem; font-weight:700; }
      .muted { color:#75827b; font-size:.84rem; }
      div.stButton > button { border-radius:10px; font-weight:650; }
      div[data-testid="stDownloadButton"] button { border-radius:10px; }
      .section-head { display:flex; align-items:center; justify-content:space-between; gap:12px; margin:1rem 0 .55rem; }
      .section-head span { color:#718078; font-size:.8rem; }
      [data-testid="stExpander"] { background:rgba(255,255,255,.78); border:1px solid #e3ebe4; border-radius:13px; }
      [data-testid="stSidebar"] [data-testid="stRadio"] label { margin:.12rem 0; }
      [data-testid="stSidebar"] [data-testid="stSelectbox"] label { color:#c9ddd0 !important; font-size:.78rem; }
      .quick-step { height:100%; padding:14px 15px; background:#fff; border:1px solid #e3ebe4; border-radius:13px; }
      .quick-step .step-no { color:#39835c; font-size:.7rem; font-weight:800; letter-spacing:.1em; text-transform:uppercase; }
      .quick-step strong { display:block; color:#1d5139; margin:.22rem 0; font-size:.92rem; }
      .quick-step p { color:#66766d; font-size:.8rem; line-height:1.45; margin:0; }
      .prototype-note { padding:9px 13px; margin:.35rem 0 1rem; border:1px solid #dce9df; border-radius:10px; background:#edf5ef; color:#42634f; font-size:.78rem; }
      @media (max-width: 700px) { .hero {padding:20px;} .hero-title {font-size:1.55rem;} }
    </style>
    """,
    unsafe_allow_html=True,
)

COLORS = {
    "green": "#176b4b",
    "mint": "#a8d5b7",
    "dark": "#142a23",
    "amber": "#d99a32",
    "red": "#c65c51",
    "blue": "#648da7",
    "grey": "#8c9992",
}
PLOT_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(family="DM Sans, sans-serif", color="#53635a"),
    margin=dict(l=12, r=12, t=28, b=12),
    hoverlabel=dict(bgcolor="#142a23", font_color="white"),
)


# ---------------------------------------------------------------------------
# Data and shared helpers
# ---------------------------------------------------------------------------
TARGET_SUPPLIER_COUNT = 120
REQUIRED_PROCUREMENT_FIELDS = {
    "supplier_profile", "estimated_unit_price_usd_per_kg",
    "minimum_order_tonnes", "monthly_capacity_tonnes", "lead_time_days",
    "cold_chain_score", "traceability_score", "payment_terms_days",
}


@st.cache_data(ttl=30, show_spinner=False)
def cached_workspace_supplier_data(database_url: str, tenant_id: str) -> pd.DataFrame:
    """Load the current tenant's saved procurement history for workspace analysis."""
    engine = configured_database_engine(database_url)
    try:
        tables = load_procurement_tables(engine, tenant_id=tenant_id)
    finally:
        engine.dispose()
    if tables["suppliers"].empty or tables["purchase_orders"].empty:
        return pd.DataFrame()
    return build_real_supplier_scorecard(tables)


@st.cache_data(show_spinner=False)
def load_data() -> pd.DataFrame:
    """Load the current dataset or regenerate a reproducible expanded demo universe."""
    path = ROOT / "data" / "suppliers.csv"
    if path.exists():
        frame = pd.read_csv(path)
        if len(frame) == TARGET_SUPPLIER_COUNT and REQUIRED_PROCUREMENT_FIELDS.issubset(frame.columns):
            return frame
    # Older bundled CSVs are superseded in memory by the richer synthetic dataset.
    return generate_suppliers(TARGET_SUPPLIER_COUNT, 42)


def score_data(frame: pd.DataFrame, weights: dict[str, int] | None = None) -> pd.DataFrame:
    return calculate_scores(frame, weights or DEFAULT_WEIGHTS)




@st.cache_data(ttl=30, show_spinner=False)
def cached_workspace_supplier_data(database_url: str, tenant_id: str) -> pd.DataFrame:
    """Load only the current tenant's persisted procurement records."""
    engine = configured_database_engine(database_url)
    try:
        tables = load_procurement_tables(engine, tenant_id=tenant_id)
    finally:
        engine.dispose()
    if tables["suppliers"].empty or tables["purchase_orders"].empty:
        return pd.DataFrame()
    return build_real_supplier_scorecard(tables)


def real_supplier_view(frame: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "rank", "supplier_id", "supplier_name", "category", "product",
        "country", "state", "currency", "unit", "composite_score",
        "score_coverage_pct", "score_status", "purchase_order_count",
        "receipt_count", "on_time_delivery_pct", "quality_score",
        "rejection_rate_pct", "price_competitiveness",
        "historical_weighted_po_unit_price", "evidence_level",
    ]
    labels = {
        "rank": "Rank", "supplier_id": "Supplier ID",
        "supplier_name": "Supplier", "category": "Category",
        "product": "Product", "country": "Country", "state": "State",
        "currency": "Currency", "unit": "Unit",
        "composite_score": "Evidence-aware score",
        "score_coverage_pct": "Score coverage (%)",
        "score_status": "Evidence status",
        "purchase_order_count": "Purchase orders",
        "receipt_count": "Receipts",
        "on_time_delivery_pct": "On-time delivery (%)",
        "quality_score": "Quality acceptance (%)",
        "rejection_rate_pct": "Rejection (%)",
        "price_competitiveness": "Relative price score",
        "historical_weighted_po_unit_price": "Historical PO price",
        "evidence_level": "Evidence volume",
    }
    available = [column for column in columns if column in frame.columns]
    return frame[available].rename(columns=labels)


def filtered_real_suppliers(frame: pd.DataFrame, key: str) -> pd.DataFrame:
    categories = sorted(frame["category"].dropna().astype(str).unique().tolist())
    locations = sorted(frame["region"].dropna().astype(str).unique().tolist())
    c1, c2, c3 = st.columns([1, 1, 1])
    selected_categories = c1.multiselect(
        "Product category", categories, default=categories, key=f"{key}_real_category"
    )
    selected_locations = c2.multiselect(
        "Supplier location", locations, default=locations, key=f"{key}_real_location",
        help="Country is preferred; state is used where country was not supplied."
    )
    evidence_options = ["All", "Rankable", "Insufficient evidence"]
    evidence_filter = c3.selectbox(
        "Evidence coverage", evidence_options, key=f"{key}_real_evidence"
    )
    result = frame[frame["category"].astype(str).isin(selected_categories)].copy()
    if locations:
        result = result[result["region"].astype("string").isin(selected_locations)].copy()
    if evidence_filter == "Rankable":
        result = result[result["rank"].notna()]
    elif evidence_filter == "Insufficient evidence":
        result = result[result["rank"].isna()]
    return result


def render_real_supplier_profile(row: pd.Series) -> None:
    st.markdown(f"### {row['supplier_name']}")
    st.caption(
        f"{row['supplier_id']} · {row['product']} · {row['category']} · "
        f"{row.get('country', '')} · {row.get('state', '')}"
    )
    rankable = pd.notna(row.get("composite_score"))
    a, b, c, d = st.columns(4)
    a.metric("Evidence-aware score", f"{float(row['composite_score']):.1f}/100" if rankable else "Unranked")
    b.metric("Score coverage", f"{float(row['score_coverage_pct']):.0f}%")
    c.metric("Purchase orders", int(row["purchase_order_count"]))
    d.metric("Receipts", int(row["receipt_count"]))

    st.caption(f"Status: **{row['score_status']}** · Evidence volume: **{row['evidence_level']}**")
    actual_metrics = [
        ("Quality acceptance", "quality_score", "%"),
        ("On-time delivery", "delivery_score", "%"),
        ("Relative price score", "price_competitiveness", "/100"),
    ]
    dimension_data = []
    for label, column, suffix in actual_metrics:
        value = row.get(column, pd.NA)
        if pd.notna(value):
            dimension_data.append({"Observed measure": label, "Score": float(value)})
    left, right = st.columns([1.2, 1])
    with left:
        section_header("Observed supplier performance")
        if dimension_data:
            chart = pd.DataFrame(dimension_data)
            fig = px.bar(
                chart, x="Score", y="Observed measure", orientation="h",
                color="Score", color_continuous_scale=["#dceee2", "#176b4b"],
                range_color=(0, 100), labels={"Score": "Observed score / 100"},
            )
            fig.update_layout(**PLOT_LAYOUT, height=280, coloraxis_showscale=False, xaxis=dict(range=[0,100]))
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No completed delivery or quality evidence is available yet.")
    with right:
        section_header("Evidence behind the metrics")
        st.write(f"- Delivered receipt events: **{int(row['receipt_count'])}**")
        st.write(f"- Inspections: **{int(row['quality_inspection_count'])}**")
        st.write(f"- Inspection coverage: **{float(row['inspection_coverage_pct']):.1f}%**" if pd.notna(row.get("inspection_coverage_pct")) else "- Inspection coverage: **Not available**")
        st.write(f"- Average delay: **{float(row['average_delay_days']):.2f} days**" if pd.notna(row.get("average_delay_days")) else "- Average delay: **Not available**")
        price = row.get("historical_weighted_po_unit_price", pd.NA)
        st.write(
            f"- Historical weighted PO price: **{float(price):,.2f} {row['currency']}/{row['unit']}**"
            if pd.notna(price) else "- Historical weighted PO price: **Not available**"
        )
    missing = [
        DIMENSION_LABELS[key] for key in DIMENSION_LABELS
        if pd.isna(row.get(key, pd.NA))
    ]
    if missing:
        card_note(
            "Evidence still needed",
            "No verified record is currently available for: " + ", ".join(missing) +
            ". These dimensions are excluded from the current score rather than treated as zero.",
            "amber",
        )
    st.caption(
        f"Source: {row['data_source']}. Price comparison: {row['price_comparison_status']}. "
        "Historical PO price is not an invoice-verified landed cost or a live supplier quotation."
    )


def render_real_executive_cockpit(scored_frame: pd.DataFrame) -> None:
    hero(
        "Customer procurement data",
        "Understand actual supplier performance.",
        "This workspace is powered by the active customer's saved purchase orders, goods receipts and quality inspections. Missing measures remain unassessed.",
    )
    data = filtered_real_suppliers(scored_frame, "real_exec")
    rankable = data[data["rank"].notna()]
    total_receipts = int(data["receipt_count"].sum()) if len(data) else 0
    total_pos = int(data["purchase_order_count"].sum()) if len(data) else 0
    suppliers = int(data["supplier_id"].nunique()) if len(data) else 0
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Suppliers", suppliers)
    k2.metric("Supplier/product records", len(data))
    k3.metric("Purchase orders", total_pos)
    k4.metric("Receipts", total_receipts)
    k5.metric("Rankable records", len(rankable))
    if data.empty:
        st.info("No supplier records match the current filters.")
        return

    left, right = st.columns(2)
    with left:
        section_header("Observed delivery performance")
        delivery = data.dropna(subset=["on_time_delivery_pct"])
        if not delivery.empty:
            chart_data = delivery.groupby("category", as_index=False)["on_time_delivery_pct"].mean()
            fig = px.bar(
                chart_data, x="category", y="on_time_delivery_pct",
                labels={"category": "Category", "on_time_delivery_pct": "On-time received quantity (%)"},
                color="on_time_delivery_pct", color_continuous_scale=["#dceee2", "#176b4b"],
            )
            fig.update_layout(**PLOT_LAYOUT, height=330, coloraxis_showscale=False, yaxis=dict(range=[0,100]))
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No completed deliveries with actual dates have been imported.")
    with right:
        section_header("Observed quality acceptance")
        quality = data.dropna(subset=["quality_score"])
        if not quality.empty:
            chart_data = quality.groupby("category", as_index=False)["quality_score"].mean()
            fig = px.bar(
                chart_data, x="category", y="quality_score",
                labels={"category": "Category", "quality_score": "Accepted quantity / inspected quantity (%)"},
                color="quality_score", color_continuous_scale=["#f1e5c9", "#176b4b"],
            )
            fig.update_layout(**PLOT_LAYOUT, height=330, coloraxis_showscale=False, yaxis=dict(range=[0,100]))
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No quality inspections have been imported.")
    coverage = data["score_coverage_pct"].value_counts().sort_index().rename_axis("Evidence weight available (%)").reset_index(name="Supplier/product records")
    section_header("Evidence coverage", "Shows how much of the configured six-dimension scorecard is supported by actual records.")
    st.dataframe(coverage, use_container_width=True, hide_index=True)
    low_evidence = data[data["rank"].isna()]
    if not low_evidence.empty:
        card_note(
            "Some supplier records are not yet rankable",
            f"{len(low_evidence)} supplier/product records have less than 50% of configured scorecard weight supported by evidence. Collect the missing financial, price, ESG or certification records before relying on a ranking.",
            "amber",
        )
    section_header("Supplier leaders", "Ranked only where the minimum evidence threshold is met.")
    if not rankable.empty:
        display_table(real_supplier_view(rankable.sort_values("rank").head(20)), 430)
    else:
        st.info("No supplier/product record currently meets the 50% score-coverage threshold.")

def money_index(value: float) -> str:
    return f"{value:,.1f}"


def section_header(title: str, description: str | None = None) -> None:
    st.markdown(f"## {title}")
    if description:
        st.caption(description)


def quick_step(number: str, title: str, description: str) -> None:
    st.markdown(
        f'<div class="quick-step"><div class="step-no">{number}</div>'
        f'<strong>{title}</strong><p>{description}</p></div>',
        unsafe_allow_html=True,
    )


def hero(kicker: str, title: str, copy: str) -> None:
    st.markdown(
        f'<div class="hero"><div class="hero-kicker">{kicker}</div>'
        f'<div class="hero-title">{title}</div><div class="hero-copy">{copy}</div></div>',
        unsafe_allow_html=True,
    )


def card_note(title: str, body: str, tone: str = "green") -> None:
    border = {"green": "#3d8b63", "amber": "#d99a32", "red": "#c65c51", "blue": "#648da7"}.get(tone, "#3d8b63")
    st.markdown(
        f'<div class="insight" style="border-left-color:{border}"><strong>{title}</strong><br>{body}</div>',
        unsafe_allow_html=True,
    )


def safe_mean(frame: pd.DataFrame, column: str) -> float:
    return float(frame[column].mean()) if len(frame) and column in frame else 0.0


def make_excel(sheets: dict[str, pd.DataFrame]) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name[:31], index=False)
    return buffer.getvalue()


def export_controls(frame: pd.DataFrame, filename: str = "fresh_supply_export.xlsx") -> None:
    st.download_button(
        "Download Excel workbook",
        data=make_excel({"Supplier data": frame}),
        file_name=filename,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=False,
    )


def display_table(frame: pd.DataFrame, height: int = 420) -> None:
    st.dataframe(
        frame,
        use_container_width=True,
        height=height,
        hide_index=True,
        column_config={
            "composite_score": st.column_config.ProgressColumn("Overall score", min_value=0, max_value=100, format="%.1f"),
            "quality_score": st.column_config.NumberColumn("Quality", format="%.1f"),
            "delivery_score": st.column_config.NumberColumn("Delivery", format="%.1f"),
            "sustainability_score": st.column_config.NumberColumn("Sustainability", format="%.1f"),
            "risk_score": st.column_config.ProgressColumn("Risk exposure", min_value=0, max_value=100, format="%.1f"),
            "estimated_unit_price_usd_per_kg": st.column_config.NumberColumn("Indicative price (USD/kg)", format="$%.2f"),
            "monthly_capacity_tonnes": st.column_config.NumberColumn("Capacity (t/month)", format="%.1f"),
            "lead_time_days": st.column_config.NumberColumn("Lead time (days)", format="%d"),
            "carbon_kg_per_tonne": st.column_config.NumberColumn("Carbon kg CO₂e/t", format="%.1f"),
        },
    )


def supplier_view(frame: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "rank", "supplier_id", "supplier_name", "supplier_profile",
        "country", "category", "product", "composite_score",
        "quality_score", "delivery_score", "estimated_unit_price_usd_per_kg", "risk_level",
    ]
    names = {
        "rank": "Rank", "supplier_id": "Supplier ID", "supplier_name": "Supplier",
        "supplier_profile": "Supplier profile", "country": "Country",
        "category": "Category", "product": "Product",
        "composite_score": "Overall score", "quality_score": "Quality",
        "delivery_score": "Delivery", "estimated_unit_price_usd_per_kg": "Indicative USD/kg",
        "risk_level": "Risk",
    }
    available = [column for column in columns if column in frame.columns]
    return frame[available].rename(columns=names)


def filtered_suppliers(frame: pd.DataFrame, key: str) -> pd.DataFrame:
    c1, c2, c3 = st.columns([1, 1, 1])
    cats = c1.multiselect("Supplier category", CATEGORIES, default=CATEGORIES, key=f"{key}_cat", help="Choose the produce category you want to source.")
    regions = c2.multiselect("Sourcing region", list(REGIONS), default=list(REGIONS), key=f"{key}_reg", help="Limit the view to selected supplier regions.")
    risks = c3.multiselect("Risk band", ["Low", "Medium", "High"], default=["Low", "Medium", "High"], key=f"{key}_risk", help="Risk is an exposure indicator, separate from the supplier performance score.")
    return frame[
        frame["category"].isin(cats)
        & frame["region"].isin(regions)
        & frame["risk_level"].isin(risks)
    ].copy()


def render_empty(message: str) -> None:
    st.info(message)


def score_explanation(row: pd.Series, weights: dict[str, int]) -> str:
    contributions = {
        DIMENSION_LABELS[k]: float(row[k]) * float(v) / 100
        for k, v in weights.items()
    }
    strongest = sorted(contributions.items(), key=lambda x: x[1], reverse=True)[:2]
    weakest = sorted(contributions.items(), key=lambda x: x[1])[:2]
    best = ", ".join(f"{name} ({value:.1f} pts)" for name, value in strongest)
    watch = ", ".join(f"{name} ({value:.1f} pts)" for name, value in weakest)
    return f"Biggest score contributions: {best}. Lowest contributions under the current weighting: {watch}."


def render_supplier_profile(row: pd.Series, weights: dict[str, int]) -> None:
    st.markdown(f"### {row['supplier_name']}")
    st.caption(f"{row['supplier_id']} · {row['supplier_profile']} · {row['product']} · {row['category']} · {row['country']} · {row['region']}")
    a, b, c, d = st.columns(4)
    a.metric("Current rank", f"#{int(row['rank'])}")
    b.metric("Composite score", f"{row['composite_score']:.1f}/100")
    c.metric("Risk classification", row["risk_level"])
    d.metric("On-time delivery", f"{row['on_time_delivery_pct']:.1f}%")
    left, right = st.columns([1.25, 1])
    with left:
        labels = [DIMENSION_LABELS[k] for k in DIMENSION_LABELS]
        values = [float(row[k]) for k in DIMENSION_LABELS]
        radar = go.Figure(go.Scatterpolar(r=values, theta=labels, fill="toself", line=dict(color=COLORS["green"], width=3)))
        radar.update_layout(**PLOT_LAYOUT, height=330, showlegend=False,
                            polar=dict(bgcolor="rgba(232,242,235,.48)", radialaxis=dict(range=[0, 100], gridcolor="#dce5de")))
        st.plotly_chart(radar, use_container_width=True, key=f"profile_radar_{row['supplier_id']}")
    with right:
        st.markdown("**Score explanation**")
        card_note("How this score is formed", score_explanation(row, weights))
        st.markdown("**Operational indicators**")
        st.write(f"- Rejection rate: **{row['rejection_rate_pct']:.2f}%**")
        st.write(f"- Average delay: **{row['avg_delay_days']:.2f} days**")
        st.write(f"- Carbon intensity: **{row['carbon_kg_per_tonne']:.1f} kg CO₂e/tonne**")
        st.write(f"- Certifications listed: **{row['certifications']}**")
    st.markdown("**Risk exposure profile**")
    risk_fields = {
        "Geopolitical": "geopolitical_risk", "Climate": "climate_risk",
        "Currency": "currency_risk", "Regulatory": "regulatory_risk", "Logistics": "logistics_risk",
    }
    risk_df = pd.DataFrame({"Exposure": list(risk_fields), "Score": [row[v] for v in risk_fields.values()]})
    bars = px.bar(risk_df, x="Score", y="Exposure", orientation="h", color="Score",
                  color_continuous_scale=["#a8d5b7", "#d99a32", "#c65c51"], range_color=(0, 100))
    bars.update_layout(**PLOT_LAYOUT, height=260, coloraxis_showscale=False, xaxis=dict(range=[0, 100], title=None))
    st.plotly_chart(bars, use_container_width=True, key=f"profile_risk_{row['supplier_id']}")
    st.markdown("**Commercial and operating fit**")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Indicative price", f"${row['estimated_unit_price_usd_per_kg']:.2f}/kg", help="Synthetic reference price for demonstration. Request a current written quotation.")
    m2.metric("Monthly capacity", f"{row['monthly_capacity_tonnes']:.1f} tonnes")
    m3.metric("Minimum order", f"{row['minimum_order_tonnes']:.1f} tonnes")
    m4.metric("Indicative lead time", f"{int(row['lead_time_days'])} days", help="Synthetic planning value. Confirm the supplier's current lead time.")
    m5, m6, m7 = st.columns(3)
    m5.metric("Cold-chain indicator", f"{row['cold_chain_score']:.1f}/100")
    m6.metric("Traceability indicator", f"{row['traceability_score']:.1f}/100")
    m7.metric("Payment terms", f"{int(row['payment_terms_days'])} days")
    st.caption("Supplier attributes, commercial estimates, certificates, scores and risk indicators are synthetic demonstration data, not verified disclosures.")


# ---------------------------------------------------------------------------
# Application state and navigation
# ---------------------------------------------------------------------------
demo_raw = load_data()
if "weights" not in st.session_state:
    st.session_state.weights = DEFAULT_WEIGHTS.copy()
if "scenario" not in st.session_state:
    st.session_state.scenario = "Balanced"

weights = st.session_state.weights.copy()

st.sidebar.markdown(
    '<div style="padding:8px 4px 14px"><div style="font-size:1.35rem;font-weight:800;font-family:Manrope,sans-serif;letter-spacing:-.04em">🌿 FRESH SUPPLY</div><div style="font-size:.68rem;letter-spacing:.15em;color:#b6d0c0">PROCUREMENT INTELLIGENCE</div></div>',
    unsafe_allow_html=True,
)

workspace_raw = pd.DataFrame()
workspace_data_error: str | None = None
if PERSISTENCE_ENABLED and CURRENT_TENANT_DATABASE_URL and CURRENT_TENANT_ID:
    try:
        workspace_raw = cached_workspace_supplier_data(
            CURRENT_TENANT_DATABASE_URL,
            CURRENT_TENANT_ID,
        )
    except Exception as exc:
        workspace_data_error = str(exc)

workspace_data_available = not workspace_raw.empty
if workspace_data_available:
    data_mode = st.sidebar.radio(
        "Supplier data source",
        ["Demo dataset", "Workspace data"],
        index=0,
        key="supplier_data_mode",
        help="Workspace data uses saved procurement records from the authenticated tenant's MySQL database.",
    )
else:
    data_mode = "Demo dataset"
    if PERSISTENCE_ENABLED:
        st.sidebar.caption("Workspace data becomes available after supplier, PO, receipt and inspection records are saved in Data & Reports.")
    if workspace_data_error:
        st.sidebar.warning("Saved workspace data could not be loaded. Check the tenant database connection.")

workspace_mode = data_mode == "Workspace data"
raw = workspace_raw.copy() if workspace_mode else demo_raw.copy()
if workspace_mode:
    scored = calculate_evidence_aware_scores(raw, weights, minimum_evidence_weight=50)
else:
    scored = score_data(raw, weights)

st.sidebar.markdown("**WORKSPACES**")
workspace_routes = {
    "01  Executive Dashboard": ["Executive cockpit"],
    "02  AI Procurement Advisor": ["AI Procurement Advisor", "Document intelligence"],
    "03  Supplier Evaluation": ["Supplier directory", "Supplier 360°", "Smart scorecard", "Supplier comparison"],
    "04  Smart Sourcing": ["Smart sourcing studio", "Perishability planner"],
    "05  Risk Intelligence": ["Risk watchlist", "Predictive risk lab", "Risk intelligence", "Scenario simulator", "Disruption monitor"],
    "06  Sustainable Sourcing": ["Sustainable sourcing"],
    "07  Data & Reports": ["Data quality & imports", "Reports centre"],
}
workspace = st.sidebar.radio(
    "Navigate",
    list(workspace_routes),
    label_visibility="collapsed",
)
views = workspace_routes[workspace]
if len(views) == 1:
    page = views[0]
else:
    page = st.sidebar.selectbox("Choose a view", views, label_visibility="visible")
st.sidebar.divider()
st.sidebar.markdown("**CURRENT DATA**")
if workspace_mode:
    st.sidebar.metric("Supplier/product records", f"{len(raw):,}")
    st.sidebar.caption(f"{raw['category'].nunique()} categories · {raw['supplier_id'].nunique()} suppliers")
    st.sidebar.caption("Source: saved tenant procurement records")
else:
    st.sidebar.metric("Suppliers in demo", f"{len(raw):,}")
    st.sidebar.caption(f"{raw['region'].nunique()} regions · {raw['category'].nunique()} categories")
    st.sidebar.caption("Source: synthetic demonstration data")
st.sidebar.caption(f"Scoring profile: {st.session_state.scenario}")
st.sidebar.divider()
st.sidebar.caption("Workspace data is tenant-specific" if workspace_mode else "Demo data · synthetic supplier master")
st.sidebar.caption("External news and weather remain separate contextual signals")

# Global header and persistent filter context
st.markdown('<div class="eyebrow">PROCUREMENT DECISION SUPPORT / FRESH PRODUCE</div>', unsafe_allow_html=True)
if workspace_mode:
    st.markdown(
        '<div class="prototype-note"><strong>WORKSPACE DATA</strong> &nbsp; Supplier metrics are derived from this customer\'s saved procurement records. Missing financial, ESG, certification and risk evidence remains unassessed.</div>',
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        '<div class="prototype-note"><strong>DEMO ENVIRONMENT</strong> &nbsp; This view uses fictional supplier records and illustrative indicators. Scores are not verified supplier facts or purchasing approval.</div>',
        unsafe_allow_html=True,
    )

with st.expander("Quick guide: how to use Fresh Supply", expanded=page == "Executive cockpit"):
    guide1, guide2, guide3, guide4 = st.columns(4)
    with guide1:
        quick_step("01 · Understand", "Review the dashboard", "See supplier coverage, overall scores and the portfolio risk mix.")
    with guide2:
        quick_step("02 · Set priorities", "Adjust the scorecard", "Choose what matters most. The six weights must add up to 100%.")
    with guide3:
        quick_step("03 · Make a shortlist", "Evaluate and source", "Compare suppliers, set buying requirements and review the shortlist.")
    with guide4:
        quick_step("04 · Check before action", "Review risk, news and evidence", "Check supplier risk, recent disruption headlines, ESG signals and the evidence needed before selection.")
    st.caption(
        "Overall supplier score uses the six configured dimensions. In Workspace data mode, only dimensions supported by observed records contribute; the score displays its evidence coverage. Risk remains separate and is not inferred from transaction history."
    )

REAL_DATA_SUPPORTED_PAGES = {
    "Executive cockpit",
    "Supplier directory",
    "Supplier 360°",
    "Smart scorecard",
    "Supplier comparison",
    "Data quality & imports",
}

if workspace_mode and page not in REAL_DATA_SUPPORTED_PAGES:
    hero(
        "Workspace data · capability pending",
        "This workspace needs additional verified records.",
        "Fresh Supply is currently using this customer's saved purchase, receipt and inspection history. We have not substituted synthetic values for missing commercial, financial, ESG, certification, capacity or risk evidence.",
    )
    st.info(
        "This module is available in Demo dataset mode. To enable it for Workspace data, connect and validate the specific records it needs. "
        "Switch to Demo dataset in the sidebar to explore the illustrative workflow."
    )
    section_header("Available evidence for this workspace")
    st.dataframe(
        real_supplier_view(scored),
        use_container_width=True,
        hide_index=True,
    )
    st.caption(
        "Supported now: actual supplier delivery, accepted/rejected quantity, inspection coverage, historical PO price, and evidence-aware supplier scoring. "
        "Not inferred: financial health, independent ESG, certificate validity, current supplier capacity, cold-chain capability or confirmed disruption exposure."
    )

elif page == "Executive cockpit" and workspace_mode:
    render_real_executive_cockpit(scored)

elif page == "Executive cockpit":
    hero("Start here · executive dashboard", "Understand your supplier portfolio.", "A simple overview of supplier performance, potential exposure and sourcing options.")
    data = filtered_suppliers(scored, "exec")
    avg_score = safe_mean(data, "composite_score")
    high_risk = int((data["risk_level"] == "High").sum()) if len(data) else 0
    medium_risk = int((data["risk_level"] == "Medium").sum()) if len(data) else 0
    strong = int((data["composite_score"] >= 80).sum()) if len(data) else 0
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Suppliers in view", f"{len(data):,}", help="Number of suppliers remaining after the filters above.")
    k2.metric("Average supplier score", f"{avg_score:.1f}" if len(data) else "—", help="Average of the six weighted performance dimensions. Higher is better.")
    k3.metric("High-risk suppliers", f"{high_risk:,}", delta=f"{medium_risk} medium", delta_color="off", help="Risk exposure is measured separately from the supplier score.")
    k4.metric("Strong candidates", f"{strong:,}", help="Number of suppliers with an overall score of 80 or more under the active scorecard.")
    k5.metric("Regions covered", f"{data['region'].nunique()}" if len(data) else "0", help="Number of supplier regions represented after filtering.")
    st.caption("Use the filters to narrow the supplier group. All charts and the table below update to match your selection.")
    st.markdown("")
    left, right = st.columns([1.3, 1])
    with left:
        section_header("Supplier leaders", "Highest-scoring suppliers under the active scorecard.")
        if len(data):
            leaders = data.nsmallest(8, "rank").sort_values("composite_score")
            fig = px.bar(leaders, x="composite_score", y="supplier_name", orientation="h",
                         color="composite_score", color_continuous_scale=["#b9d9c4", "#176b4b"],
                         labels={"composite_score": "Composite score", "supplier_name": "Supplier"})
            fig.update_layout(**PLOT_LAYOUT, height=370, coloraxis_showscale=False,
                              xaxis=dict(range=[0, 100], title="Score / 100"), yaxis_title=None)
            st.plotly_chart(fig, use_container_width=True)
        else:
            render_empty("No suppliers match the current filters.")
    with right:
        section_header("Portfolio by region", "Supplier coverage and average score.")
        if len(data):
            region = data.groupby("region", as_index=False).agg(
                suppliers=("supplier_id", "count"), avg_score=("composite_score", "mean")
            )
            fig = px.bar(region, x="suppliers", y="region", orientation="h", color="avg_score",
                         color_continuous_scale=["#dceee2", "#176b4b"],
                         labels={"suppliers": "Suppliers", "region": "Region", "avg_score": "Avg score"})
            fig.update_layout(**PLOT_LAYOUT, height=370, coloraxis_showscale=False, yaxis_title=None)
            st.plotly_chart(fig, use_container_width=True)
    st.markdown("")
    low, high = st.columns(2)
    with low:
        section_header("Portfolio risk mix")
        if len(data):
            counts = data["risk_level"].value_counts().reindex(["Low", "Medium", "High"], fill_value=0).rename_axis("Risk").reset_index(name="Suppliers")
            fig = px.pie(counts, names="Risk", values="Suppliers", hole=.68,
                         color="Risk", color_discrete_map={"Low": "#4b9b70", "Medium": "#e1ad4e", "High": "#cb685d"})
            fig.update_layout(**PLOT_LAYOUT, height=300, legend=dict(orientation="h", y=-.08))
            st.plotly_chart(fig, use_container_width=True)
    with high:
        section_header("Signals to review")
        if high_risk:
            card_note("High-risk exposure", f"{high_risk} suppliers are classified High in the current portfolio. Review continuity plans and qualification alternatives.", "red")
        else:
            card_note("No high-risk suppliers in this view", "Keep monitoring the portfolio; a low modelled risk score is not a substitute for live due diligence.", "green")
        if len(data) and (data["food_safety_verified"] == 0).any():
            card_note("Food-safety indicator gaps", f"{int((data['food_safety_verified'] == 0).sum())} suppliers have a negative synthetic food-safety indicator.", "amber")
        if len(data) and (data["ethical_labour_verified"] == 0).any():
            card_note("Ethical-labour indicator gaps", f"{int((data['ethical_labour_verified'] == 0).sum())} suppliers have a negative synthetic ethical-labour indicator.", "amber")
    st.markdown("")
    section_header("What this helps a procurement team do", "Fresh Supply turns a large supplier list into a structured set of decisions. The outputs support screening and review; they do not replace quotations or due diligence.")
    value_row_1 = st.columns(3)
    with value_row_1[0]:
        quick_step("01 · Evaluation", "Compare suppliers consistently", "Apply one six-factor scorecard instead of comparing vendors using disconnected spreadsheets and personal judgement.")
    with value_row_1[1]:
        quick_step("02 · Buying fit", "Check commercial practicality", "Screen indicative price, minimum order, monthly capacity and lead time before spending time on supplier discussions.")
    with value_row_1[2]:
        quick_step("03 · Freshness", "Protect the shelf-life window", "Test transit and delay assumptions against the remaining shelf life and the cover your business needs.")
    value_row_2 = st.columns(3)
    with value_row_2[0]:
        quick_step("04 · Continuity", "See where backup options matter", "Identify higher-exposure suppliers and build a review queue for continuity planning.")
    with value_row_2[1]:
        quick_step("05 · Responsibility", "Compare sustainability signals", "See carbon and sustainability trade-offs alongside price, service and quality.")
    with value_row_2[2]:
        quick_step("06 · Governance", "Keep a decision trail", "Export the shortlist criteria, supplier evidence and checks that buyers should complete before an award.")
    with st.expander("Worked example: sourcing tomatoes for a retail distribution centre"):
        st.markdown(
            "1. Open **Smart Sourcing** and choose **Vegetables → Tomatoes**.\n"
            "2. Enter a monthly requirement and apply price, quality, delivery and risk limits.\n"
            "3. Review the eligible suppliers. Compare the top two or three in **Supplier Evaluation**.\n"
            "4. Open **Perishability planner** and enter daily demand, shelf life at dispatch, transit time and required sales cover.\n"
            "5. Export the decision pack. Before selecting a supplier, obtain live quotations and verify capacity, certificates, cold-chain controls and delivery commitments."
        )
        st.caption("The worked example uses fictional supplier data and buyer-entered assumptions. It demonstrates the process, not a real purchase recommendation.")
    section_header("Top suppliers at a glance", "Use this as a starting shortlist, then check commercial fit and the complete supplier profile.")
    if len(data):
        display_table(supplier_view(data.nsmallest(10, "rank")), 430)
        export_controls(data, "fresh_supply_executive_portfolio.xlsx")

elif page == "AI Procurement Advisor":
    hero(
        "AI decision support",
        "Ask better sourcing questions.",
        "A procurement copilot grounded in the current supplier dataset, scoring weights and risk indicators. It explains trade-offs; it does not replace due diligence.",
    )
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    providers = []
    if gemini_key:
        providers.append("Gemini")
    if openai_key:
        providers.append("OpenAI")

    top_a, top_b = st.columns([2, 1])
    with top_a:
        st.markdown("**What would you like to decide?**")
        st.caption("Ask a question in everyday language. The advisor uses the current demonstration data to explain supplier options, compare trade-offs or flag risks.")
        st.caption("Try: Which tomato suppliers can meet a 30-tonne monthly requirement? What trade-offs should I discuss with the top three? What should I verify before issuing an RFQ?")
    with top_b:
        if providers:
            provider = st.selectbox("AI provider", providers, index=0)
        else:
            provider = "Gemini"
            st.info("AI is not connected yet. Add GEMINI_API_KEY in the hosting app's Secrets settings (or Codespaces secrets when running in Codespaces), then restart the app.")

    sample_cols = st.columns(3)
    prompts = [
        "Show me three tomato suppliers that could fit a 30-tonne monthly requirement. Explain the trade-offs.",
        "What does Fresh Supply help a procurement team decide, and what should the buyer do next?",
        "Which suppliers deserve a continuity review, and what evidence should I request?",
    ]
    for col, prompt_text in zip(sample_cols, prompts):
        if col.button(prompt_text, use_container_width=True):
            st.session_state["advisor_prompt"] = prompt_text

    if "advisor_history" not in st.session_state:
        st.session_state.advisor_history = []
    for message in st.session_state.advisor_history:
        with st.chat_message(message["role"], avatar="🌿" if message["role"] == "assistant" else "🧑"):
            st.markdown(message["content"])

    if not providers:
        st.markdown("")
        card_note(
            "Secure setup required",
            "Configure GEMINI_API_KEY as a Codespaces secret. An OpenAI secret is optional. Never paste either key into this chat, application code or a Git commit.",
            "amber",
        )
        st.markdown("[Open GitHub Codespaces secret settings](https://github.com/settings/codespaces)")
    else:
        pending_prompt = st.session_state.pop("advisor_prompt", None)
        user_prompt = st.chat_input("Ask Fresh Supply's Procurement Advisor…")
        if pending_prompt and not user_prompt:
            user_prompt = pending_prompt
        if user_prompt:
            st.session_state.advisor_history.append({"role": "user", "content": user_prompt})
            with st.chat_message("user", avatar="🧑"):
                st.markdown(user_prompt)
            try:
                evidence = build_supplier_context(scored, weights, st.session_state.scenario, user_prompt)
                with st.chat_message("assistant", avatar="🌿"):
                    with st.spinner(f"Analysing supplier evidence with {provider}…"):
                        answer = ask_procurement_advisor(
                            question=user_prompt,
                            context=evidence,
                            history=st.session_state.advisor_history[:-1],
                            provider=provider,
                            tool_data=scored if provider == "Gemini" else None,
                        )
                    st.markdown(answer)
                st.session_state.advisor_history.append({"role": "assistant", "content": answer})
            except Exception as exc:
                message = str(exc)
                if "API_KEY" in message:
                    message = "The selected provider's API key is not available. Check the Codespaces secret name and restart the Codespace."
                st.error(f"Advisor could not complete this request: {message}")
                st.session_state.advisor_history.pop()
    st.caption(
        "Privacy and integrity: Gemini requests use store=False. Only the compact supplier evidence needed for the question and recent chat turns are sent to the selected provider. The underlying dataset is synthetic; do not upload confidential supplier data without approval."
    )

elif page == "Smart sourcing studio":
    hero(
        "Guided procurement workflow",
        "Build an explainable supplier shortlist.",
        "Set buyer requirements, apply transparent eligibility gates, compare eligible suppliers and prepare a human-review award pack.",
    )
    st.subheader("Step 1 · Tell us what you are buying")
    st.caption("Start with the product. Then add the buying limits that matter to your order. Optional checks can be left off.")
    buy1, buy2, buy3 = st.columns(3)
    category = buy1.selectbox("Product category", CATEGORIES, key="studio_category")
    products = sorted(raw.loc[raw["category"] == category, "product"].dropna().unique().tolist())
    product_choice = buy2.selectbox("Product / SKU group", ["All products"] + products, key="studio_product")
    top_n = buy3.slider("Shortlist size", 1, 10, 5, key="studio_count")

    guard1, guard2, guard3 = st.columns(3)
    risk_ceiling = guard1.slider(
        "Highest acceptable risk", 0, 100, 60, key="studio_risk",
        help="Lower is safer. The risk score is separate from the overall supplier performance score.",
    )
    min_quality = guard2.slider(
        "Minimum quality rating", 0, 100, 70, key="studio_quality",
        help="Suppliers below this quality score are excluded.",
    )
    min_delivery = guard3.slider(
        "Minimum delivery rating", 0, 100, 70, key="studio_delivery",
        help="Suppliers below this delivery score are excluded.",
    )

    product_scope = raw[(raw["category"] == category)]
    if product_choice != "All products":
        product_scope = product_scope[product_scope["product"] == product_choice]
    typical_price = float(product_scope["estimated_unit_price_usd_per_kg"].median()) if len(product_scope) else 1.0
    indicative_price_ceiling = max(0.05, round(typical_price * 1.25, 2))

    with st.expander("Optional buying constraints: price, volume and cold chain", expanded=True):
        st.caption("These filters help check whether a supplier looks commercially and operationally suitable. All values are synthetic estimates.")
        opt1, opt2, opt3 = st.columns(3)
        use_volume_check = opt1.checkbox("Check monthly volume and minimum order", value=False, key="studio_use_volume")
        required_volume = opt1.number_input(
            "Required monthly volume (tonnes)", min_value=0.5, value=20.0, step=0.5,
            disabled=not use_volume_check, key="studio_volume",
            help="A supplier must have enough monthly capacity and a minimum order no larger than your requirement.",
        )
        if product_choice == "All products":
            st.caption("Choose one exact product to apply a fair per-kg price ceiling. Different products have different price ranges.")
        use_price_check = opt2.checkbox(
            "Apply indicative price ceiling", value=False, key="studio_use_price",
            disabled=product_choice == "All products",
        )
        max_price = opt2.number_input(
            "Maximum indicative price (USD/kg)", min_value=0.05, value=indicative_price_ceiling,
            step=0.05, disabled=not use_price_check, key="studio_max_price",
            help="Screens the synthetic reference price only. Always obtain a current supplier quotation.",
        )
        use_cold_chain_check = opt3.checkbox("Apply cold-chain minimum", value=False, key="studio_use_cold")
        min_cold_chain = opt3.slider(
            "Minimum cold-chain indicator", 0, 100, 65, key="studio_cold_min",
            disabled=not use_cold_chain_check,
            help="A screening indicator, not an audit or temperature-log verification.",
        )
        require_food = st.checkbox("Require positive food-safety indicator", value=False, key="studio_food")
        require_ethics = st.checkbox("Require positive ethical-labour indicator", value=False, key="studio_ethics")

    st.subheader("Step 2 · Review suppliers that meet your requirements")
    shortlist, criteria = recommend_suppliers(
        scored,
        category=category,
        product=None if product_choice == "All products" else product_choice,
        risk_ceiling=risk_ceiling,
        min_quality=min_quality,
        min_delivery=min_delivery,
        require_food_safety=require_food,
        require_ethical_labour=require_ethics,
        top_n=top_n,
        required_monthly_volume_tonnes=required_volume if use_volume_check else None,
        max_unit_price_usd_per_kg=max_price if use_price_check and product_choice != "All products" else None,
        min_cold_chain_score=min_cold_chain if use_cold_chain_check else None,
    )
    eligible_count = criteria["eligible_count"]
    metric_cols = st.columns(3)
    metric_cols[0].metric("Suppliers available", criteria["category_count_before_gates"], help="Suppliers in the selected product category before applying your requirements.")
    metric_cols[1].metric("Meet your requirements", eligible_count, help="Suppliers that passed every eligibility rule.")
    metric_cols[2].metric("On the shortlist", len(shortlist), help="Top eligible suppliers ranked using the active scorecard.")
    st.caption("The shortlist uses your active six-dimension scorecard, then lower modelled risk as a tie-breaker. Eligibility gates are visible above.")
    if shortlist.empty:
        st.warning("No suppliers meet all selected requirements. Relax one or more gates or review the source data.")
    else:
        shown_cols = [
            "shortlist_position", "supplier_id", "supplier_name", "country",
            "composite_score", "quality_score", "delivery_score",
            "estimated_unit_price_usd_per_kg", "minimum_order_tonnes",
            "monthly_capacity_tonnes", "lead_time_days", "cold_chain_score",
            "risk_score", "risk_level", "selection_notes",
        ]
        st.dataframe(
            shortlist[shown_cols],
            use_container_width=True,
            hide_index=True,
            column_config={
                "composite_score": st.column_config.ProgressColumn("Overall score", min_value=0, max_value=100, format="%.1f"),
                "risk_score": st.column_config.ProgressColumn("Risk exposure", min_value=0, max_value=100, format="%.1f"),
                "estimated_unit_price_usd_per_kg": st.column_config.NumberColumn("Indicative USD/kg", format="$%.2f"),
                "monthly_capacity_tonnes": st.column_config.NumberColumn("Capacity t/month", format="%.1f"),
                "minimum_order_tonnes": st.column_config.NumberColumn("Minimum order t", format="%.1f"),
                "lead_time_days": st.column_config.NumberColumn("Lead time days", format="%d"),
                "cold_chain_score": st.column_config.NumberColumn("Cold-chain /100", format="%.1f"),
            },
        )
        card_note(
            "How to use this shortlist",
            "Treat these as candidates for an RFQ, not approved suppliers. Request current written prices and availability, validate the minimum order and monthly capacity, verify certificates and cold-chain controls, then compare landed cost and service commitments.",
            "blue",
        )
        selected_ids = st.multiselect(
            "Select suppliers for the decision pack",
            options=shortlist["supplier_id"].astype(str).tolist(),
            default=shortlist.head(min(3, len(shortlist)))["supplier_id"].astype(str).tolist(),
            format_func=lambda sid: f"{sid} · {shortlist.loc[shortlist['supplier_id'].astype(str) == sid, 'supplier_name'].iloc[0]}",
            key="studio_award_selection",
        )
        chosen = shortlist[shortlist["supplier_id"].astype(str).isin(selected_ids)].copy()
        award_pack = build_award_pack(chosen, criteria)
        if chosen.empty:
            st.info("Select at least one supplier to prepare a decision pack.")
        else:
            st.markdown("### Decision pack")
            recommended_names = ", ".join(award_pack["recommended_supplier_names"]) or "None"
            card_note(
                "Recommended for human review",
                f"{recommended_names}. This is a shortlist recommendation only. No supplier is approved or awarded.",
                "green",
            )
            st.download_button(
                "Download decision pack (JSON)",
                data=json.dumps(award_pack, indent=2, default=str).encode("utf-8"),
                file_name="fresh_supply_supplier_decision_pack.json",
                mime="application/json",
            )
            st.markdown("**Your next actions before an award**")
            st.markdown(
                "1. Send the same RFQ and specification to the shortlisted suppliers.\n"
                "2. Confirm current price, volume availability, minimum order and delivery dates.\n"
                "3. Verify certificates, traceability, cold-chain arrangements and product samples.\n"
                "4. Compare total landed cost and document the final approval under your procurement policy."
            )
            with st.expander("Full due-diligence checklist"):
                st.dataframe(pd.DataFrame({"Required human checks": award_pack["required_human_checks"]}), use_container_width=True, hide_index=True)
            provider_options = (["Gemini"] if os.getenv("GEMINI_API_KEY") else []) + (["OpenAI"] if os.getenv("OPENAI_API_KEY") else [])
            if provider_options and st.button("Ask AI to explain this shortlist", type="primary"):
                context = build_supplier_context(scored, weights, st.session_state.scenario, f"{category} {product_choice}")
                context = json.dumps({"supplier_evidence": json.loads(context), "decision_pack": award_pack}, default=str)
                with st.spinner("Preparing an evidence-based sourcing rationale…"):
                    answer = ask_procurement_advisor(
                        "Explain this shortlist, compare the selected suppliers' strengths and trade-offs, and give a practical due-diligence checklist. Do not invent capacity, prices or live facts.",
                        context,
                        [],
                        provider_options[0],
                        tool_data=scored if provider_options[0] == "Gemini" else None,
                    )
                st.markdown("### AI sourcing rationale")
                st.markdown(answer)
            elif not provider_options:
                st.caption("Configure GEMINI_API_KEY or OPENAI_API_KEY to generate an AI explanation. The shortlist itself works without an API key.")

elif page == "Perishability planner":
    hero(
        "Freshness & service planning",
        "Protect shelf life before placing an order.",
        "Combine buyer-provided demand, shelf-life and transit assumptions with the synthetic supplier delivery indicators to compare freshness buffers.",
    )
    st.subheader("Step 1 · Enter your planning assumptions")
    st.caption("Use your own demand, shelf-life and transit estimates. The supplier delay input comes from the fictional demonstration dataset.")
    p1, p2 = st.columns(2)
    with p1:
        category = st.selectbox("Product category", CATEGORIES, key="fresh_category")
        products = sorted(raw.loc[raw["category"] == category, "product"].dropna().unique().tolist())
        product = st.selectbox("Product", products, key="fresh_product")
        demand = st.number_input("Expected daily demand (units)", min_value=1.0, value=500.0, step=50.0)
    with p2:
        shelf = st.number_input("Remaining shelf life at dispatch (days)", min_value=1.0, value=10.0, step=0.5)
        transit = st.number_input("Planned transit time (days)", min_value=0.0, value=2.0, step=0.5)
        cover = st.number_input("Required sales cover after receipt (days)", min_value=1.0, value=5.0, step=0.5)
        cold_chain_penalty = st.number_input(
            "Maximum cold-chain quality-loss allowance (days)",
            min_value=0.0, max_value=5.0, value=1.5, step=0.25,
            help="Buyer-controlled sensitivity allowance. A weak synthetic cold-chain indicator receives a larger deduction.",
        )
    results = assess_perishability(
        scored, category, product, demand, shelf, transit, cover,
        cold_chain_penalty_max_days=cold_chain_penalty,
    )
    st.markdown("")
    if results.empty:
        st.warning("No suppliers found for this product.")
    else:
        viable = int(results["freshness_status"].eq("Viable").sum())
        tight = int(results["freshness_status"].eq("Tight").sum())
        infeasible = int(results["freshness_status"].eq("Infeasible").sum())
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Suppliers assessed", len(results))
        k2.metric("Viable freshness buffer", viable)
        k3.metric("Tight buffer", tight)
        k4.metric("Insufficient buffer", infeasible)
        st.caption("Expected arrival = buyer transit assumption + synthetic supplier delay. The remaining-life estimate also applies the buyer's cold-chain allowance in proportion to the synthetic cold-chain indicator. This is a sensitivity scenario, not a measured shelf-life or spoilage prediction.")
        card_note(
            "How to act on the freshness result",
            "Prioritise suppliers marked Viable for an RFQ. Treat Tight suppliers as alternatives that need an earlier dispatch or a revised stock-cover plan. Do not rely on an Infeasible result without changing the transit, shelf-life or cover assumptions. Confirm actual shelf life and temperature records with the supplier.",
            "blue",
        )
        chart = px.bar(
            results.sort_values("freshness_buffer_days"),
            x="freshness_buffer_days",
            y="supplier_name",
            orientation="h",
            color="freshness_status",
            color_discrete_map={"Viable": "#4b9b70", "Tight": "#e1ad4e", "Infeasible": "#cb685d"},
            labels={"freshness_buffer_days": "Freshness buffer after target cover (days)", "supplier_name": "Supplier"},
        )
        chart.update_layout(**PLOT_LAYOUT, height=430, yaxis_title=None, legend=dict(orientation="h", y=-.12))
        st.plotly_chart(chart, use_container_width=True)
        view_cols = [
            "supplier_id", "supplier_name", "country", "composite_score", "risk_level",
            "on_time_delivery_pct", "avg_delay_days", "expected_arrival_days",
            "cold_chain_score", "cold_chain_penalty_days",
            "remaining_shelf_life_at_receipt_days", "freshness_buffer_days",
            "estimated_cover_units", "cover_gap_units", "freshness_status",
            "planning_priority_score",
        ]
        st.dataframe(results[view_cols], use_container_width=True, hide_index=True)
        st.download_button(
            "Download freshness assessment",
            data=results[view_cols].to_csv(index=False).encode("utf-8"),
            file_name="fresh_supply_perishability_assessment.csv",
            mime="text/csv",
        )
        st.info("Planning inputs are user assumptions. Supplier delay and on-time indicators are synthetic. Validate actual shelf life, temperature logs, transit plans and receiving conditions before procurement.")

elif page == "Risk watchlist":
    hero(
        "Operational controls",
        "Turn risk indicators into a review queue.",
        "A transparent, rule-based early-warning watchlist using the available supplier risk and service indicators. It is not a trained predictive model or a live external risk feed.",
    )
    st.subheader("Choose what should trigger a review")
    st.caption("A supplier is flagged when one or more of the selected rules are breached. These are transparent rules, not AI predictions.")
    r1, r2, r3 = st.columns(3)
    risk_limit = r1.slider("Flag risk score above", 0, 100, 40, key="watch_risk", help="Higher values mean greater modelled exposure.")
    min_otif = r2.slider("Flag on-time performance below (%)", 50, 100, 80, key="watch_otif", help="Suppliers below this on-time indicator are flagged.")
    delay_limit = r3.slider("Flag average delay above (days)", 0.0, 5.0, 2.0, 0.25, key="watch_delay", help="Suppliers with a higher average delay are flagged.")
    watch = build_risk_watchlist(scored, risk_limit, min_otif, delay_limit)
    w1, w2, w3 = st.columns(3)
    w1.metric("Suppliers flagged", len(watch))
    w2.metric("High-priority reviews", int(watch["severity"].eq("High").sum()) if len(watch) else 0)
    w3.metric("Medium-priority reviews", int(watch["severity"].eq("Medium").sum()) if len(watch) else 0)
    if watch.empty:
        st.success("No suppliers meet the current watchlist rules.")
    else:
        st.dataframe(watch, use_container_width=True, hide_index=True)
        card_note(
            "What to do with this queue",
            "Start with High-priority reviews. Ask the supplier for current service evidence, open corrective actions for delivery or compliance gaps, and document a qualified backup source where continuity matters. A flag is a prompt to investigate, not proof of a supplier failure.",
            "blue",
        )
        st.download_button(
            "Download risk review queue",
            data=watch.to_csv(index=False).encode("utf-8"),
            file_name="fresh_supply_risk_watchlist.csv",
            mime="text/csv",
        )
        providers = (["Gemini"] if os.getenv("GEMINI_API_KEY") else []) + (["OpenAI"] if os.getenv("OPENAI_API_KEY") else [])
        if providers and st.button("Generate AI mitigation action plan", type="primary"):
            context = json.dumps({
                "data_notice": "All underlying supplier data is synthetic.",
                "watchlist_rules": {"risk_threshold": risk_limit, "minimum_on_time_pct": min_otif, "maximum_average_delay_days": delay_limit},
                "watchlist": watch.head(25).to_dict(orient="records"),
            }, default=str)
            with st.spinner("Drafting risk mitigation actions…"):
                answer = ask_procurement_advisor(
                    "Create a prioritised mitigation action plan for this watchlist. For each flag, explain the evidence, propose practical checks or mitigations, assign an appropriate owner role and urgency. Do not claim a disruption is occurring.",
                    context,
                    [],
                    providers[0],
                    tool_data=scored if providers[0] == "Gemini" else None,
                )
            st.markdown("### AI mitigation plan")
            st.markdown(answer)
        elif not providers:
            st.caption("Add an AI API key to generate a mitigation plan. The rule-based watchlist works without AI.")


elif page == "Disruption monitor":
    hero(
        "External news and weather signals",
        "Connect disruption signals to supplier exposure.",
        "Monitor logistics, trade, climate and agricultural headlines, check short-range weather forecasts for supplier countries, and maintain an in-app review queue.",
    )
    controls_a, controls_b = st.columns(2)
    topic = controls_a.selectbox(
        "What should we monitor?",
        ["All signals", "Logistics", "Trade & geopolitical", "Weather & climate", "Agriculture & food"],
        key="disruption_topic",
    )
    time_window = controls_b.selectbox(
        "How recent?",
        ["24h", "3d", "7d", "14d"], index=2, key="disruption_time_window",
        format_func=lambda value: {"24h": "Last 24 hours", "3d": "Last 3 days", "7d": "Last 7 days", "14d": "Last 14 days"}[value],
    )
    country_options = sorted(raw["country"].dropna().astype(str).unique().tolist())
    default_weather_countries = (
        raw.groupby("country")["risk_score"].mean().sort_values(ascending=False).head(8).index.tolist()
    )
    weather_countries = st.multiselect(
        "Weather forecast for supplier countries",
        country_options,
        default=default_weather_countries,
        key="weather_countries",
        help="The dataset records supplier countries, not farm or port coordinates. Forecasts use representative capital/major-city grid points.",
    )
    refresh_col, source_col = st.columns([1, 3])
    if refresh_col.button("Refresh news and weather", type="primary", use_container_width=True):
        cached_disruption_articles.clear()
        cached_weather_signals.clear()
        st.rerun()
    source_col.caption(
        "News: GDELT Project · Weather: Open-Meteo · Cached for 15 minutes. "
        "Forecasts are country-level proxies, not exact supplier-site or route observations."
    )

    articles = pd.DataFrame()
    matched_articles = pd.DataFrame()
    weather = pd.DataFrame()
    try:
        with st.spinner("Checking current news signals…"):
            articles = cached_disruption_articles(topic, time_window)
        matched_articles = match_disruptions_to_suppliers(articles, raw)
    except Exception as exc:
        st.warning(f"News service unavailable: {exc}")
    if weather_countries:
        try:
            with st.spinner("Loading short-range weather forecasts…"):
                weather = cached_weather_signals(tuple(weather_countries))
        except Exception as exc:
            st.warning(f"Weather service unavailable: {exc}")

    if not articles.empty:
        potentially_relevant = int(matched_articles["matched_supplier_count"].gt(0).sum())
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Headlines found", len(articles))
        k2.metric("Potential supplier matches", potentially_relevant)
        k3.metric("High-attention headlines", int(articles["attention"].eq("High attention").sum()))
        k4.metric("Watch headlines", int(articles["attention"].eq("Watch").sum()))
        st.caption(
            "Supplier matching uses country or region names explicitly found in the headline, with optional produce-category filtering. "
            "Publisher-country metadata is not treated as event location."
        )
        article_view = matched_articles.rename(columns={
            "attention": "Attention", "topic": "Signal type", "title": "Headline",
            "domain": "Publisher", "seendate": "Seen by GDELT (UTC)",
            "matched_supplier_count": "Potential suppliers",
            "matched_supplier_names": "Matched supplier names",
            "matched_countries": "Country named", "matched_regions": "Region named",
            "match_basis": "Match basis", "url": "Article",
        })
        st.dataframe(
            article_view[[
                "Attention", "Signal type", "Headline", "Publisher", "Seen by GDELT (UTC)",
                "Country named", "Region named", "Potential suppliers", "Matched supplier names",
                "Match basis", "Article",
            ]],
            use_container_width=True, hide_index=True, height=420,
            column_config={"Article": st.column_config.LinkColumn("Article", display_text="Open article")},
        )
    else:
        st.info("No news headlines were returned for this topic and period, or the news feed is currently unavailable.")

    section_header("Supplier-country weather outlook", "Three-day forecast indicators for selected countries.")
    if not weather.empty:
        weather_view = weather.rename(columns={
            "country": "Supplier country",
            "representative_location": "Forecast point",
            "forecast_date": "Peak forecast date",
            "attention": "Attention",
            "precipitation_mm": "Max daily precipitation (mm)",
            "precipitation_probability_pct": "Precipitation probability (%)",
            "wind_speed_max_kmh": "Max wind (km/h)",
            "current_temperature_c": "Current temperature (°C)",
            "supplier_count": "Suppliers in country",
            "supplier_names": "Supplier examples",
        })
        st.dataframe(
            weather_view[[
                "Attention", "Supplier country", "Forecast point", "Peak forecast date",
                "Max daily precipitation (mm)", "Precipitation probability (%)",
                "Max wind (km/h)", "Current temperature (°C)", "Suppliers in country",
            ]],
            use_container_width=True, hide_index=True,
        )
        st.caption("Forecast thresholds classify weather exposure for review. They are not official meteorological warnings or evidence of supplier damage.")
    elif weather_countries:
        st.info("No forecast records were returned. Try refreshing or selecting fewer countries.")

    section_header("In-app disruption review queue", "Supplier-linked signals that need a human check.")
    alerts = build_alert_register(matched_articles, weather)
    if "alert_statuses" not in st.session_state:
        st.session_state.alert_statuses = {}
    if alerts.empty:
        st.info("No current supplier-linked news or weather signals met the review rules.")
    else:
        alerts["Status"] = alerts["alert_id"].map(st.session_state.alert_statuses).fillna("Open")
        open_count = int(alerts["Status"].eq("Open").sum())
        acknowledged_count = int(alerts["Status"].eq("Acknowledged").sum())
        aa, bb, cc = st.columns(3)
        aa.metric("Open review signals", open_count)
        bb.metric("Acknowledged", acknowledged_count)
        cc.metric("Potential supplier records", int(alerts["potential_supplier_count"].sum()))
        only_open = st.checkbox("Show open signals only", value=False, key="alerts_open_only")
        queue = alerts[alerts["Status"].eq("Open")] if only_open else alerts
        display_alerts = queue.rename(columns={
            "alert_type": "Signal type", "attention": "Attention",
            "signal": "Signal", "country_or_region": "Country / region",
            "potential_supplier_count": "Potential suppliers",
            "potential_supplier_names": "Potential supplier names",
            "evidence_basis": "Matching evidence", "observed_at": "Forecast / observed date",
            "source": "Source", "url": "Source link",
        })
        st.dataframe(
            display_alerts[[
                "Signal type", "Attention", "Signal", "Country / region",
                "Potential suppliers", "Potential supplier names",
                "Matching evidence", "Forecast / observed date", "Source", "Source link", "Status",
            ]],
            use_container_width=True, hide_index=True, height=390,
            column_config={"Source link": st.column_config.LinkColumn("Source link", display_text="Open source")},
        )
        alert_options = {
            row["alert_id"]: f"{row['attention']} · {row['alert_type']} · {row['country_or_region']} · {row['signal'][:75]}"
            for _, row in alerts.iterrows()
        }
        selected_alert_id = st.selectbox(
            "Update review status",
            list(alert_options),
            format_func=lambda value: alert_options[value],
            key="selected_disruption_alert",
        )
        action_a, action_b = st.columns(2)
        if action_a.button("Acknowledge selected signal", use_container_width=True):
            st.session_state.alert_statuses[selected_alert_id] = "Acknowledged"
            st.rerun()
        if action_b.button("Reopen selected signal", use_container_width=True):
            st.session_state.alert_statuses[selected_alert_id] = "Open"
            st.rerun()
        st.caption("Alert status is stored in the current Streamlit session only. It is not a persistent ticketing or notification system.")
        st.download_button(
            "Download disruption review queue",
            data=alerts.to_csv(index=False).encode("utf-8"),
            file_name="fresh_supply_supplier_linked_disruption_alerts.csv",
            mime="text/csv",
        )

    card_note(
        "What the matching means",
        "A news match means the headline names a supplier country or region. A weather match means the country's representative forecast point shows conditions above the prototype's review thresholds. Neither proves that a supplier, farm, port or shipment is affected. Open the source and request confirmation from the supplier.",
        "blue",
    )
    st.caption(
        "Sources: [GDELT Project](https://www.gdeltproject.org/) and [Open-Meteo](https://open-meteo.com/). "
        "Forecast data use representative country points because exact supplier coordinates are not part of the synthetic dataset."
    )

elif page == "Document intelligence":
    hero(
        "Supplier document review",
        "Extract evidence from supplier documents.",
        "Review quotations, certificates and contracts by extracting text locally and asking AI to summarise claims, gaps and questions for procurement review.",
    )
    st.warning("Only upload documents you are authorised to process. Extracted text will be sent to the selected AI provider only after you explicitly confirm below. Do not upload confidential personal data or commercially sensitive documents without approval.")
    upload = st.file_uploader("Upload supplier document", type=["pdf", "docx", "txt", "md", "csv"], key="supplier_doc")
    if upload:
        try:
            extracted, metadata = extract_document_text(upload.name, upload.getvalue())
            st.success(f"Extracted {metadata['characters_extracted']:,} characters from {upload.name}.")
            st.caption(f"Format: {metadata['file_type']} · Size: {metadata['file_size_bytes']:,} bytes · Text truncated: {'Yes' if metadata['truncated'] else 'No'}")
            with st.expander("Preview extracted document text", expanded=True):
                st.text(extracted[:6000])
                if len(extracted) > 6000:
                    st.caption("Preview limited to the first 6,000 characters. The AI context is limited to 18,000 characters.")
            provider_options = (["Gemini"] if os.getenv("GEMINI_API_KEY") else []) + (["OpenAI"] if os.getenv("OPENAI_API_KEY") else [])
            if not provider_options:
                st.info("Configure GEMINI_API_KEY or OPENAI_API_KEY in Codespaces secrets to enable document analysis.")
            permitted = st.checkbox("I confirm I am authorised to send this extracted text to the selected AI provider.", key="doc_consent")
            if permitted and provider_options and st.button("Analyse supplier document with AI", type="primary"):
                doc_context = build_document_context(upload.name, extracted, metadata)
                question = (
                    "Review the uploaded supplier document. Extract: (1) supplier identity and document type, "
                    "(2) key commercial, delivery, quality, certification and validity claims found in the text, "
                    "(3) missing information, ambiguous terms and potential inconsistencies, "
                    "(4) questions procurement should ask, and (5) a checklist before relying on this document. "
                    "Do not state that a certificate, claim or clause is legally valid or independently verified. "
                    "Cite short phrases or section headings from the supplied text where possible."
                )
                with st.spinner("Reviewing extracted document text…"):
                    answer = ask_procurement_advisor(
                        question,
                        doc_context,
                        [],
                        provider_options[0],
                        tool_data=scored if provider_options[0] == "Gemini" else None,
                    )
                st.markdown("### AI document review")
                st.markdown(answer)
        except Exception as exc:
            st.error(f"Document could not be processed: {exc}")
    else:
        st.caption("Supported formats: searchable PDF, DOCX, TXT, Markdown and CSV. Scanned image-only PDFs require OCR and are not processed by this prototype.")

elif page == "Supplier 360°" and workspace_mode:
    hero(
        "Supplier intelligence",
        "Review supplier performance backed by transactions.",
        "This profile shows actual PO, receipt and inspection evidence. Missing dimensions are deliberately left unassessed.",
    )
    options = scored["supplier_product_key"].tolist()
    selected_key = st.selectbox(
        "Select supplier and product",
        options,
        format_func=lambda key: (
            f"{scored.loc[scored['supplier_product_key'].eq(key), 'supplier_name'].iloc[0]} · "
            f"{scored.loc[scored['supplier_product_key'].eq(key), 'product'].iloc[0]} · "
            f"{scored.loc[scored['supplier_product_key'].eq(key), 'category'].iloc[0]}"
        ),
        key="real_supplier_360_key",
    )
    row = scored.loc[scored["supplier_product_key"].eq(selected_key)].iloc[0]
    render_real_supplier_profile(row)
    with st.expander("Full supplier/product evidence record"):
        st.json(row.to_dict())

elif page == "Supplier 360°":
    hero("Supplier intelligence", "Understand the supplier behind the score.", "Explore performance, operational indicators and modelled risk in one structured profile.")
    names = scored.sort_values("supplier_name")["supplier_name"].tolist()
    choice = st.selectbox("Select supplier", names, index=0 if names else None)
    if choice:
        row = scored.loc[scored["supplier_name"] == choice].iloc[0]
        render_supplier_profile(row, weights)
        with st.expander("Full supplier record"):
            st.json(row.to_dict())

elif page == "Supplier directory" and workspace_mode:
    hero(
        "Supplier directory",
        "Find suppliers using actual procurement history.",
        "Search customer supplier/product records and filter by product category, recorded location and evidence coverage.",
    )
    data = filtered_real_suppliers(scored, "directory")
    c1, c2 = st.columns([2, 1])
    query = c1.text_input(
        "Search suppliers",
        placeholder="Supplier, product, country, district or supplier ID",
        key="real_supplier_directory_search",
    )
    min_score = c2.slider(
        "Minimum evidence-aware score", 0, 100, 0,
        key="real_supplier_directory_min_score",
    )
    include_unranked = st.checkbox(
        "Include records with insufficient evidence",
        value=True,
        key="real_supplier_directory_unranked",
    )
    if query:
        mask = data.astype(str).apply(
            lambda column: column.str.contains(query, case=False, na=False)
        ).any(axis=1)
        data = data[mask]
    if include_unranked:
        data = data[data["composite_score"].isna() | data["composite_score"].ge(min_score)]
    else:
        data = data[data["composite_score"].notna() & data["composite_score"].ge(min_score)]
    st.markdown(f"**{len(data):,} supplier/product records found**")
    st.dataframe(real_supplier_view(data.sort_values(["rank", "supplier_name"], na_position="last")), use_container_width=True, height=520, hide_index=True)
    st.download_button(
        "Download real supplier directory",
        data=data.to_csv(index=False).encode("utf-8"),
        file_name="fresh_supply_real_supplier_directory.csv",
        mime="text/csv",
    )

elif page == "Supplier directory":
    hero("Supplier directory", "Find and filter suppliers.", "Search the demonstration supplier list, narrow it by category and region, and open a supplier profile to understand its strengths and potential concerns.")
    data = filtered_suppliers(scored, "directory")
    c1, c2 = st.columns([2, 1])
    query = c1.text_input("Search suppliers", placeholder="Try a supplier name, country, product or ID", help="Searches the supplier fields shown in the directory.")
    min_score = c2.slider("Minimum overall score", 0, 100, 0, help="Show suppliers with at least this weighted performance score.")
    if query:
        mask = data.astype(str).apply(lambda col: col.str.contains(query, case=False, na=False)).any(axis=1)
        data = data[mask]
    data = data[data["composite_score"] >= min_score]
    st.markdown(f"**{len(data):,} suppliers found**")
    display_table(supplier_view(data.sort_values("rank")), 520)
    export_controls(data, "fresh_supply_supplier_directory.xlsx")

elif page == "Smart scorecard" and workspace_mode:
    hero(
        "Evidence-aware supplier scorecard",
        "Set priorities without inventing missing supplier information.",
        "The six configured dimensions are retained. Only observed dimensions contribute to each supplier's score, and every score shows its evidence coverage.",
    )
    presets: dict[str, dict[str, int]] = {
        "Balanced": DEFAULT_WEIGHTS,
        "Quality first": {"quality_score": 35, "delivery_score": 25, "financial_stability": 10, "price_competitiveness": 5, "sustainability_score": 10, "certification_score": 15},
        "Cost optimised": {"quality_score": 15, "delivery_score": 20, "financial_stability": 10, "price_competitiveness": 35, "sustainability_score": 10, "certification_score": 10},
        "Sustainability first": {"quality_score": 20, "delivery_score": 15, "financial_stability": 10, "price_competitiveness": 5, "sustainability_score": 35, "certification_score": 15},
    }
    with st.expander("How evidence-aware scoring works"):
        st.write("A dimension contributes only when the tenant has a validated value for that supplier/product. Missing data is excluded from the denominator, not treated as zero.")
        st.write("A record is ranked only when at least 50% of the configured scorecard weight is supported by evidence. Lower-coverage records remain visible but unranked.")
        st.write("Relative price competitiveness is computed only against suppliers with the same product, currency and unit. It is based on historical weighted PO price, not a live quote.")
    preset_cols = st.columns(4)
    for col, name in zip(preset_cols, presets):
        if col.button(name, use_container_width=True, type="primary" if st.session_state.scenario == name else "secondary", key=f"real_preset_{name}"):
            st.session_state.weights = presets[name].copy()
            for key, value in presets[name].items():
                st.session_state[f"weight_{key}"] = value
            st.session_state.scenario = name
            st.rerun()
    st.caption(f"Active profile: **{st.session_state.scenario}** · 50% minimum evidence coverage.")
    left, right = st.columns(2)
    edited: dict[str, int] = {}
    for i, (key, label) in enumerate(DIMENSION_LABELS.items()):
        target = left if i < 3 else right
        with target:
            edited[key] = st.slider(label, 0, 60, int(st.session_state.weights[key]), 1, key=f"real_weight_{key}")
    total = sum(edited.values())
    a, b = st.columns([1, 3])
    a.metric("Weight total", f"{total}%")
    b.progress(min(total / 100, 1.0))
    if total == 100:
        st.session_state.weights = edited
        if st.session_state.scenario != "Custom" and edited != presets.get(st.session_state.scenario):
            st.session_state.scenario = "Custom"
        ranked = calculate_evidence_aware_scores(raw, edited, minimum_evidence_weight=50)
        baseline = calculate_evidence_aware_scores(raw, DEFAULT_WEIGHTS, minimum_evidence_weight=50)
        rankable = ranked[ranked["rank"].notna()].copy()
        a, b, c = st.columns(3)
        a.metric("Supplier/product records", len(ranked))
        b.metric("Rankable records", len(rankable))
        c.metric("Insufficient evidence", int(ranked["rank"].isna().sum()))
        section_header("Ranking under current priorities")
        if rankable.empty:
            st.info("No supplier/product record meets the 50% evidence coverage threshold under the current data.")
        else:
            st.dataframe(real_supplier_view(rankable.sort_values("rank").head(50)), use_container_width=True, height=500, hide_index=True)
        section_header("Score coverage and missing evidence")
        coverage_view = ranked[[
            "supplier_name", "product", "score_coverage_pct", "score_dimension_count",
            "score_status", "quality_score", "delivery_score", "financial_stability",
            "price_competitiveness", "sustainability_score", "certification_score",
        ]].copy()
        st.dataframe(coverage_view, use_container_width=True, hide_index=True)
        moved = ranked[["supplier_product_key", "supplier_name", "rank"]].merge(
            baseline[["supplier_product_key", "rank"]],
            on="supplier_product_key", suffixes=("_new", "_baseline"), validate="one_to_one",
        )
        comparable = moved.dropna(subset=["rank_new", "rank_baseline"]).copy()
        if not comparable.empty:
            comparable["rank_change"] = comparable["rank_baseline"] - comparable["rank_new"]
            section_header("Largest ranking movements", "Only supplier/product records rankable under both weighting profiles are compared.")
            movers = comparable.reindex(comparable["rank_change"].abs().sort_values(ascending=False).index).head(12).sort_values("rank_change")
            fig = px.bar(
                movers, x="rank_change", y="supplier_name", orientation="h", color="rank_change",
                color_continuous_scale=["#c96f60", "#e5e8e5", "#3d9467"],
                labels={"rank_change": "Places improved (+) / declined (-)", "supplier_name": "Supplier"},
            )
            fig.update_layout(**PLOT_LAYOUT, height=390, coloraxis_showscale=False, yaxis_title=None)
            st.plotly_chart(fig, use_container_width=True)
        st.download_button(
            "Download evidence-aware scorecard",
            data=ranked.to_csv(index=False).encode("utf-8"),
            file_name="fresh_supply_evidence_aware_scorecard.csv",
            mime="text/csv",
        )
    else:
        st.warning(f"Adjust the weights by {100 - total:+d} percentage points to apply the model." if total < 100 else f"Reduce the weights by {total - 100} percentage points to apply the model.")

elif page == "Smart scorecard":
    hero("Supplier scorecard", "Choose what matters most.", "Set the importance of quality, delivery, financial strength, price, sustainability and certifications. See how your priorities change supplier rankings.")
    presets: dict[str, dict[str, int]] = {
        "Balanced": DEFAULT_WEIGHTS,
        "Quality first": {"quality_score": 35, "delivery_score": 25, "financial_stability": 10, "price_competitiveness": 5, "sustainability_score": 10, "certification_score": 15},
        "Cost optimised": {"quality_score": 15, "delivery_score": 20, "financial_stability": 10, "price_competitiveness": 35, "sustainability_score": 10, "certification_score": 10},
        "Sustainability first": {"quality_score": 20, "delivery_score": 15, "financial_stability": 10, "price_competitiveness": 5, "sustainability_score": 35, "certification_score": 15},
    }
    with st.expander("What do these weights mean?", expanded=False):
        st.write("Each slider sets how much one performance dimension contributes to the overall supplier score. A higher weight gives that dimension more influence on the ranking.")
        st.write("The six weights must add up to 100%. Risk exposure is assessed separately and is not included in this score.")
    preset_cols = st.columns(4)
    for col, name in zip(preset_cols, presets):
        if col.button(name, use_container_width=True, type="primary" if st.session_state.scenario == name else "secondary"):
            st.session_state.weights = presets[name].copy()
            for key, value in presets[name].items():
                st.session_state[f"weight_{key}"] = value
            st.session_state.scenario = name
            st.rerun()
    st.caption(f"Active profile: **{st.session_state.scenario}** · Use a preset as a starting point, or adjust each slider below.")
    left, right = st.columns(2)
    edited: dict[str, int] = {}
    for i, (key, label) in enumerate(DIMENSION_LABELS.items()):
        target = left if i < 3 else right
        with target:
            edited[key] = st.slider(label, 0, 60, int(st.session_state.weights[key]), 1, key=f"weight_{key}")
    total = sum(edited.values())
    a, b = st.columns([1, 3])
    a.metric("Weight total", f"{total}%")
    b.progress(min(total / 100, 1.0))
    if total == 100:
        st.success("Valid scoring configuration. Rankings below reflect these weights.")
        st.session_state.weights = edited
        if st.session_state.scenario != "Custom" and edited != presets.get(st.session_state.scenario):
            st.session_state.scenario = "Custom"
        ranked = score_data(raw, edited)
        baseline = score_data(raw, DEFAULT_WEIGHTS)
        moved = ranked[["supplier_id", "supplier_name", "rank"]].merge(
            baseline[["supplier_id", "rank"]], on="supplier_id", suffixes=("_new", "_baseline")
        )
        moved["rank_change"] = moved["rank_baseline"] - moved["rank_new"]
        x1, x2, x3 = st.columns(3)
        x1.metric("Top-ranked supplier", ranked.iloc[0]["supplier_name"])
        x2.metric("Top score", f"{ranked.iloc[0]['composite_score']:.2f}")
        x3.metric("Suppliers changing rank", int((moved["rank_change"] != 0).sum()))
        section_header("Ranking under current priorities")
        display_table(supplier_view(ranked.head(20)), 520)
        section_header("Largest ranking movements", "Positive means a supplier improved versus the default balanced profile.")
        movers = moved.reindex(moved["rank_change"].abs().sort_values(ascending=False).index).head(12).sort_values("rank_change")
        fig = px.bar(movers, x="rank_change", y="supplier_name", orientation="h", color="rank_change",
                     color_continuous_scale=["#c96f60", "#e5e8e5", "#3d9467"],
                     labels={"rank_change": "Places improved (+) / declined (-)", "supplier_name": "Supplier"})
        fig.update_layout(**PLOT_LAYOUT, height=390, coloraxis_showscale=False, yaxis_title=None)
        st.plotly_chart(fig, use_container_width=True)
        export_controls(ranked, "fresh_supply_dynamic_scorecard.xlsx")
    else:
        st.warning(f"Adjust the weights by {100 - total:+d} percentage points to apply the model." if total < 100 else f"Reduce the weights by {total - 100} percentage points to apply the model.")

elif page == "Supplier comparison" and workspace_mode:
    hero(
        "Supplier comparison",
        "Compare observed supplier performance.",
        "Compare two to four supplier/product records. Blank dimensions mean the underlying evidence has not been supplied.",
    )
    options = scored["supplier_product_key"].tolist()
    selected = st.multiselect(
        "Choose supplier/product records",
        options,
        default=options[:min(3, len(options))],
        max_selections=4,
        format_func=lambda key: (
            f"{scored.loc[scored['supplier_product_key'].eq(key), 'supplier_name'].iloc[0]} · "
            f"{scored.loc[scored['supplier_product_key'].eq(key), 'product'].iloc[0]}"
        ),
        key="real_supplier_comparison",
    )
    if len(selected) >= 2:
        comp = scored[scored["supplier_product_key"].isin(selected)].copy()
        dimensions = [
            key for key in DIMENSION_LABELS
            if key in comp.columns and comp[key].notna().any()
        ]
        if dimensions:
            labels = [DIMENSION_LABELS[key] for key in dimensions]
            fig = go.Figure()
            for _, row in comp.iterrows():
                fig.add_trace(go.Scatterpolar(
                    r=[float(row[key]) if pd.notna(row[key]) else None for key in dimensions],
                    theta=labels, fill="toself", name=f"{row['supplier_name']} · {row['product']}", opacity=.72,
                ))
            fig.update_layout(
                **PLOT_LAYOUT, height=480,
                polar=dict(bgcolor="rgba(232,242,235,.35)", radialaxis=dict(visible=True, range=[0,100], gridcolor="#dce5de")),
                legend=dict(orientation="h", y=-.14),
            )
            st.plotly_chart(fig, use_container_width=True)
        st.dataframe(real_supplier_view(comp), use_container_width=True, hide_index=True)
        rankable = comp.dropna(subset=["composite_score"])
        if not rankable.empty:
            best = rankable.loc[rankable["composite_score"].idxmax()]
            card_note(
                "Highest evidence-aware score",
                f"{best['supplier_name']} · {best['product']} leads at {best['composite_score']:.1f}/100 with {best['score_coverage_pct']:.0f}% score coverage. Review the underlying evidence before selecting a supplier.",
            )
        else:
            st.info("The selected records do not currently meet the minimum evidence coverage threshold.")
    else:
        render_empty("Select at least two supplier/product records to compare.")

elif page == "Supplier comparison":
    hero("Supplier comparison", "See the strengths behind each score.", "Choose two to four suppliers to compare their six performance dimensions side by side. Use the chart to spot trade-offs, not just the highest overall score.")
    options = scored.sort_values("rank")["supplier_name"].tolist()
    selected = st.multiselect("Choose suppliers", options, default=options[:3], max_selections=4)
    if len(selected) >= 2:
        comp = scored[scored["supplier_name"].isin(selected)]
        labels = [DIMENSION_LABELS[k] for k in DIMENSION_LABELS]
        fig = go.Figure()
        for _, row in comp.iterrows():
            fig.add_trace(go.Scatterpolar(r=[row[k] for k in DIMENSION_LABELS], theta=labels,
                                          fill="toself", name=row["supplier_name"], opacity=.72))
        fig.update_layout(**PLOT_LAYOUT, height=500,
                          polar=dict(bgcolor="rgba(232,242,235,.35)", radialaxis=dict(visible=True, range=[0, 100], gridcolor="#dce5de")),
                          legend=dict(orientation="h", y=-.14))
        st.plotly_chart(fig, use_container_width=True)
        dims = list(DIMENSION_LABELS)
        summary = comp[["supplier_name", "country", "category", "composite_score", "risk_level"] + dims].copy()
        st.dataframe(summary, use_container_width=True, hide_index=True)
        best = comp.loc[comp["composite_score"].idxmax()]
        card_note("Highest current score", f"{best['supplier_name']} leads this comparison at {best['composite_score']:.1f}/100. Check its risk profile and qualification status before making a sourcing decision.")
    else:
        render_empty("Select at least two suppliers to compare.")

elif page == "Scenario simulator":
    hero("Scenario simulator", "Explore possible supply disruptions.", "Change one supplier assumption and see how the model responds. These are what-if examples using synthetic data, not forecasts of what will happen.")
    ranked = scored.copy()
    candidates = ranked.nsmallest(5, "rank")["supplier_name"].tolist()
    supplier = st.selectbox("Supplier affected", candidates)
    shock = st.selectbox("Scenario", ["Supplier unavailable", "Input price increase", "Delivery performance decline", "Risk exposure increase"])
    magnitude = st.slider("Scenario severity", 5, 50, 20, 5, format="%d%%")
    row = ranked.loc[ranked["supplier_name"] == supplier].iloc[0]
    remaining = ranked[ranked["supplier_name"] != supplier]
    if shock == "Supplier unavailable":
        st.subheader("Continuity view")
        replacement = remaining.iloc[0]
        gap = max(0.0, float(row["composite_score"] - replacement["composite_score"]))
        a, b, c = st.columns(3)
        a.metric("Affected supplier", row["supplier_name"])
        b.metric("Next-ranked alternative", replacement["supplier_name"])
        c.metric("Score difference", f"{gap:.1f} points")
        card_note("Suggested continuity action", f"Review qualification and capacity for {replacement['supplier_name']}. This is a ranking-based alternative, not confirmation of available capacity.")
    elif shock == "Input price increase":
        assumed = float(row["price_competitiveness"])
        adjusted = max(0, assumed - magnitude * 1.2)
        st.subheader("Illustrative price competitiveness impact")
        a, b = st.columns(2)
        a.metric("Current price score", f"{assumed:.1f}")
        b.metric("Scenario price score", f"{adjusted:.1f}", delta=f"{adjusted-assumed:.1f}", delta_color="inverse")
        changed = row.copy()
        changed["price_competitiveness"] = adjusted
        new_score = sum(float(changed[k]) * float(v) / 100 for k, v in weights.items())
        st.metric("Adjusted composite score", f"{new_score:.2f}", delta=f"{new_score-row['composite_score']:.2f}", delta_color="inverse")
        card_note("Model assumption", "The price score is reduced by 1.2 points per 1% shock, capped at zero. This is a scenario assumption, not an observed price elasticity.", "amber")
    elif shock == "Delivery performance decline":
        current = float(row["delivery_score"])
        adjusted = max(0, current * (1 - magnitude / 100))
        changed = row.copy()
        changed["delivery_score"] = adjusted
        new_score = sum(float(changed[k]) * float(v) / 100 for k, v in weights.items())
        a, b, c = st.columns(3)
        a.metric("Current delivery score", f"{current:.1f}")
        b.metric("Scenario delivery score", f"{adjusted:.1f}")
        c.metric("Adjusted composite", f"{new_score:.2f}", delta=f"{new_score-row['composite_score']:.2f}", delta_color="inverse")
    else:
        current = float(row["risk_score"])
        adjusted = min(100, current * (1 + magnitude / 100))
        st.metric("Current risk score", f"{current:.1f}")
        st.metric("Scenario risk score", f"{adjusted:.1f}", delta=f"{adjusted-current:.1f}", delta_color="inverse")
        level = "High" if adjusted >= 65 else ("Medium" if adjusted >= 40 else "Low")
        st.metric("Scenario risk band", level)
    st.divider()
    st.caption("Scenario outputs are illustrative. Validate commercial terms, inventory cover, logistics capacity and live supplier conditions separately.")

elif page == "Predictive risk lab":
    hero(
        "Predictive risk demonstration",
        "Spot supplier deterioration before it becomes a service failure.",
        "A separate longitudinal demonstration panel trains a 90-day risk model using historical financial, delivery, delay, rejection and risk trends.",
    )
    with st.spinner("Building the separate synthetic validation panel and training the demonstration model…"):
        demo = cached_predictive_risk_demo()
    metrics = demo["holdout_metrics"]
    st.warning(
        "Synthetic Phase 3 validation data only. This 120-supplier panel and its 15-period history are separate from the main 120-supplier procurement directory. "
        "The model metrics demonstrate the workflow; they do not establish real-world predictive accuracy."
    )
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Holdout ROC-AUC", f"{metrics['roc_auc']:.3f}")
    k2.metric("Holdout precision", f"{metrics['precision']:.1%}")
    k3.metric("Holdout recall", f"{metrics['recall']:.1%}")
    k4.metric("Holdout accuracy", f"{metrics['accuracy']:.1%}")
    st.caption(
        f"{metrics['train_suppliers']} suppliers in training · {metrics['test_suppliers']} unseen suppliers in holdout · "
        f"{metrics['train_observations']:,} training observations · {metrics['test_observations']:,} holdout observations. "
        "All observations for a supplier are kept in one split to avoid supplier-level leakage."
    )
    st.markdown("**Prediction target**")
    st.write(demo["target_definition"])
    st.caption("Model: " + demo["model_name"] + f" · Forecast horizon: {demo['horizon_months']} periods (approximately 90 days in this monthly demo).")

    predictions = demo["latest_predictions"].copy()
    high = predictions[predictions["risk_band"].eq("High")]
    medium = predictions[predictions["risk_band"].eq("Medium")]
    low = predictions[predictions["risk_band"].eq("Low")]
    a, b, c = st.columns(3)
    a.metric("High probability", len(high))
    b.metric("Medium probability", len(medium))
    c.metric("Low probability", len(low))
    card_note(
        "How to interpret this screen",
        "The probability estimates are generated from an independently created synthetic history. They show how a model can combine current levels and two-period trends to prioritise financial and delivery reviews. Replace this panel with consented, time-stamped supplier records before using it operationally.",
        "blue",
    )

    section_header("Latest supplier risk outlook", "Highest modelled probability of a deterioration event within the next three periods.")
    display_columns = [
        "supplier_id", "supplier_name", "country", "product", "financial_stability",
        "on_time_delivery_pct", "avg_delay_days", "risk_score",
        "deterioration_probability_pct", "risk_band",
    ]
    view = predictions[display_columns].copy()
    view = view.rename(columns={
        "supplier_id": "Validation ID",
        "supplier_name": "Demo supplier",
        "financial_stability": "Financial stability",
        "on_time_delivery_pct": "On-time (%)",
        "avg_delay_days": "Avg delay (days)",
        "risk_score": "Current risk",
        "deterioration_probability_pct": "90-day deterioration probability",
        "risk_band": "Probability band",
    })
    st.dataframe(
        view,
        use_container_width=True,
        hide_index=True,
        height=450,
        column_config={
            "90-day deterioration probability": st.column_config.ProgressColumn(
                "90-day deterioration probability", min_value=0, max_value=100, format="%.1f%%"
            ),
            "Financial stability": st.column_config.NumberColumn(format="%.1f"),
            "On-time (%)": st.column_config.NumberColumn(format="%.1f"),
            "Current risk": st.column_config.NumberColumn(format="%.1f"),
        },
    )
    st.download_button(
        "Download synthetic risk outlook",
        data=predictions.to_csv(index=False).encode("utf-8"),
        file_name="fresh_supply_phase3_synthetic_risk_outlook.csv",
        mime="text/csv",
    )
    st.download_button(
        "Download separate Phase 3 validation history",
        data=demo["history"].to_csv(index=False).encode("utf-8"),
        file_name="fresh_supply_phase3_validation_history.csv",
        mime="text/csv",
    )

    section_header("Supplier trend explorer", "Review the history behind one demonstration prediction.")
    selected_demo_supplier = st.selectbox(
        "Select validation supplier",
        predictions["supplier_name"].tolist(),
        index=0,
        key="risk_lab_supplier",
    )
    selected_row = predictions.loc[predictions["supplier_name"].eq(selected_demo_supplier)].iloc[0]
    supplier_history = demo["history"].loc[
        demo["history"]["supplier_id"].eq(selected_row["supplier_id"])
    ].sort_values("period_index")
    trend = supplier_history.melt(
        id_vars=["period_label"],
        value_vars=["financial_stability", "delivery_score", "on_time_delivery_pct", "risk_score"],
        var_name="Indicator",
        value_name="Score",
    )
    fig = px.line(
        trend, x="period_label", y="Score", color="Indicator", markers=True,
        labels={"period_label": "Historical period", "Score": "Indicator / 100"},
    )
    fig.update_layout(**PLOT_LAYOUT, height=360, yaxis=dict(range=[0, 100]), xaxis_title=None)
    st.plotly_chart(fig, use_container_width=True)
    st.metric(
        "Selected supplier's estimated 90-day deterioration probability",
        f"{float(selected_row['deterioration_probability_90d']):.1%}",
        help="Synthetic model output, not a real supplier risk estimate.",
    )

    section_header("Model drivers", "Standardised logistic-regression coefficients. Direction and magnitude are model-specific, not causal effects.")
    influence = demo["feature_influence"].copy()
    influence["direction"] = influence["standardised_coefficient"].apply(
        lambda value: "Raises estimated risk" if value > 0 else "Lowers estimated risk"
    )
    st.dataframe(influence, use_container_width=True, hide_index=True)
    st.caption("Holdout scores are measured on synthetic suppliers excluded from training. A real validation exercise must use a time-based holdout, actual outcomes and operationally relevant costs of false negatives/false positives.")

elif page == "Risk intelligence":
    hero("Risk intelligence", "See where supply-chain exposure sits.", "Review the modelled risk levels across suppliers and regions, then identify which exposure factors deserve attention.")
    data = filtered_suppliers(scored, "risk")
    risk_factors = {
        "Geopolitical": "geopolitical_risk", "Climate": "climate_risk",
        "Currency": "currency_risk", "Regulatory": "regulatory_risk", "Logistics": "logistics_risk",
    }
    a, b, c, d = st.columns(4)
    a.metric("Suppliers in view", len(data))
    b.metric("High risk", int((data["risk_level"] == "High").sum()))
    c.metric("Average risk", f"{safe_mean(data, 'risk_score'):.1f}")
    d.metric("Average delay", f"{safe_mean(data, 'avg_delay_days'):.2f} days")
    left, right = st.columns(2)
    with left:
        section_header("Risk by region")
        if len(data):
            region = data.groupby("region", as_index=False)["risk_score"].mean().sort_values("risk_score")
            fig = px.bar(region, x="risk_score", y="region", orientation="h", color="risk_score",
                         color_continuous_scale=["#b7d9c4", "#d99a32", "#c65c51"], range_color=(0, 100))
            fig.update_layout(**PLOT_LAYOUT, height=350, coloraxis_showscale=False, xaxis=dict(range=[0,100]), yaxis_title=None)
            st.plotly_chart(fig, use_container_width=True)
    with right:
        section_header("Exposure drivers")
        if len(data):
            factor = pd.DataFrame({"Exposure": risk_factors.keys(), "Average score": [safe_mean(data, v) for v in risk_factors.values()]})
            fig = px.bar(factor, x="Average score", y="Exposure", orientation="h", color="Average score",
                         color_continuous_scale=["#b7d9c4", "#d99a32", "#c65c51"])
            fig.update_layout(**PLOT_LAYOUT, height=350, coloraxis_showscale=False, xaxis=dict(range=[0,100]), yaxis_title=None)
            st.plotly_chart(fig, use_container_width=True)
    card_note(
        "How procurement can use this view",
        "Use the regional and exposure-factor charts to decide where to deepen due diligence. For suppliers with higher exposure, confirm alternate routes, contingency stock, backup suppliers, lead times and recovery plans. A high risk score does not automatically mean poor supplier performance.",
        "blue",
    )
    section_header("Risk register")
    if len(data):
        cols = ["supplier_id", "supplier_name", "country", "category", "risk_score", "risk_level"] + list(risk_factors.values())
        risk_view = data[cols].sort_values("risk_score", ascending=False)
        st.dataframe(risk_view, use_container_width=True, hide_index=True)
        export_controls(risk_view, "fresh_supply_risk_register.xlsx")
    else:
        render_empty("No suppliers match these filters.")

elif page == "Sustainable sourcing":
    hero(
        "Responsible sourcing",
        "Rank suppliers by environmental and ethical performance.",
        "Use a clear ESG score to compare suppliers, then inspect the evidence indicators behind each result.",
    )
    data = scored.copy()
    scope1, scope2 = st.columns(2)
    category_options = ["All categories"] + CATEGORIES
    region_options = ["All regions"] + list(REGIONS)
    category_choice = scope1.selectbox("Product category", category_options, key="esg_category")
    region_choice = scope2.selectbox("Sourcing region", region_options, key="esg_region")
    if category_choice != "All categories":
        data = data[data["category"].eq(category_choice)]
    if region_choice != "All regions":
        data = data[data["region"].eq(region_choice)]
    if category_choice == "All categories":
        st.caption("For the fairest carbon comparison, select one category. Different products can have very different emissions baselines.")

    controls1, controls2, controls3 = st.columns(3)
    environment_weight = controls1.slider(
        "Importance of environment (%)", 20, 80, 60, 5, key="esg_environment_weight",
        help="The ethical-sourcing weight is the remainder, so the two weights always total 100%.",
    )
    minimum_esg = controls2.slider("Minimum ESG score", 0, 100, 0, 5, key="esg_minimum_score")
    maximum_carbon = controls3.slider(
        "Maximum carbon intensity (kg CO₂e/tonne)", 10, 125, 125, 5, key="esg_maximum_carbon",
    )
    require_ethical = st.checkbox(
        "Only include suppliers with a positive ethical-labour indicator",
        value=False,
        key="esg_require_ethical",
    )

    ranked_esg = rank_sustainable_suppliers(
        data,
        environmental_weight=environment_weight,
        minimum_esg_score=minimum_esg,
        maximum_carbon_kg_per_tonne=maximum_carbon,
        require_ethical_labour=require_ethical,
        top_n=max(1, len(data)),
    )
    st.caption(
        f"Scoring mix: **Environment {environment_weight}%** · "
        f"**Ethical sourcing {100 - environment_weight}%**. "
        "Carbon performance is compared within the selected supplier group."
    )
    if ranked_esg.empty:
        st.info("No suppliers meet these ESG filters. Raise the carbon limit or remove the ethical-labour requirement.")
    else:
        best = ranked_esg.iloc[0]
        a, b, c, d = st.columns(4)
        a.metric("Suppliers assessed", len(data))
        b.metric("Suppliers meeting filters", len(ranked_esg))
        c.metric("Top ESG score", f"{best['esg_score']:.1f}/100")
        d.metric("Top-ranked supplier", str(best["supplier_name"]))
        card_note(
            "How to read this ranking",
            "Environmental score combines the synthetic sustainability indicator and relative carbon performance. "
            "Ethical-sourcing score combines the synthetic ethical-labour indicator and certification score. "
            "These are screening signals, not verified audits or ESG disclosures.",
            "blue",
        )
        top_esg = ranked_esg.head(10).sort_values("esg_score", ascending=True)
        fig = px.bar(
            top_esg,
            x="esg_score",
            y="supplier_name",
            orientation="h",
            color="esg_score",
            color_continuous_scale=["#cfe4d5", "#176b4b"],
            labels={"esg_score": "ESG score / 100", "supplier_name": "Supplier"},
        )
        fig.update_layout(**PLOT_LAYOUT, height=390, coloraxis_showscale=False, yaxis_title=None, xaxis=dict(range=[0, 100]))
        st.plotly_chart(fig, use_container_width=True)
        display_columns = [
            "esg_rank", "supplier_name", "country", "category",
            "esg_score", "environmental_score", "ethical_score",
            "sustainability_score", "carbon_kg_per_tonne",
            "ethical_labour_verified", "certification_score",
        ]
        st.dataframe(
            ranked_esg[display_columns].head(50),
            use_container_width=True,
            hide_index=True,
            column_config={
                "esg_rank": st.column_config.NumberColumn("ESG rank", format="%d"),
                "esg_score": st.column_config.ProgressColumn("ESG score", min_value=0, max_value=100, format="%.1f"),
                "environmental_score": st.column_config.NumberColumn("Environment /100", format="%.1f"),
                "ethical_score": st.column_config.NumberColumn("Ethical sourcing /100", format="%.1f"),
                "carbon_kg_per_tonne": st.column_config.NumberColumn("Carbon kg CO₂e/t", format="%.1f"),
            },
        )
        st.download_button(
            "Download ESG supplier ranking",
            data=ranked_esg.to_csv(index=False).encode("utf-8"),
            file_name="fresh_supply_esg_supplier_ranking.csv",
            mime="text/csv",
        )
        with st.expander("See exactly how the ESG score is calculated"):
            st.markdown(
                "- **Environmental score:** 70% sustainability indicator + 30% carbon performance.\n"
                "- **Ethical-sourcing score:** 70% ethical-labour indicator + 30% certification score.\n"
                "- **Overall ESG score:** weighted blend of the environmental and ethical-sourcing scores above.\n\n"
                "Lower carbon intensity receives a higher carbon-performance score within the selected supplier group. "
                "All supplier values are synthetic and must be checked with current certificates, audit records and emissions evidence."
            )
    st.caption("Synthetic ESG and certification indicators are for academic demonstration only. They are not audited or independently verified.")

elif page == "Data quality & imports":
    hero("Data & reports", "Connect real procurement evidence.", "Import purchase, receipt and mandi-price records from real operating sources. Fresh Supply calculates only what the evidence supports; missing supplier information stays unrated.")

    section_header("1. Supplier performance from actual transactions", "Use four linked exports. This model supports multiple purchase-order lines, partial deliveries and multiple quality inspections against one receipt.")
    st.caption("Download the four templates, map the customer's ERP or spreadsheet exports to them, and upload all four files. The files are joined by supplier_id, purchase_order_id + po_line_id, and receipt_id.")

    template_cols = st.columns(4)
    template_files = [
        ("Supplier master template", supplier_template, "fresh_supply_supplier_master_template.csv"),
        ("Purchase-order template", purchase_order_template, "fresh_supply_purchase_orders_template.csv"),
        ("Goods-receipt template", goods_receipt_template, "fresh_supply_goods_receipts_template.csv"),
        ("Quality-inspection template", quality_inspection_template, "fresh_supply_quality_inspections_template.csv"),
    ]
    for col, (label, factory, filename) in zip(template_cols, template_files):
        with col:
            st.download_button(
                label,
                data=factory().to_csv(index=False).encode("utf-8"),
                file_name=filename,
                mime="text/csv",
                key=f"download_{filename}",
                use_container_width=True,
            )

    with st.expander("How the four files connect", expanded=False):
        st.markdown(
            "- **Supplier master:** one row per supplier. Required: supplier_id and supplier_name. Location fields are optional.\n"
            "- **Purchase orders:** one row per PO line. Required: purchase_order_id, po_line_id, supplier_id, category, product, order_date, promised_delivery_date, quantity_ordered, unit_price, currency and unit.\n"
            "- **Goods receipts:** one row per delivery/receipt. Required: receipt_id, purchase_order_id, po_line_id, receipt_date and quantity_received. Multiple receipts can link to the same PO line.\n"
            "- **Quality inspections:** one row per inspection event. Required: inspection_id, receipt_id, inspection_date, quantity_inspected, quantity_accepted and quantity_rejected. Multiple inspections can link to one receipt.\n\n"
            "Dates must be parseable. Quantities must use the same unit as the linked PO line. For each inspection, accepted + rejected must equal inspected, and total inspected quantity cannot exceed the receipt quantity."
        )

    st.markdown("**Upload the four linked files**")
    upload_cols = st.columns(2)
    with upload_cols[0]:
        supplier_upload = st.file_uploader("1. Supplier master (CSV or Excel)", type=["csv", "xlsx"], key="real_supplier_master_upload", disabled=not CURRENT_CAN_WRITE)
        po_upload = st.file_uploader("2. Purchase orders (CSV or Excel)", type=["csv", "xlsx"], key="real_purchase_orders_upload", disabled=not CURRENT_CAN_WRITE)
    with upload_cols[1]:
        receipt_upload = st.file_uploader("3. Goods receipts (CSV or Excel)", type=["csv", "xlsx"], key="real_goods_receipts_upload", disabled=not CURRENT_CAN_WRITE)
        inspection_upload = st.file_uploader("4. Quality inspections (CSV or Excel)", type=["csv", "xlsx"], key="real_quality_inspections_upload", disabled=not CURRENT_CAN_WRITE)

    real_uploads = {
        "suppliers": supplier_upload,
        "purchase_orders": po_upload,
        "goods_receipts": receipt_upload,
        "quality_inspections": inspection_upload,
    }
    provided_uploads = {name: upload for name, upload in real_uploads.items() if upload is not None}
    if provided_uploads and len(provided_uploads) < len(real_uploads):
        st.info("Upload all four linked files to calculate supplier performance. Missing: " + ", ".join(sorted(set(real_uploads) - set(provided_uploads))))
    elif len(provided_uploads) == len(real_uploads):
        try:
            uploaded_tables = {}
            for name, upload in real_uploads.items():
                uploaded_tables[name] = (
                    pd.read_csv(upload)
                    if upload.name.lower().endswith(".csv")
                    else pd.read_excel(upload)
                )
            validated_tables = validate_procurement_tables(**uploaded_tables)
            derived = derive_supplier_performance_from_tables(validated_tables)
            st.session_state["validated_real_procurement_tables"] = validated_tables
            st.session_state["real_procurement_source_filename"] = ", ".join(
                upload.name for upload in real_uploads.values() if upload is not None
            )
            st.session_state["real_supplier_performance_preview"] = derived
            st.session_state["real_supplier_table_counts"] = {
                "suppliers": len(validated_tables["suppliers"]),
                "purchase_orders": len(validated_tables["purchase_orders"]),
                "goods_receipts": len(validated_tables["goods_receipts"]),
                "quality_inspections": len(validated_tables["quality_inspections"]),
            }
            st.success(
                "All four files passed cross-table validation. "
                f"Calculated {len(derived):,} supplier/product performance records."
            )
        except Exception as exc:
            st.session_state.pop("validated_real_procurement_tables", None)
            st.error(f"Could not validate the linked procurement files: {exc}")

    real_database_url = CURRENT_TENANT_DATABASE_URL
    real_tenant_id = CURRENT_TENANT_ID or ""
    real_persistence_enabled = PERSISTENCE_ENABLED and bool(real_tenant_id) and bool(real_database_url)
    if real_persistence_enabled and real_database_url and real_tenant_id:
        with st.container(border=True):
            section_header("Development MySQL storage", "Save validated imports so they remain available after the Streamlit session ends. This development workspace is not customer-isolated and must only contain synthetic or anonymised test data.")
            st.caption(f"Database configured · Active workspace: {real_tenant_id}")
            try:
                real_db_engine = configured_database_engine(real_database_url)
                check_database_connection(real_db_engine)
                save_tables = st.session_state.get("validated_real_procurement_tables")
                save_col, load_col = st.columns(2)
                with save_col:
                    save_clicked = st.button(
                        "Save validated procurement data",
                        key="save_real_procurement_to_mysql",
                        type="primary",
                        disabled=not isinstance(save_tables, dict) or not CURRENT_CAN_WRITE,
                        use_container_width=True,
                    )
                with load_col:
                    load_clicked = st.button(
                        "Load saved development data",
                        key="load_real_procurement_from_mysql",
                        use_container_width=True,
                    )

                if save_clicked and isinstance(save_tables, dict):
                    saved = save_procurement_import(
                        real_db_engine,
                        tenant_id=real_tenant_id,
                        tables=save_tables,
                        source_filename=st.session_state.get("real_procurement_source_filename", "procurement-upload"),
                        created_by=CURRENT_ACTOR_ID,
                    )
                    cached_workspace_supplier_data.clear()
                    if saved["created"]:
                        st.success(f"Saved {sum(saved['row_counts'].values()):,} procurement records. Import batch: {saved['batch_id']}")
                    else:
                        st.info(f"This exact dataset was already saved. Existing import batch: {saved['batch_id']}")
                    st.rerun()

                if load_clicked:
                    saved_tables = load_procurement_tables(real_db_engine, tenant_id=real_tenant_id)
                    if saved_tables["suppliers"].empty:
                        st.info("No saved procurement records were found for this development tenant.")
                    else:
                        validated_saved = validate_procurement_tables(**saved_tables)
                        saved_metrics = derive_supplier_performance_from_tables(validated_saved)
                        st.session_state["validated_real_procurement_tables"] = validated_saved
                        st.session_state["real_supplier_performance_preview"] = saved_metrics
                        st.session_state["real_supplier_table_counts"] = {
                            name: len(frame) for name, frame in validated_saved.items()
                        }
                        st.success(f"Loaded {len(saved_metrics):,} supplier/product performance records from MySQL.")
                        st.rerun()

                import_history = list_import_batches(real_db_engine, tenant_id=real_tenant_id)
                if not import_history.empty:
                    st.caption("Recent import history")
                    st.dataframe(import_history, use_container_width=True, hide_index=True)
            except Exception as exc:
                st.error(f"MySQL is configured but unavailable. Check the Codespaces database service and run Alembic migrations: {exc}")
    else:
        st.info("Persistent MySQL storage is disabled in this environment. Validated files remain a session-only preview.")

    real_supplier_metrics = st.session_state.get("real_supplier_performance_preview")
    table_counts = st.session_state.get("real_supplier_table_counts", {})
    if isinstance(real_supplier_metrics, pd.DataFrame) and not real_supplier_metrics.empty:
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Suppliers", f"{table_counts.get('suppliers', 0):,}")
        r2.metric("PO lines", f"{table_counts.get('purchase_orders', 0):,}")
        r3.metric("Receipts", f"{table_counts.get('goods_receipts', 0):,}")
        r4.metric("Inspections", f"{table_counts.get('quality_inspections', 0):,}")
        st.dataframe(real_supplier_metrics, use_container_width=True, hide_index=True)
        st.download_button(
            "Download derived real supplier performance",
            data=real_supplier_metrics.to_csv(index=False).encode("utf-8"),
            file_name="fresh_supply_real_supplier_performance.csv",
            mime="text/csv",
            key="download_real_supplier_metrics",
        )
        st.caption(
            "Delivery percentage is received-quantity weighted across receipt events. Quality score is accepted quantity divided by inspected quantity. "
            "The weighted PO price uses the purchase-order unit price multiplied by received quantity; it is not an invoice-verified final cost."
        )
        st.warning(
            "These records now power Workspace data mode in the Executive Dashboard and Supplier Evaluation workspaces. "
            "Risk, ESG, Smart Sourcing, capacity and cold-chain decisions remain unavailable in Workspace data mode until their "
            "specific verified source records are connected. Financial stability, sustainability, certifications and capacity are never inferred from purchase transactions."
        )
    else:
        st.info("No validated real supplier performance data is loaded in this session yet.")

    st.divider()
    section_header("2. Daily wholesale market-price benchmark", "Use AGMARKNET/e-NAM mandi prices to compare a buyer's quotation with the wider wholesale market. These are market benchmarks, not supplier quotes.")
    st.markdown(
        "Sources: [AGMARKNET](https://agmarknet.gov.in/) · "
        "[e-NAM Agmarknet price dashboard](https://enam.gov.in/dashboard/agmarknet) · "
        "[data.gov.in mandi-price dataset](https://data.gov.in/catalog/current-daily-price-various-commodities-various-markets-mandi)"
    )
    st.caption("Download the latest available market-price export from the source and upload it here. The source is daily, not tick-by-tick real time.")
    market_template_csv = market_price_template().to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download mandi-price template",
        data=market_template_csv,
        file_name="fresh_supply_mandi_price_template.csv",
        mime="text/csv",
        key="download_mandi_price_template",
    )
    market_upload = st.file_uploader(
        "Upload AGMARKNET/e-NAM daily market-price export (CSV or Excel)",
        type=["csv", "xlsx"],
        key="real_mandi_price_upload",
        disabled=not CURRENT_CAN_WRITE,
    )
    if market_upload is not None:
        try:
            uploaded_market = (
                pd.read_csv(market_upload)
                if market_upload.name.lower().endswith(".csv")
                else pd.read_excel(market_upload)
            )
            market_data = prepare_market_price_data(uploaded_market)
            st.session_state["real_market_price_preview"] = market_data
            st.session_state["real_market_price_filename"] = market_upload.name
            st.success(f"Validated {len(market_data):,} daily market-price observations.")
        except Exception as exc:
            st.error(f"Could not process market-price data: {exc}")

    real_market_data = st.session_state.get("real_market_price_preview")
    if real_persistence_enabled and real_database_url and real_tenant_id:
        with st.container(border=True):
            section_header("Save market-price benchmarks to MySQL")
            market_save_col, market_load_col = st.columns(2)
            with market_save_col:
                save_market_clicked = st.button(
                    "Save validated market prices",
                    key="save_market_prices_to_mysql",
                    disabled=not isinstance(real_market_data, pd.DataFrame) or real_market_data.empty or not CURRENT_CAN_WRITE,
                    use_container_width=True,
                )
            with market_load_col:
                load_market_clicked = st.button(
                    "Load saved market prices",
                    key="load_market_prices_from_mysql",
                    use_container_width=True,
                )
            try:
                real_db_engine = configured_database_engine(real_database_url)
                if save_market_clicked and isinstance(real_market_data, pd.DataFrame) and not real_market_data.empty:
                    saved_market = save_market_price_import(
                        real_db_engine,
                        tenant_id=real_tenant_id,
                        frame=real_market_data,
                        source_filename=st.session_state.get("real_market_price_filename", "market-price-upload"),
                        created_by=CURRENT_ACTOR_ID,
                    )
                    if saved_market["created"]:
                        st.success(f"Saved {saved_market['row_counts']['market_price_observations']:,} market-price observations. Batch: {saved_market['batch_id']}")
                    else:
                        st.info(f"This exact market-price dataset was already saved. Batch: {saved_market['batch_id']}")
                if load_market_clicked:
                    saved_market_data = load_market_price_observations(real_db_engine, tenant_id=real_tenant_id)
                    if saved_market_data.empty:
                        st.info("No saved market-price observations were found.")
                    else:
                        st.session_state["real_market_price_preview"] = saved_market_data
                        st.success(f"Loaded {len(saved_market_data):,} market-price observations from MySQL.")
                        st.rerun()
            except Exception as exc:
                st.error(f"Could not save or load market-price data from MySQL: {exc}")

    if isinstance(real_market_data, pd.DataFrame) and not real_market_data.empty:
        latest_market_date = real_market_data["arrival_date"].max()
        m1, m2, m3 = st.columns(3)
        m1.metric("Market observations", f"{len(real_market_data):,}")
        m2.metric("Markets covered", f"{real_market_data['market'].nunique():,}")
        m3.metric("Latest arrival date", latest_market_date.strftime("%d %b %Y"))
        st.dataframe(
            real_market_data[
                ["arrival_date", "state", "district", "market", "commodity", "variety",
                 "min_price", "modal_price", "max_price", "price_unit"]
            ],
            use_container_width=True,
            hide_index=True,
        )
        st.download_button(
            "Download validated market prices",
            data=real_market_data.to_csv(index=False).encode("utf-8"),
            file_name="fresh_supply_validated_mandi_prices.csv",
            mime="text/csv",
            key="download_real_market_prices",
        )
        st.caption(
            "The original price unit is preserved. Do not compare records with different units, grades, varieties or dates "
            "without normalising them first."
        )

    st.divider()
    st.caption(
        "External risk feeds already in Fresh Supply: GDELT news headlines and Open-Meteo weather forecasts. "
        "For a commercial deployment, check and obtain the relevant provider licence before enabling production use."
    )

    data = raw.copy()
    missing = data.isna().sum()
    duplicate_ids = int(data["supplier_id"].duplicated().sum())
    a, b, c, d = st.columns(4)
    a.metric("Records", len(data))
    b.metric("Columns", len(data.columns))
    c.metric("Missing cells", int(missing.sum()))
    d.metric("Duplicate IDs", duplicate_ids)
    section_header("What is in the supplier universe", "The expanded demo data includes six supplier profiles. Their strengths and weaknesses differ, so buyers can explore real trade-offs in the model.")
    left_mix, right_mix = st.columns(2)
    with left_mix:
        profile_mix = data["supplier_profile"].value_counts().rename_axis("Supplier profile").reset_index(name="Suppliers")
        profile_fig = px.bar(profile_mix, x="Suppliers", y="Supplier profile", orientation="h", color="Suppliers",
                             color_continuous_scale=["#cfe4d5", "#176b4b"])
        profile_fig.update_layout(**PLOT_LAYOUT, height=320, coloraxis_showscale=False, yaxis_title=None)
        st.plotly_chart(profile_fig, use_container_width=True)
    with right_mix:
        category_mix = data["category"].value_counts().rename_axis("Category").reset_index(name="Suppliers")
        category_fig = px.bar(category_mix, x="Suppliers", y="Category", orientation="h", color="Suppliers",
                              color_continuous_scale=["#cfe4d5", "#176b4b"])
        category_fig.update_layout(**PLOT_LAYOUT, height=320, coloraxis_showscale=False, yaxis_title=None)
        st.plotly_chart(category_fig, use_container_width=True)
    section_header("Data completeness by field")
    completeness = pd.DataFrame({"Field": data.columns, "Completeness": [100 * (1 - data[c].isna().mean()) for c in data.columns]})
    fig = px.bar(completeness.sort_values("Completeness"), x="Completeness", y="Field", orientation="h",
                 color="Completeness", color_continuous_scale=["#c65c51", "#e1ad4e", "#4b9b70"])
    fig.update_layout(**PLOT_LAYOUT, height=550, coloraxis_showscale=False, xaxis=dict(range=[0,100]))
    st.plotly_chart(fig, use_container_width=True)
    section_header("Upload a supplier dataset for validation")
    upload = st.file_uploader("Upload CSV or Excel", type=["csv", "xlsx"])
    if upload:
        try:
            candidate = pd.read_csv(upload) if upload.name.lower().endswith(".csv") else pd.read_excel(upload)
            required = set(DEFAULT_WEIGHTS) | {"supplier_id", "supplier_name", "country", "region", "category"}
            missing_columns = sorted(required - set(candidate.columns))
            if missing_columns:
                st.error("Missing required columns: " + ", ".join(missing_columns))
            else:
                numeric = list(DEFAULT_WEIGHTS)
                candidate[numeric] = candidate[numeric].apply(pd.to_numeric, errors="coerce")
                invalid = {col: int(candidate[col].isna().sum()) for col in numeric}
                invalid = {key: value for key, value in invalid.items() if value}
                if invalid:
                    st.error(f"Non-numeric or blank score values: {invalid}")
                elif candidate[numeric].apply(lambda col: ~col.between(0, 100)).any().any():
                    st.error("Score dimensions must be between 0 and 100.")
                else:
                    st.success(f"Validation passed for {len(candidate):,} rows. Uploaded file is preview-only and has not replaced the active dataset.")
                    st.dataframe(candidate.head(20), use_container_width=True, hide_index=True)
                    st.download_button("Download validated preview", candidate.to_csv(index=False).encode("utf-8"), "validated_supplier_preview.csv", "text/csv")
        except Exception as exc:
            st.error(f"Could not read this file: {exc}")
    st.caption("The active dataset remains the bundled synthetic supplier file. Upload validation checks a preview only. It does not replace the data used by the other workspaces.")

elif page == "Reports centre":
    hero("Decision-ready outputs", "Package the evidence behind your sourcing view.", "Generate an Excel workbook with portfolio rankings, risk register, sustainability view and the scoring configuration used.")
    ranked = scored.sort_values("rank").copy()
    risk = ranked[ranked["risk_level"].isin(["Medium", "High"])].sort_values("risk_score", ascending=False)
    esg = rank_sustainable_suppliers(ranked, environmental_weight=60, top_n=max(1, len(ranked)))
    config = pd.DataFrame({"Dimension": [DIMENSION_LABELS[k] for k in weights],
                           "Weight (%)": [weights[k] for k in weights]})
    readme = pd.DataFrame({
        "Note": [
            "Fresh Supply is an academic procurement decision-support prototype.",
            "All supplier records and indicators in the bundled dataset are synthetic.",
            "Composite score is the weighted sum of six 0-100 higher-is-better dimensions.",
            "Risk is shown as a separate exposure layer, not as a seventh scorecard dimension.",
            "Scenario outputs are illustrative assumptions, not forecasts.",
            "Supplier qualification and due diligence must be completed independently.",
        ]
    })
    report_a, report_b = st.columns(2)
    report_a.metric("Suppliers included", len(ranked), help="The full demonstration supplier list is included in this workbook.")
    report_b.metric("Scoring profile used", st.session_state.scenario, help="The six weights used to calculate the supplier ranking.")
    st.dataframe(config, use_container_width=True, hide_index=True)
    workbook = make_excel({
        "Executive ranking": ranked,
        "Risk register": risk,
        "ESG supplier ranking": esg,
        "Score configuration": config,
        "Read me": readme,
    })
    st.download_button(
        "Download complete procurement workbook",
        data=workbook,
        file_name="fresh_supply_procurement_intelligence.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )
    st.caption("Workbook includes current weights, ranking, medium/high risk suppliers, sustainability metrics and data-integrity notes.")

    ai_providers = (["Gemini"] if os.getenv("GEMINI_API_KEY") else []) + (["OpenAI"] if os.getenv("OPENAI_API_KEY") else [])
    if ai_providers:
        if st.button("Generate AI executive briefing", type="primary"):
            briefing_context = build_supplier_context(
                scored,
                weights,
                st.session_state.scenario,
                "Prepare an executive procurement briefing covering portfolio strengths, weakest areas, supplier concentration by category/region, priority risk reviews and sourcing actions.",
            )
            with st.spinner("Preparing the executive procurement briefing…"):
                briefing = ask_procurement_advisor(
                    "Write a concise executive briefing for a procurement leadership meeting. Separate measured dataset outputs, model-derived observations and assumptions. Highlight three actions and the checks needed before any award.",
                    briefing_context,
                    [],
                    ai_providers[0],
                    tool_data=scored if ai_providers[0] == "Gemini" else None,
                )
            st.markdown("### AI executive briefing")
            st.markdown(briefing)
    else:
        st.caption("Configure GEMINI_API_KEY or OPENAI_API_KEY to generate an AI executive briefing.")

st.divider()
st.markdown(
    '<div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;color:#7b8981;font-size:.76rem"><span>FRESH SUPPLY · PROCUREMENT INTELLIGENCE PROTOTYPE</span><span>Academic prototype · Synthetic supplier universe · Not live market intelligence</span></div>',
    unsafe_allow_html=True,
)
