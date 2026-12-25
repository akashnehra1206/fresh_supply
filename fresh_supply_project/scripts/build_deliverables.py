from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as PptRGB
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches as PptInches, Pt as PptPt

from src.data_generator import CATEGORIES, PRODUCTS, REGIONS, generate_suppliers
from src.scoring import DEFAULT_WEIGHTS, DIMENSION_LABELS, calculate_scores
from src.predictive_risk import generate_phase3_validation_history

DOCX_PATH = ROOT / "Fresh_Supply_Project_Documentation.docx"
PPTX_PATH = ROOT / "Fresh_Supply_Group_Assignment_Presentation.pptx"
PHASE3_HISTORY_PATH = ROOT / "data" / "phase3_validation_history.csv"

GREEN = "176B4B"
DARK = "142A23"
INK = "17251F"
MUTED = "65766D"
PALE = "EAF3ED"
LINE = "DCE7DF"
WHITE = "FFFFFF"
GOLD = "D99A32"


def supplier_data():
    frame = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    return frame


def build_phase3_validation_csv():
    """Write the independent longitudinal validation universe for the risk demo."""
    history = generate_phase3_validation_history()
    PHASE3_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    history.to_csv(PHASE3_HISTORY_PATH, index=False)
    return history


def coverage_summary(frame):
    return {
        "regions": frame["region"].value_counts().sort_index().to_dict(),
        "categories": frame["category"].value_counts().sort_index().to_dict(),
        "products": frame["product"].value_counts().sort_index().to_dict(),
        "profiles": frame["supplier_profile"].value_counts().sort_index().to_dict(),
        "pairs": frame.groupby(["region", "category"]).size(),
    }


def build_docx(frame):
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.75)
    section.right_margin = Inches(0.75)

    styles = doc.styles
    styles["Normal"].font.name = "Aptos"
    styles["Normal"].font.size = Pt(9.5)
    styles["Normal"].font.color.rgb = RGBColor.from_string(INK)
    for name, size, color in [
        ("Title", 26, DARK),
        ("Heading 1", 16, GREEN),
        ("Heading 2", 11.5, DARK),
        ("Heading 3", 10, GREEN),
    ]:
        styles[name].font.name = "Aptos Display"
        styles[name].font.size = Pt(size)
        styles[name].font.bold = True
        styles[name].font.color.rgb = RGBColor.from_string(color)

    header = section.header.paragraphs[0]
    header.text = "FRESH SUPPLY  |  PROJECT DOCUMENTATION"
    header.style = "Caption"
    header.runs[0].font.color.rgb = RGBColor.from_string(GREEN)
    header.runs[0].font.bold = True
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("Supply Chain Management & Analytics  |  Academic prototype")
    footer.runs[0].font.size = Pt(8)
    footer.runs[0].font.color.rgb = RGBColor.from_string(MUTED)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("FRESH SUPPLY")
    r.bold = True
    r.font.size = Pt(27)
    r.font.color.rgb = RGBColor.from_string(DARK)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("Project Documentation")
    r.bold = True
    r.font.size = Pt(17)
    r.font.color.rgb = RGBColor.from_string(GREEN)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("Procurement analytics and supplier intelligence for fresh produce")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("Supply Chain Management and Analytics  |  Group Work Assignment")
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor.from_string(MUTED)

    doc.add_heading("Project snapshot", level=1)
    summary = doc.add_table(rows=0, cols=2)
    summary.style = "Light Shading Accent 1"
    for label, value in [
        ("Supplier universe", "120 reproducible fictional suppliers"),
        ("Coverage", "6 regions, 6 categories, 24 products and 6 supplier profiles"),
        ("Application", "Seven focused workspaces built with Streamlit"),
        ("Core model", "Configurable six-dimension weighted supplier scorecard"),
        ("Additional decision support", "ESG ranking, predictive risk demonstration, country-level weather/news alerts, sourcing and freshness planning"),
        ("Data status", "Synthetic supplier data; live external headlines and weather forecasts are location-level signals to verify"),
    ]:
        cells = summary.add_row().cells
        cells[0].text, cells[1].text = label, value

    doc.add_heading("1. Project overview", level=1)
    doc.add_paragraph(
        "Fresh Supply is an academic procurement decision-support prototype for buyers working with fresh and perishable products. "
        "It helps a procurement manager move from a supplier universe to a comparable shortlist, understand performance trade-offs, "
        "review supplier exposure, consider environmental and ethical indicators, and prepare a decision record for human review."
    )
    doc.add_paragraph(
        "The platform is question-led. It is designed to help answer: Which supplier should we investigate for this product and order? "
        "How do the leading suppliers compare? Which candidates meet the buyer's requirements? What risk or evidence gaps should be "
        "checked before an award?"
    )

    doc.add_heading("2. Supplier dataset design", level=1)
    doc.add_paragraph(
        "The supplier universe retains the 120-record size specified in the assignment. Breadth is achieved through stratified coverage "
        "rather than increasing the row count. The fixed random seed (42) makes the synthetic data reproducible for testing and classroom demonstration."
    )
    counts = coverage_summary(frame)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Light Shading Accent 1"
    for cell, value in zip(table.rows[0].cells, ["Coverage dimension", "Design", "Observed distribution"]):
        cell.text = value
    coverage_rows = [
        ("Supplier records", "120", "120"),
        ("Regions", "6 regions", "20 suppliers per region"),
        ("Categories", "6 categories", "20 suppliers per category"),
        ("Products", "24 products", "5 suppliers per product"),
        ("Supplier profiles", "6 profiles", "20 suppliers per profile"),
        ("Region-category pairs", "36 combinations", f"{int(counts['pairs'].min())}-{int(counts['pairs'].max())} suppliers per pair"),
    ]
    for row in coverage_rows:
        cells = table.add_row().cells
        for cell, value in zip(cells, row):
            cell.text = value

    doc.add_heading("2.1 Supplier profiles", level=2)
    doc.add_paragraph(
        "The six synthetic supplier profiles are Service leader, Cost-efficient, Quality specialist, Sustainable producer, "
        "Growing supplier and Higher exposure. They introduce different strengths and trade-offs; they are modelling archetypes, "
        "not real supplier classifications."
    )
    doc.add_heading("2.2 Data fields", level=2)
    for item in [
        "Identity and coverage: supplier ID, fictional name, country, region, category and product.",
        "Performance: quality, delivery, financial stability, price competitiveness, sustainability and certification scores.",
        "Commercial and operating fit: indicative USD/kg price, minimum order, monthly capacity, lead time, payment terms, order-fill rate, delay and rejection indicators.",
        "Freshness and assurance: cold-chain and traceability indicators, synthetic food-safety and ethical-labour flags, and illustrative certificate names.",
        "Risk and environment: geopolitical, climate, currency, regulatory and logistics exposure scores, combined risk score and carbon intensity.",
    ]:
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("2.3 Separate Phase 3 validation dataset", level=2)
    doc.add_paragraph(
        "A second CSV is maintained at data/phase3_validation_history.csv for demonstration of historical trend modelling. "
        "It contains a separate 120-supplier validation universe with 15 monthly-style periods per supplier (1,800 rows), "
        "using VAL-prefixed IDs and a separate random seed. It is never merged into data/suppliers.csv or the main supplier directory. "
        "The predictive risk screen trains on this longitudinal panel and evaluates on suppliers held out from training."
    )

    doc.add_heading("3. Supplier evaluation model", level=1)
    doc.add_paragraph(
        "The core supplier scorecard uses six 0-100 performance dimensions. The buyer can choose a preset or configure the weights, "
        "provided the total is exactly 100%. The composite score is the weighted sum of the six dimension scores."
    )
    doc.add_paragraph("Composite score = sum(dimension score x dimension weight / 100)")
    weights_table = doc.add_table(rows=1, cols=2)
    weights_table.style = "Light Shading Accent 1"
    weights_table.rows[0].cells[0].text = "Dimension"
    weights_table.rows[0].cells[1].text = "Default weight"
    for key, value in DEFAULT_WEIGHTS.items():
        cells = weights_table.add_row().cells
        cells[0].text = DIMENSION_LABELS[key]
        cells[1].text = f"{value}%"
    doc.add_paragraph(
        "A separate risk layer is retained. Risk is not added as a seventh dimension to the scorecard. "
        "The risk score combines geopolitical (22%), climate (22%), currency (16%), regulatory (18%) and logistics (22%) exposure. "
        "Risk bands are Low below 40, Medium from 40 to below 65, and High at 65 or above."
    )

    doc.add_heading("4. Sustainable sourcing and ESG ranking", level=1)
    doc.add_paragraph(
        "The Sustainable Sourcing workspace ranks suppliers using two visible components: environmental performance and ethical sourcing. "
        "The buyer can adjust the balance between the two components; the default setting is 60% environmental and 40% ethical sourcing."
    )
    esg = doc.add_table(rows=1, cols=2)
    esg.style = "Light Shading Accent 1"
    esg.rows[0].cells[0].text = "Component"
    esg.rows[0].cells[1].text = "Calculation"
    for left, right in [
        ("Environmental score", "70% synthetic sustainability indicator + 30% relative carbon-performance score"),
        ("Ethical-sourcing score", "70% synthetic ethical-labour indicator + 30% synthetic certification score"),
        ("Overall ESG score", "Environmental score x selected weight + ethical-sourcing score x remaining weight"),
    ]:
        cells = esg.add_row().cells
        cells[0].text, cells[1].text = left, right
    doc.add_paragraph(
        "Carbon performance is normalised within the suppliers currently being compared. Category-level comparisons are preferable "
        "because different product types may have different carbon-intensity baselines. ESG ranks are screening outputs only. "
        "They do not represent audited emissions, verified certification status or an independent ethical-labour audit."
    )

    doc.add_heading("5. Risk intelligence and disruption monitor", level=1)
    doc.add_paragraph(
        "The supplier risk watchlist remains a transparent rule-based review queue using modelled risk score, on-time delivery, "
        "average delay and synthetic food-safety or ethical-labour flags. Scenario simulation changes assumptions to illustrate "
        "possible supplier or performance shocks. The Predictive Risk Lab is a separate machine-learning demonstration: it builds "
        "a longitudinal history for 120 fictional validation suppliers over 15 periods, trains a standardised logistic-regression "
        "model to estimate a three-period deterioration outcome, and evaluates it on suppliers excluded from training. The supplier-level "
        "holdout avoids placing the same supplier in both training and test sets. Metrics are specific to this synthetic generator and "
        "must not be interpreted as expected real-world accuracy."
    )
    doc.add_paragraph(
        "The Disruption Monitor retrieves recent news coverage through the GDELT DOC API and a three-day weather forecast through "
        "Open-Meteo. Buyers can filter news by logistics, trade/geopolitical, weather/climate and agriculture/food topics, and choose "
        "a 24-hour, 3-day, 7-day or 14-day window. News headlines are matched to supplier countries or regions only when the event headline "
        "explicitly names them; publisher-country metadata is not treated as event location. The review queue links potential supplier "
        "matches and supports session-only Open/Acknowledged status."
    )
    doc.add_paragraph(
        "Weather is fetched for representative capital/major-city grid points because the supplier dataset does not include farm, warehouse "
        "or port coordinates. Forecast thresholds are prototype review rules, not official meteorological warnings and not proof of supplier "
        "impact. News coverage is not proof that a disruption is active. Buyers must open the source, verify the date and event location, and "
        "contact suppliers. External sources: GDELT Project (https://www.gdeltproject.org/) and Open-Meteo (https://open-meteo.com/)."
    )
    doc.add_paragraph(
        "The Perishability Planner also applies a buyer-configurable cold-chain quality-loss allowance in proportion to the synthetic "
        "cold-chain indicator. It is an explicit sensitivity assumption, not measured temperature-excursion data or a validated shelf-life model."
    )

    doc.add_heading("6. Application workspaces", level=1)
    workspaces = [
        ("Executive Dashboard", "Portfolio KPIs, supplier leaders, regional/category views and review signals."),
        ("AI Procurement Advisor", "Sourcing questions using selected supplier data and scorecard context; optional API key."),
        ("Supplier Evaluation", "Supplier directory, 360-degree profile, weighted scorecard and side-by-side comparisons."),
        ("Smart Sourcing", "Buyer-defined eligibility filters, ranked shortlist, decision pack and perishability planner."),
        ("Risk Intelligence", "Rule-based watchlist, synthetic-history predictive risk lab, regional exposure, scenarios, supplier-linked news and weather alerts."),
        ("Sustainable Sourcing", "Ranked ESG view with adjustable environmental/ethical priorities."),
        ("Data & Reports", "Data checks, preview-only file validation, exports and procurement workbook."),
    ]
    work_table = doc.add_table(rows=1, cols=2)
    work_table.style = "Light Shading Accent 1"
    work_table.rows[0].cells[0].text = "Workspace"
    work_table.rows[0].cells[1].text = "Main purpose"
    for left, right in workspaces:
        cells = work_table.add_row().cells
        cells[0].text, cells[1].text = left, right

    doc.add_heading("7. Typical buyer workflow", level=1)
    for item in [
        "Review the Executive Dashboard to understand supplier coverage and portfolio exposure.",
        "Set priorities using the six-dimension scorecard. Confirm that the weights total 100%.",
        "Use Smart Sourcing to select a category/product and apply quality, delivery, risk and optional commercial constraints.",
        "Compare shortlisted suppliers and inspect their 360-degree profiles.",
        "For perishable products, test demand, shelf-life, transit, cold-chain allowance and required cover in the Perishability Planner.",
        "Open the Predictive Risk Lab to see how a deterioration model is evaluated on an independent synthetic supplier holdout.",
        "Review country-matched news headlines, Open-Meteo forecasts and the in-app disruption review queue; verify potential exposure with suppliers.",
        "Review the ESG ranking and supplier-risk indicators before exporting the decision pack.",
        "Export the decision pack and complete human due diligence before any supplier award.",
    ]:
        doc.add_paragraph(item, style="List Number")

    doc.add_heading("8. Technical implementation and deployment", level=1)
    doc.add_paragraph(
        "The user interface is implemented in Streamlit. Pandas and NumPy support data preparation and scoring; Plotly provides charts. "
        "The synthetic supplier universe is generated by src/data_generator.py with a fixed seed. The scorecard is in src/scoring.py; "
        "eligibility and cold-chain-adjusted perishability logic is in src/decision_engine.py; ESG ranking is in src/esg_engine.py; "
        "news retrieval and headline attention are in src/disruption_monitor.py; supplier-country headline matching and weather retrieval "
        "are in src/live_intelligence.py; the separate synthetic history, logistic-regression model and supplier-level holdout evaluation "
        "are in src/predictive_risk.py."
    )
    doc.add_paragraph("To run locally from the fresh_supply_project directory:")
    doc.add_paragraph("python -m pip install -r requirements.txt")
    doc.add_paragraph("streamlit run app.py")
    doc.add_paragraph(
        "API keys must be stored in hosting secrets or environment variables. They should not be written into source code, screenshots "
        "or Git commits. The AI Advisor is optional; supplier scoring, ranking and non-AI decision-support functions continue to work without an AI key."
    )

    doc.add_heading("9. Validation, limitations and responsible use", level=1)
    for item in [
        "The 120-row dataset is reproducible and balanced across all requested regions and categories, all 24 product types and six supplier profiles.",
        "Unit tests check data coverage, score calculation, weight validation, supplier shortlisting, commercial gates, ESG ranking, predictive-risk holdout design, supplier headline matching, weather parsing and cold-chain allowance calculations.",
        "Supplier identities, scores, prices, capacity, lead times, carbon values, certificates and risk fields are synthetic. They are not real supplier disclosures.",
        "Indicative prices are not current quotes or landed costs. Capacity, lead time and service figures must be confirmed with suppliers.",
        "ESG indicators are illustrative. Certificates and labour or food-safety flags must be independently verified.",
        "The rule-based watchlist and scenario outputs are not predictive models. The separate predictive model uses synthetic historical data and is not validated for live supplier decisions.",
        "The Phase 3 validation panel is stored separately in data/phase3_validation_history.csv (1,800 rows, 120 VAL-prefixed suppliers and 15 periods each) and is not joined to the main 120-supplier directory.",
        "The model is evaluated with a supplier-level holdout, but real-world validation still requires time-stamped supplier financial, quality and delivery outcomes.",
        "News headlines are external coverage signals and may be incomplete, duplicated or unrelated to the buyer's supplier base. Country/region matches require explicit headline text.",
        "Weather forecasts use representative capital/major-city points, not exact supplier farms, warehouses or routes. They are review signals, not official warnings.",
        "The application does not issue purchase orders, approve suppliers or replace RFQs, audits, contract review or procurement governance.",
    ]:
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("10. Suggested five-minute demonstration", level=1)
    demo = doc.add_table(rows=1, cols=3)
    demo.style = "Light Shading Accent 1"
    for cell, value in zip(demo.rows[0].cells, ["Step", "What to show", "Buyer question"]):
        cell.text = value
    for row in [
        ("1. Scope", "Choose Vegetables and Tomatoes", "Which suppliers are in scope?"),
        ("2. Score", "Show default and Quality First scorecard", "How do priorities change the ranking?"),
        ("3. Compare", "Compare two or three suppliers", "What are the strengths and trade-offs?"),
        ("4. ESG", "Open ESG ranking and change environment/ethics balance", "Which suppliers look stronger on ESG indicators?"),
        ("5. Predict risk", "Open the Predictive Risk Lab and inspect its holdout metrics and 90-day supplier risk outlook.", "How could deterioration be flagged earlier?"),
        ("6. Monitor disruptions", "Review matched news, country-level weather forecasts and the in-app review queue.", "Which suppliers may need a continuity check?"),
        ("7. Decide", "Build and export a shortlist decision pack.", "What checks remain before an award?"),
    ]:
        cells = demo.add_row().cells
        for cell, value in zip(cells, row):
            cell.text = value

    doc.add_heading("Appendix A. AI Use Disclosure", level=1)
    doc.add_paragraph(
        "The assignment requires a final AI Use Disclosure. The following is a working draft for the group to check and edit so it "
        "accurately reflects every tool used by every group member. Do not submit it unchanged unless the statements are accurate."
    )
    disclosure = doc.add_table(rows=1, cols=2)
    disclosure.style = "Light Shading Accent 1"
    disclosure.rows[0].cells[0].text = "Required item"
    disclosure.rows[0].cells[1].text = "Working disclosure for group review"
    for left, right in [
        ("AI tool(s)", "ChatGPT (OpenAI) was used during application development and preparation of project materials. Add any other tools actually used by group members."),
        ("Purpose", "Support for code changes, test-case drafting, project documentation and presentation updates."),
        ("Verification", "The 120-row core dataset and separate 1,800-row Phase 3 panel were checked against their generators and exported CSVs. Automated tests cover scorecard calculations, ESG ranking, supplier-level holdout design, predictive outputs, headline matching, weather parsing and cold-chain calculations. Model metrics are identified as synthetic demonstrations; external news and weather signals require source and supplier verification."),
        ("Ownership statement", "The group reviewed the application and materials and is responsible for its own analysis, judgments and recommendations. Confirm this statement reflects the group's actual work."),
    ]:
        cells = disclosure.add_row().cells
        cells[0].text, cells[1].text = left, right

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.name = "Aptos"
                        run.font.size = Pt(8.3)
    doc.save(DOCX_PATH)


def add_text(slide, x, y, w, h, text, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(PptInches(x), PptInches(y), PptInches(w), PptInches(h))
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = str(text)
    run.font.name = "Aptos"
    run.font.size = PptPt(size)
    run.font.bold = bold
    run.font.color.rgb = PptRGB.from_string(color)
    return box


def add_rect(slide, x, y, w, h, fill, line=None, radius=False):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
        PptInches(x), PptInches(y), PptInches(w), PptInches(h)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = PptRGB.from_string(fill)
    shape.line.color.rgb = PptRGB.from_string(line or fill)
    if radius:
        shape.adjustments[0] = 0.12
    return shape


def base_slide(prs, title, subtitle=None, number=None, dark=False):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = DARK if dark else "F7FAF7"
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = PptRGB.from_string(bg)
    if not dark:
        add_text(slide, 0.55, 0.28, 12.2, 0.25, "FRESH SUPPLY  /  PROCUREMENT INTELLIGENCE", 8, GREEN, True)
        add_text(slide, 0.55, 0.62, 12.2, 0.48, title, 24, DARK, True)
        if subtitle:
            add_text(slide, 0.58, 1.13, 12.0, 0.46, subtitle, 10, MUTED)
        add_rect(slide, 0.55, 7.12, 12.2, 0.015, LINE)
        add_text(slide, 0.58, 7.19, 10.5, 0.18, "SUPPLY CHAIN MANAGEMENT & ANALYTICS  |  ACADEMIC PROTOTYPE", 7, MUTED)
        if number:
            add_text(slide, 12.15, 7.17, 0.45, 0.2, str(number), 8, MUTED, align=PP_ALIGN.RIGHT)
    return slide


def card(slide, x, y, w, h, title, body, accent=GREEN, tag=None):
    add_rect(slide, x, y, w, h, WHITE, LINE, True)
    add_rect(slide, x, y, 0.07, h, accent, accent, True)
    if tag:
        add_text(slide, x + 0.2, y + 0.16, w - 0.35, 0.24, tag.upper(), 7, accent, True)
        ty = y + 0.43
    else:
        ty = y + 0.2
    add_text(slide, x + 0.2, ty, w - 0.36, 0.36, title, 13, DARK, True)
    add_text(slide, x + 0.2, ty + 0.44, w - 0.38, h - (ty - y) - 0.52, body, 9, MUTED)


def bar_group(slide, x, y, w, title, data, color=GREEN):
    add_text(slide, x, y, w, 0.28, title, 12, DARK, True)
    max_val = max(data.values()) if data else 1
    row_y = y + 0.42
    for label, value in data.items():
        add_text(slide, x, row_y, 1.6, 0.2, label, 8, MUTED)
        bar_x = x + 1.65
        bar_w = (w - 2.25) * (value / max_val)
        add_rect(slide, bar_x, row_y + 0.01, max(0.02, bar_w), 0.16, color, color, True)
        add_text(slide, x + w - 0.5, row_y - 0.01, 0.45, 0.2, f"{value:.1f}", 8, DARK, True, PP_ALIGN.RIGHT)
        row_y += 0.43


def build_pptx(frame):
    prs = Presentation()
    prs.slide_width = PptInches(13.333)
    prs.slide_height = PptInches(7.5)

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = PptRGB.from_string(DARK)
    add_text(slide, 0.8, 0.7, 11.7, 0.3, "SUPPLY CHAIN MANAGEMENT & ANALYTICS", 10, "B9D8C4", True)
    add_text(slide, 0.8, 1.55, 11.8, 0.8, "FRESH SUPPLY", 38, WHITE, True)
    add_text(slide, 0.84, 2.55, 11.6, 0.75, "Procurement Analytics & Supplier Intelligence Centre", 22, "DCECE1")
    add_text(slide, 0.85, 3.55, 10.8, 0.8, "A decision-support platform for perishability-sensitive sourcing", 15, "B9D8C4")
    add_rect(slide, 0.85, 5.25, 2.5, 0.045, "5AA77B")
    add_text(slide, 0.85, 5.55, 10.5, 0.35, "GROUP ASSIGNMENT  |  Submitted to Dr. Rajiv Aserkar", 10, WHITE)
    add_text(slide, 0.85, 6.75, 10.5, 0.2, "ACADEMIC PROTOTYPE  •  SYNTHETIC SUPPLIER DATA", 8, "B9D8C4", True)

    slide = base_slide(prs, "The procurement challenge", "Fresh produce sourcing requires balancing several competing priorities.", 2)
    for i, (title, body, accent) in enumerate([
        ("Perishability", "Late deliveries can lead to spoilage, waste and stockouts.", GREEN),
        ("Quality variability", "Weather, season, origin and handling can change product quality.", GOLD),
        ("Supplier exposure", "Financial, logistics and regional disruptions can affect continuity.", "628DA8"),
        ("Sourcing trade-offs", "Lowest price does not necessarily mean best overall value.", "A76D62"),
    ]):
        card(slide, 0.65 + (i % 2) * 6.1, 1.85 + (i // 2) * 2.05, 5.75, 1.65, title, body, accent)
    add_text(slide, 0.8, 6.35, 11.7, 0.45, "Core decision: Which supplier offers the best balance of quality, reliability, cost, resilience and sustainability?", 14, GREEN, True, PP_ALIGN.CENTER)

    slide = base_slide(prs, "Proposed solution: Fresh Supply", "A question-first procurement intelligence platform, not just a reporting dashboard.", 3)
    for i, (title, body) in enumerate([
        ("Evaluate", "Score suppliers across six configurable dimensions."),
        ("Compare", "View supplier strengths and trade-offs side by side."),
        ("Manage risk", "Review regional and supplier risk exposures."),
        ("Source sustainably", "Rank suppliers using environmental and ethical indicators."),
        ("Decide dynamically", "Change sourcing priorities and recalculate rankings."),
    ]):
        x = 0.62 + i * 2.55
        card(slide, x, 2.1, 2.3, 2.25, title, body, [GREEN, "628DA8", GOLD, "559C78", "A76D62"][i], f"0{i+1}")
    add_text(slide, 0.75, 5.25, 11.8, 0.65, "Intended users: procurement managers sourcing fresh and perishable products across multiple regions.", 13, DARK, True, PP_ALIGN.CENTER)

    slide = base_slide(prs, "Synthetic supplier dataset", "A reproducible demonstration dataset was created because real supplier data is commercially sensitive.", 4)
    metrics = [("120", "fictional suppliers"), ("6", "product categories"), ("6", "sourcing regions"), ("24", "product types")]
    for i, (num, label) in enumerate(metrics):
        x = 0.72 + i * 3.1
        add_rect(slide, x, 1.9, 2.75, 1.15, PALE, LINE, True)
        add_text(slide, x, 2.03, 2.75, 0.48, num, 28, GREEN, True, PP_ALIGN.CENTER)
        add_text(slide, x, 2.55, 2.75, 0.25, label, 9, MUTED, False, PP_ALIGN.CENTER)
    add_text(slide, 0.8, 3.5, 5.6, 0.32, "Product categories", 12, DARK, True)
    add_text(slide, 0.8, 3.9, 5.5, 1.1, "Fish  •  Fruits  •  Vegetables  •  Meat  •  Dairy  •  Processed", 12, MUTED)
    add_text(slide, 6.9, 3.5, 5.5, 0.32, "Sourcing regions", 12, DARK, True)
    add_text(slide, 6.9, 3.9, 5.5, 1.1, "Africa  •  South America  •  Europe  •  North America  •  Asia  •  Oceania", 12, MUTED)
    add_text(slide, 0.8, 5.6, 11.8, 0.62, "Balanced coverage: 20 suppliers per region, category and supplier profile; 5 per product; 3-4 in every region-category pair. All values are synthetic.", 10, GREEN, True)

    slide = base_slide(prs, "Dynamic supplier scorecard", "Six dimensions are weighted to reflect the buyer's sourcing strategy.", 5)
    weights = [
        ("Quality", 25), ("Delivery performance", 25), ("Financial stability", 15),
        ("Price competitiveness", 15), ("Sustainability", 10), ("Certifications", 10),
    ]
    for i, (label, value) in enumerate(weights):
        y = 1.85 + i * 0.67
        add_text(slide, 0.85, y, 2.6, 0.28, label, 11, DARK, True)
        add_rect(slide, 3.35, y + 0.02, 6.7 * value / 25, 0.25, GREEN if i < 2 else "6A9B7E", GREEN, True)
        add_text(slide, 10.4, y, 1.0, 0.28, f"{value}%", 11, DARK, True)
    add_text(slide, 0.9, 6.15, 11.3, 0.36, "Composite score = sum (dimension score x dimension weight / 100)", 13, GREEN, True, PP_ALIGN.CENTER)
    add_text(slide, 0.9, 6.55, 11.3, 0.25, "All six dimensions use a 0-100 higher-is-better scale; weights must total exactly 100%.", 8, MUTED, False, PP_ALIGN.CENTER)

    slide = base_slide(prs, "Illustrative baseline analysis", "120 balanced synthetic suppliers · default six-dimension weights: 25/25/15/15/10/10. Values recalculated for this release.", 6)
    region_means = frame.groupby("region")["composite_score"].mean().sort_values(ascending=False).round(1).to_dict()
    category_means = frame.groupby("category")["composite_score"].mean().sort_values(ascending=False).round(1).to_dict()
    bar_group(slide, 0.75, 1.9, 5.8, "Average composite score by region", region_means)
    bar_group(slide, 6.85, 1.9, 5.7, "Average composite score by category", category_means, "628DA8")
    avg_score = frame["composite_score"].mean()
    avg_delivery = frame["delivery_score"].mean()
    add_text(slide, 0.85, 6.2, 5.4, 0.35, f"Dataset average composite score: {avg_score:.1f}/100", 12, GREEN, True)
    add_text(slide, 6.9, 6.2, 5.4, 0.35, f"Average delivery score: {avg_delivery:.1f}/100", 12, GREEN, True)

    slide = base_slide(prs, "Application experience", "Seven workspaces guide the buyer from supplier discovery to a documented sourcing decision.", 7)
    items = [
        ("01  Executive dashboard", "Portfolio KPIs, supplier rankings and region/category coverage."),
        ("02  AI procurement advisor", "Sourcing questions grounded in the selected synthetic supplier data."),
        ("03  Supplier evaluation", "Directory, 360-degree profiles, weighted scorecard and comparisons."),
        ("04  Smart sourcing", "Buying constraints, ranked shortlists, decision packs and freshness planning."),
        ("05  Risk intelligence", "Risk watchlist, synthetic predictive model, GDELT headlines, Open-Meteo weather and review queue."),
        ("06  Sustainable sourcing", "Ranked ESG score with adjustable environment/ethics priorities."),
        ("07  Data & reports", "Data quality, file validation, exports and procurement workbook."),
    ]
    for i, (title, body) in enumerate(items):
        col, row = i % 2, i // 2
        card(slide, 0.72 + col * 6.08, 1.75 + row * 1.45, 5.65, 1.12, title, body, GREEN if col == 0 else "628DA8")
    add_text(slide, 0.85, 6.45, 11.7, 0.28, "Use the workspaces in sequence: understand, evaluate, shortlist, verify and document.", 10, MUTED, True, PP_ALIGN.CENTER)

    slide = base_slide(prs, "Risk intelligence: separate from the scorecard", "The assignment names six weighted dimensions and separately discusses risk factors.", 8)
    risks = [
        ("Geopolitical", "Regional instability and trade disruption exposure", "A76D62"),
        ("Climate", "Weather and climate-related disruption exposure", GOLD),
        ("Currency", "Exchange-rate and currency volatility exposure", "628DA8"),
        ("Regulatory", "Food safety, import and compliance exposure", GREEN),
        ("Logistics", "Transport reliability and lead-time exposure", "7D8B84"),
    ]
    for i, (title, body, accent) in enumerate(risks):
        card(slide, 0.72 + (i % 3) * 4.15, 1.85 + (i // 3) * 1.65, 3.8, 1.28, title, body, accent)
    add_text(slide, 0.85, 5.45, 11.7, 0.35, "Risk remains separate from the six-factor scorecard.", 13, GREEN, True, PP_ALIGN.CENTER)
    add_text(slide, 0.95, 5.82, 11.35, 0.7, "Predictive Risk Lab: 120 separate synthetic suppliers, 15 history periods, supplier-level holdout test. Disruption Monitor: GDELT headlines matched to named country/region and Open-Meteo country forecasts. All signals require supplier verification.", 9, MUTED, False, PP_ALIGN.CENTER)

    slide = base_slide(prs, "Five-minute procurement demonstration", "Scenario: a retailer needs to source tomatoes for the next quarter.", 9)
    steps = [
        ("1. Filter", "Choose Vegetables and Tomatoes from the 120-supplier universe."),
        ("2. Establish baseline", "View the default balanced supplier ranking."),
        ("3. Change priorities", "Switch to Quality First or Cost Optimised and observe ranking changes."),
        ("4. Compare", "Compare the leading suppliers across all six dimensions."),
        ("5. Review risk and ESG", "Review the ranked ESG shortlist, supplier risk and recent disruption headlines."),
        ("6. Decide", "Shortlist a supplier and identify a contingency alternative."),
    ]
    for i, (title, body) in enumerate(steps):
        y = 1.72 + i * 0.75
        add_rect(slide, 0.85, y, 0.45, 0.43, GREEN, GREEN, True)
        add_text(slide, 0.85, y + 0.06, 0.45, 0.24, str(i + 1), 12, WHITE, True, PP_ALIGN.CENTER)
        add_text(slide, 1.55, y, 2.05, 0.28, title, 11, DARK, True)
        add_text(slide, 3.7, y, 8.65, 0.44, body, 9, MUTED)
    add_text(slide, 0.9, 6.45, 11.5, 0.3, "Supplier values and scenarios are synthetic. News headlines are external signals, not verified supplier incidents.", 9, GREEN, True)

    slide = base_slide(prs, "Technical architecture", "Lightweight implementation designed for a fast, portable academic prototype.", 10)
    layers = [
        ("User interface", "Streamlit responsive web application"),
        ("Analytics layer", "Pandas  •  NumPy  •  Plotly"),
        ("Decision logic", "Six-factor scorecard  •  ESG ranking  •  Sourcing gates  •  Freshness planning"),
        ("Predictive risk", "Logistic regression  •  15-period separate demo panel  •  Supplier-level holdout"),
        ("Data layer", "120-row supplier CSV  •  Independent 120-supplier validation history"),
        ("External services", "GDELT news  •  Open-Meteo weather  •  Optional Gemini/OpenAI API"),
        ("Deployment", "Streamlit Community Cloud  •  GitHub Codespaces for development"),
    ]
    for i, (label, value) in enumerate(layers):
        y = 1.7 + i * 0.76
        add_rect(slide, 1.0, y, 11.2, 0.58, PALE if i % 2 == 0 else WHITE, LINE, True)
        add_text(slide, 1.25, y + 0.14, 2.15, 0.24, label, 10, GREEN, True)
        add_text(slide, 3.55, y + 0.14, 8.25, 0.24, value, 9, INK)
    
    slide = base_slide(prs, "Validation, limitations and responsible use", "The prototype supports structured decisions; it does not replace supplier due diligence.", 11)
    card(slide, 0.75, 1.85, 3.8, 1.8, "What is validated", "120 core suppliers: 20 per region/category/profile, 5 per product. Separate synthetic risk history uses supplier-level holdout evaluation.", GREEN)
    card(slide, 4.75, 1.85, 3.8, 1.8, "What is live", "GDELT news headlines and Open-Meteo three-day forecasts. Country/region matches and weather thresholds prompt verification.", GOLD)
    card(slide, 8.75, 1.85, 3.8, 1.8, "What is not claimed", "No audited supplier financials, exact farm/route weather, confirmed supplier impact or validated real-world model accuracy.", "A76D62")
    card(slide, 0.75, 4.05, 11.8, 1.45, "What Phase 3 needs", "Real time-stamped financial, delivery, quality, shipment and temperature records for genuine model training and out-of-time validation.")
    add_text(slide, 0.85, 6.2, 11.6, 0.5, "Before a real purchase, validate food safety, certification authenticity, capacity, contracts and current delivery conditions.", 10, GREEN, True, PP_ALIGN.CENTER)

    slide = base_slide(prs, "AI use disclosure", "Complete this before submission, in line with the assignment brief.", 12)
    card(slide, 0.8, 1.9, 11.75, 3.4, "Required disclosure", "State the AI tools actually used, the tasks they supported, how facts and figures were verified, and confirm that the group's analysis, judgments and recommendations are its own.", GREEN)
    add_text(slide, 1.0, 5.7, 11.3, 0.65, "Group members should review and edit the disclosure so it accurately reflects the tools and work actually used.", 10, MUTED, False, PP_ALIGN.CENTER)

    prs.save(PPTX_PATH)


if __name__ == "__main__":
    data = supplier_data()
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    data.to_csv(data_dir / "suppliers.csv", index=False)
    phase3_history = build_phase3_validation_csv()
    build_docx(data)
    build_pptx(data)
    print(
        f"Created suppliers.csv, phase3_validation_history.csv, {DOCX_PATH.name} and {PPTX_PATH.name} "
        f"using {len(data)} balanced synthetic suppliers and {len(phase3_history)} separate Phase 3 history rows."
    )
