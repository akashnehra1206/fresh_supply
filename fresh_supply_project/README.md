# Fresh Supply | Procurement Intelligence Platform

Fresh Supply is an academic procurement decision-support prototype built around a practical buyer question: **which supplier should we investigate for this order, and what must we verify before selecting them?**

It is designed to help a procurement team move from a broad supplier universe to a comparable shortlist, check commercial and operational fit, understand exposure, and keep a record of the evidence and checks behind a sourcing decision. It supports screening and discussion; it does not replace an RFQ, supplier audit, negotiation or approval process.

## Prototype workspaces

The Streamlit application is organised into seven focused workspaces:

- **Executive Dashboard** — portfolio KPIs, supplier leaders, regional coverage, risk mix and review signals.
- **AI Procurement Advisor** — grounded sourcing Q&A and document intelligence, with clear limits on synthetic data and human review.
- **Supplier Evaluation** — supplier directory and profiles, six-dimension weighted scorecard, ranking movements and side-by-side comparisons.
- **Smart Sourcing** — eligibility-based supplier shortlisting, decision-pack export and a fresh-produce perishability what-if planner.
- **Risk Intelligence** — supplier risk watchlist, a separate synthetic-history predictive risk lab, portfolio exposure analysis, illustrative scenarios, supplier-linked news signals and country-level weather forecasts with an in-app review queue.
- **Sustainable Sourcing** — a ranked ESG view that blends environmental and ethical-sourcing indicators, with adjustable priorities and transparent filters.
- **Data & Reports** — data completeness checks, preview-only imports and a consolidated procurement workbook.

Related tools are grouped under each workspace so the prototype remains focused and easy to demonstrate.

## How the prototype creates procurement value

Fresh Supply is intended to support five practical jobs:

1. **Screen a broad supplier universe.** Apply one six-dimension scorecard and buyer-defined gates to create a consistent starting shortlist.
2. **Check buying fit before outreach.** Review synthetic indicative price, minimum order, monthly capacity, lead time, delivery and cold-chain indicators. This helps identify questions to resolve with suppliers before an RFQ or negotiation.
3. **Protect fresh-produce availability.** Use buyer-entered demand, shelf-life and transit assumptions, synthetic supplier delays and a configurable cold-chain quality-loss allowance to test the remaining freshness buffer.
4. **Prepare for disruption.** Review GDELT news headlines matched only when a supplier country or region is named in the headline, combine these with Open-Meteo country-level forecasts, and manage potential exposure in the in-app review queue.
5. **Explain and document a decision.** Use AI to explain evidence and trade-offs, then export a shortlist/decision pack and complete the required human checks.

### Recommended buyer workflow

1. Start with **Executive Dashboard** to understand supplier coverage, performance and exposure.
2. Open **Supplier Evaluation** and use the weighted scorecard to set priorities. Keep the weights at 100%.
3. Open **Smart Sourcing**, select a product, then apply quality, delivery, risk and optional commercial constraints.
4. Compare the best candidates and inspect their supplier profiles.
5. For perishable products, use **Perishability planner** to test shelf-life and transit assumptions.
6. Review the disruption news signals, supplier-risk and ESG rankings, ask the AI Advisor to explain trade-offs, and export the decision pack.
7. Before a real award, obtain current quotations and verify capacity, delivery commitments, certificates, food safety, traceability, cold-chain arrangements and contract terms.

### Balanced 120-supplier synthetic universe

The application generates **120 reproducible fictional supplier records** using a stratified design. The sample deliberately keeps the assignment's requested size while broadening the supplier mix. It covers all 6 regions and all 6 categories, with exactly 20 suppliers in each region and category; all 24 product types appear exactly 5 times; all 6 supplier profiles appear exactly 20 times. Every one of the 36 region-category combinations has 3 or 4 suppliers. This gives breadth without inflating the supplier count. The data includes:

- Supplier performance: quality, delivery, financial stability, price competitiveness, sustainability and certification scores.
- Commercial fit: illustrative USD/kg price, minimum order quantity, monthly capacity and payment terms.
- Operating fit: lead time, on-time indicator, order fill rate, rejection rate, average delay and contract flexibility.
- Freshness and evidence: cold-chain and traceability indicators, food-safety and ethical-labour flags.
- Risk and sustainability: separate geopolitical, climate, currency, regulatory and logistics exposures, plus carbon intensity.

The supplier profiles create trade-offs, such as service leaders, cost-efficient suppliers, quality specialists, sustainable producers, growing suppliers and higher-exposure suppliers. The data is deterministic for repeatable demonstrations. The 120-row design balances every main dimension: six regions × six categories, 24 products, and six supplier archetypes. Supplier performance attributes are generated independently around those strata, creating varied trade-offs rather than implying that every supplier has the same strengths.

The indicative prices are product-level synthetic reference values, not live market quotations or landed costs. Capacity, service, delay, certifications, compliance, carbon and risk values are also synthetic. The app does not measure actual procurement savings, service improvements or ROI because no real transaction or outcome history is available.

## Data and decision integrity

All records and attributes are synthetic and generated for demonstration. When the bundled CSV is missing, outdated or does not contain exactly 120 records with the required procurement fields, the app generates the balanced 120-record dataset in memory using a fixed seed. Supplier names, scores, indicative prices, capacity, delivery metrics, carbon values, certificates and risk indicators are not real supplier disclosures, audited ESG information, live geopolitical intelligence or verified industry statistics.

The scorecard has six dimensions:
1. Quality
2. Delivery performance
3. Financial stability
4. Price competitiveness
5. Sustainability
6. Certifications

The composite score is the weighted sum of the six 0–100 higher-is-better dimensions:

`sum(dimension_score * dimension_weight / 100)`

Weights must total exactly 100%. Supplier risk remains a separate exposure layer and is not silently added as a seventh scorecard dimension.

The separate ESG ranking blends an environmental score (70% synthetic sustainability indicator and 30% relative carbon performance) with an ethical-sourcing score (70% synthetic ethical-labour indicator and 30% certification score). The default blend gives environmental performance 60% weight and ethical sourcing 40%; buyers can change that balance. Carbon performance is normalised within the selected comparison group, so category-level comparisons are preferable. This ESG ranking is separate from the six-dimension supplier scorecard.

Scenario simulations use explicit illustrative assumptions. They are not forecasts, price elasticity estimates or statements about actual supplier capacity.

The general supplier-universe upload remains validation-preview-only and does not replace the bundled synthetic dataset. The linked procurement import has a separate development-only MySQL persistence path described below.

## Real-data onboarding (pilot)

The Data & Reports workspace includes a first real-data intake path. It is designed to replace assumed supplier performance with evidence from a buyer's own operating records.

### Linked supplier transaction records

The app downloads four CSV templates that reflect the way real procurement records are stored:

1. **Supplier master:** one row per supplier, including a stable supplier ID and optional location.
2. **Purchase orders:** one row per PO line, with product, promised date, ordered quantity, PO unit price, currency and unit.
3. **Goods receipts:** one row per receipt event. Multiple partial deliveries can refer to the same PO line.
4. **Quality inspections:** one row per inspection event, linked to a receipt. Multiple inspections can refer to one receipt.

The app validates the relationships across supplier ID, purchase-order ID + PO-line ID, and receipt ID before calculating anything. For each supplier/product it derives received-quantity-weighted on-time delivery, order fill rate, accepted-versus-inspected quality, rejection rate, average delay and lead time, and a received-quantity-weighted purchase-order price.

The performance preview reports the number of suppliers, PO lines, receipts and inspections supporting the metrics. Purchase-order price is not invoice-verified final cost. An uninspected delivery remains missing from the quality score rather than being assigned an assumed score. A supplier with no delivery history remains unrated for delivery and quality.

Templates are available in **Data & Reports → Data quality & imports**:
- `fresh_supply_supplier_master_template.csv`
- `fresh_supply_purchase_orders_template.csv`
- `fresh_supply_goods_receipts_template.csv`
- `fresh_supply_quality_inspections_template.csv`

In the current development branch, the four linked procurement tables can be saved to and loaded from a disposable MySQL 8.4 database in GitHub Codespaces. Imports are transactional, duplicate file payloads are detected by a content fingerprint, and each import creates a batch-history and audit record. The derived real supplier performance now also powers **Workspace data** mode in the Executive Dashboard and Supplier Evaluation workspaces. After saving an import, choose **Workspace data** in the sidebar. The app reloads the active tenant's saved records from its own MySQL database.

In Codespaces, persistence uses two MySQL databases on the disposable MySQL 8.4 service:
- **Control plane:** `fresh_supply_dev`, accessed by the `fresh_supply_app` user.
- **Development tenant:** `fresh_supply_tenant_codespaces`, accessed by the restricted `fresh_supply_tenant_user` user.

A one-shot Codespaces bootstrap container creates the tenant database and grants that user access only to the tenant database. The Streamlit app does not receive the MySQL root credential. The default tenant connection is supplied by `FRESH_SUPPLY_TENANT_DB_URL_CODESPACES_DEVELOPMENT`; the control-plane URL is `FRESH_SUPPLY_CONTROL_DATABASE_URL`. The fixed development identity is accepted only when `FRESH_SUPPLY_ENVIRONMENT=codespaces`.

The optional Streamlit-native OIDC flow resolves issuer + subject to an identity, then checks active tenant membership in the control plane. The app selects the connection secret reference from the tenant registry and validates that the URL database name and username match the registry before creating the tenant engine. The browser cannot choose a database or provide a connection secret. Owners, admins and procurement managers can import and save procurement data; analysts and viewers are read-only.

**Isolation boundary:** each tenant now has a separate logical MySQL database and restricted MySQL user. This is database/user isolation on a shared MySQL server, not a dedicated server per customer. The control-plane administrator credential is used only by the one-shot development bootstrap or operator provisioning command, never by normal Streamlit requests. The current Codespaces setup uses disposable development passwords and synthetic/anonymised data only. A commercial deployment still needs a managed secret store, TLS/network restrictions, backup/restore drills, credential rotation, operational monitoring and a security review. Do not upload confidential customer data to the public demo.

### Workspace data mode and evidence-aware scoring

The application provides a sidebar data-source selector when saved procurement records exist for the authenticated tenant:

- **Demo dataset:** the original 120-supplier synthetic demonstration dataset and its illustrative features.
- **Workspace data:** the active tenant's persisted supplier, purchase-order, receipt and inspection records.

Workspace data mode currently powers:
- Executive Dashboard
- Supplier Directory
- Supplier 360°
- Smart Scorecard
- Supplier Comparison
- Data & Reports

Other modules (AI Advisor, Smart Sourcing, Risk Intelligence, Predictive Risk Lab, and Sustainable Sourcing) remain in demo mode only and are explicitly gated while Workspace data is selected. They require additional verified inputs such as current quotations and capacity, financial records, certificates, ESG audit data, cold-chain telemetry and confirmed site/route exposure. The app does not blend synthetic values into a customer's real records.

The six existing scorecard weights are retained. For each supplier/product record:
- Quality uses accepted quantity divided by inspected quantity.
- Delivery uses on-time received quantity divided by total received quantity.
- Price competitiveness is a relative peer score calculated only against suppliers with the same category, product, currency and unit, using historical weighted PO price. It is not a live quote or landed cost.
- Financial stability, sustainability and certification scores remain missing until their own evidence sources are connected.
- Missing dimensions are excluded from the score denominator, rather than set to zero.
- The displayed score includes **score coverage**, the share of configured weight backed by observed measures. A record is ranked only when at least 50% of configured weight is supported; otherwise it remains visible but unranked.

This prevents sparse supplier histories from looking as complete or reliable as suppliers with substantial evidence. The 50% threshold is an initial configurable product policy and should be validated with pilot buyers.

### Authentication and tenant access

The app supports optional OIDC login through Streamlit's native `st.login()` and `st.user` APIs. The dependency is installed through `streamlit[auth]`. Google Identity is the documented initial provider; another OIDC provider can be used only if it supplies the required verified email claim.

For a hosted staging app, set these top-level Streamlit secrets (never commit them):

```toml
FRESH_SUPPLY_AUTH_MODE = "oidc"
FRESH_SUPPLY_ENABLE_PERSISTENCE = "true"
FRESH_SUPPLY_CONTROL_DATABASE_URL = "mysql+pymysql://..." 
FRESH_SUPPLY_TENANT_DB_URL_EXAMPLE_RETAILER = "mysql+pymysql://restricted_user:...@db-host:3306/fs_tenant_example_retailer_..."

[auth]
redirect_uri = "https://YOUR-STAGING-APP.streamlit.app/oauth2callback"
cookie_secret = "REPLACE_WITH_A_LONG_RANDOM_SECRET"
client_id = "YOUR_OIDC_CLIENT_ID"
client_secret = "YOUR_OIDC_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

Add the exact redirect URI to the OIDC provider's client configuration. The provider must return `iss`, `sub`, `email`, `email_verified=true` and `exp` claims. Streamlit handles the OIDC flow; Fresh Supply checks token expiry and resolves authorisation using its own tenant membership tables.

Apply the control-plane and default tenant migrations separately (Codespaces runs both from `postStartCommand`): 

```bash
cd fresh_supply_project
alembic upgrade head
alembic -c alembic_tenant.ini upgrade head
```

Then provision a tenant and its first invitation from a trusted operator Codespace:

```bash
cd fresh_supply_project
python scripts/provision_tenant.py \
  --tenant-id example-retailer \
  --tenant-name "Example Retailer" \
  --invite-email "buyer@example.com" \
  --role owner
```

The invited user signs in with the same verified email address. The invitation is claimed once and converted into an active membership. Additional users are invited using the same command with their assigned roles. There is no public self-registration.

Next, create that tenant's separate database and restricted MySQL user. Set `FRESH_SUPPLY_MYSQL_ADMIN_URL` temporarily in the trusted operator Codespace, then run:

```bash
python scripts/provision_tenant_database.py --tenant-id example-retailer
```

The command applies the tenant Alembic migration through the restricted user and writes the generated connection URL to a one-time file under `/tmp` with mode `0600`. Copy the URL into the Codespaces or Streamlit secret store under the exact reference printed by the command. Delete the one-time file after securely storing the secret. The application never receives the MySQL administrator URL.

Roles: `owner`, `admin`, and `procurement_manager` can import and save procurement data; `analyst` and `viewer` can inspect data but cannot upload or save procurement imports.

Codespaces deliberately uses a fixed development identity and tenant instead of OIDC. Streamlit notes that hosted code environments such as Codespaces can restrict OIDC redirects; test the OIDC flow on a local localhost callback or a separately configured Streamlit staging app.

**Isolation boundary:** every tenant procurement database has its own MySQL user, granted privileges only on that tenant database. The control plane stores the database name, username and connection secret reference, never the password. This is logical database isolation on a shared MySQL server; dedicated MySQL instances, managed secret storage, TLS/network restrictions, credential rotation, backup/restore drills and a security review remain necessary before a commercial customer rollout.

### Daily mandi-price benchmarks

The app accepts AGMARKNET/e-NAM daily market-price exports with market, commodity, variety, arrival date and min/modal/max price. These observations provide a wholesale-market reference; they are not a supplier quotation, a retail price or a live exchange tick. Preserve the source unit (commonly INR per quintal) and compare only like-for-like commodity varieties, grades, units, markets and dates.

Official source pages:
- AGMARKNET: https://agmarknet.gov.in/
- e-NAM Agmarknet dashboard: https://enam.gov.in/dashboard/agmarknet
- data.gov.in mandi-price dataset: https://data.gov.in/catalog/current-daily-price-various-commodities-various-markets-mandi

The current flow uses file exports. Do not assume the data.gov.in API is enabled for every resource; confirm API availability and access with the portal before building a production connector.

### Important source boundaries

- Supplier-specific delivery, rejection, accepted quantity, negotiated price, capacity and order history come from the buyer's ERP/procurement records or supplier-submitted updates. There is no public feed that reliably exposes these private facts for arbitrary suppliers.
- Weather and news feeds are external context, not confirmation that a specific supplier, farm, route or shipment is affected.
- Workspace data mode is backed by tenant-specific MySQL records for the supported dashboard and Supplier Evaluation views. Unsupported modules remain gated rather than filling missing fields with demo values.
- Before commercial use, obtain the appropriate data licence and API terms. Open-Meteo's free tier is restricted to non-commercial use; its commercial plans provide a commercial-use licence. IMD also publishes an API portal and its published response to an RTI request states that its APIs were being provided free for non-commercial use. Do not assume either free tier is suitable for a paid Fresh Supply service.

## Run in GitHub Codespaces or locally

1. Open the `fresh_supply_project` folder.
2. Install dependencies:

```bash
python -m pip install -r requirements.txt
```

3. Start the app:

```bash
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```

4. In Codespaces, open the **Ports** panel and use the forwarded address for port 8501.

For local Windows use:

```powershell
streamlit run app.py
```

## MySQL persistence in GitHub Codespaces

The feature branch `feature/tenant-data-foundation` contains a preconfigured Codespaces workspace. It keeps Streamlit as the application framework and starts a disposable MySQL 8.4 service alongside the development container.

1. Open the repository on GitHub and switch to `feature/tenant-data-foundation`.
2. Select **Code → Codespaces → Create codespace on feature/tenant-data-foundation**.
3. Wait for the dev container to finish building. It installs the Python dependencies and applies the Alembic database migration on startup.
4. Start Streamlit from the Codespaces terminal:

```bash
cd fresh_supply_project
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```

5. Open the forwarded port 8501. In **Data & Reports → Data quality & imports**, upload all four linked templates and validate them.
6. Use **Save validated procurement data** to persist the records in the Codespaces MySQL database. Use **Load saved development data** after a restart to retrieve them. Market-price observations have their own save/load controls.

Database migrations can be checked manually from the project directory:

```bash
alembic current
alembic upgrade head
```

The development container installs SQLTools and its MySQL driver. Connect with host `mysql`, port `3306`, database `fresh_supply_dev`, user `fresh_supply_app`, and password `dev_only_password`. These are disposable development credentials for this container only.

Run the tests from the same terminal:

```bash
pytest -q
```

The GitHub Actions workflow starts MySQL 8.4, applies Alembic migrations and runs the persistence integration tests on every feature-branch push and PR. Tests use synthetic records and clean up their tenant-scoped fixtures.

## Regenerate project deliverables

The PowerPoint presentation, Word project documentation and balanced supplier CSV are generated from the same fixed-seed 120-supplier dataset.

From the `fresh_supply_project` directory, install the document-generation packages and run:

```bash
python -m pip install python-docx python-pptx pandas numpy
python scripts/build_deliverables.py
```

This writes:
- `data/suppliers.csv`
- `Fresh_Supply_Group_Assignment_Presentation.pptx`
- `Fresh_Supply_Project_Documentation.docx`

The GitHub Actions workflow `.github/workflows/build-fresh-supply-deliverables.yml` also regenerates and commits these files when the 120-supplier assignment branch is updated.

## Run tests

```bash
pytest -q
```

## Project structure

```text
fresh_supply_project/
├── app.py
├── requirements.txt
├── README.md
├── Fresh_Supply_Project_Documentation.docx
├── Fresh_Supply_Group_Assignment_Presentation.pptx
├── data/
│   ├── suppliers.csv
│   ├── phase3_validation_history.csv
│   └── data_dictionary.csv
├── scripts/
│   └── build_deliverables.py
├── src/
│   ├── __init__.py
│   ├── predictive_risk.py
│   ├── live_intelligence.py
│   ├── data_generator.py
│   ├── scoring.py
│   ├── esg_engine.py
│   ├── disruption_monitor.py
│   ├── ai_advisor.py
│   └── decision_engine.py
└── tests/
    ├── test_scoring.py
    ├── test_esg_and_disruption.py
    └── test_predictive_and_live_intelligence.py
```

## Additional decision-support capabilities

The application now also includes:

- **Smart sourcing studio** — buyer-defined eligibility gates for category/product, maximum risk exposure, minimum quality/delivery and optional positive compliance indicators. Eligible suppliers are ranked using the active six-dimension scorecard. A JSON decision pack captures the criteria, shortlist evidence and required human checks. It is not an award approval.
- **Perishability planner** — buyer-entered demand, remaining shelf life, transit time and target cover are combined with synthetic average-delay indicators and a buyer-controlled cold-chain penalty. The app calculates expected arrival, cold-chain allowance, remaining shelf life, freshness buffer and illustrative cover gap.
- **Risk watchlist** — a configurable rule-based review queue based on risk score, on-time indicator, average delay and synthetic compliance flags. It remains separate from the predictive model.
- **Predictive Risk Lab** — trains a standardised logistic-regression model to estimate a synthetic supplier's probability of deterioration over the next three periods. It uses a supplier-level train/holdout split and reports ROC-AUC, accuracy, precision and recall. Its independent synthetic panel contains 120 fictional suppliers with 15 periods of financial, service, delay, rejection and risk history. It is a model demonstration, not validated supplier-risk intelligence.
- **Integrated disruption monitor** — retrieves recent news from the GDELT DOC API and a three-day weather forecast from Open-Meteo. Headline matching requires a supplier country or region to appear in the headline; weather uses a representative capital/major-city point for each country because exact supplier sites are not available. Potentially matched signals are placed in a session-only review queue with Open/Acknowledged status.
- **Document intelligence** — locally extracts text from searchable PDFs, DOCX, TXT, Markdown and CSV. AI analysis is only sent after an explicit user confirmation. Scanned image-only PDFs are not OCR processed.
- **AI action explanations** — Gemini or optional OpenAI can explain a shortlist, draft mitigation actions and review supplier documents using supplied evidence.

### Important modelling boundaries

No historical demand, sales, inventory, actual shelf-life, temperature log or supplier lead-time series is included. The perishability planner is therefore a transparent what-if calculator using assumptions entered by the user, not a statistical demand forecast or spoilage prediction.

The Phase 3 panel is stored in a **separate file**, `data/phase3_validation_history.csv` (1,800 rows, 120 VAL-prefixed suppliers and 15 periods each). It is generated with a separate seed and is never merged with the main `data/suppliers.csv` supplier directory. The app reads the committed file for the demo and can generate a reproducible fallback if it is absent.

The rule-based watchlist remains a transparent triage queue; the separate Predictive Risk Lab demonstrates a machine-learning workflow using its own synthetic longitudinal validation panel. The panel has 120 fictional suppliers, 15 periods per supplier and a future three-period deterioration label. A supplier-level group split keeps suppliers entirely within training or holdout. The holdout metrics are specific to this synthetic generator and are not evidence of expected performance on real suppliers. Operational use requires real, time-stamped supplier financial, quality and delivery records, a time-based validation design, calibrated thresholds and monitoring for model drift.

The disruption monitor retrieves recent news headlines from the GDELT DOC API and country-level forecasts from Open-Meteo. Headline matching is based on country or region names explicitly appearing in the headline; publisher-country metadata is not used as event location. Weather points represent capital/major-city forecast grids, not exact supplier farms, warehouses or routes. Attention thresholds are prototype review rules, not official weather warnings or proof of supplier impact. News coverage is not proof of an active disruption. Users must verify the article, event date, affected location and supplier impact. Attribute news to the [GDELT Project](https://www.gdeltproject.org/) and forecast data to [Open-Meteo](https://open-meteo.com/).

The smart sourcing studio ranks suppliers using the current composite score and applies explicit eligibility gates. It does not optimise a real multi-objective cost function, confirm supplier capacity or place orders.

The document reviewer extracts and summarises document text. It does not authenticate certificates, give legal advice or verify supplier claims.

For uploaded documents, the user must confirm that they are authorised to send extracted text to the configured AI provider. The application limits file size to 10 MB and extracted text to 18,000 characters. Use synthetic or approved documents for demonstrations.

## Limitations

- Supplier data is synthetic; external supplier systems and live feeds are not connected.
- ESG, food-safety, ethical-labour and certification fields are illustrative flags, not audit evidence.
- This prototype does not approve suppliers, award contracts or replace procurement due diligence.
- Codespaces and other hosted development environments have usage and inactivity limits; the forwarded development app is not permanent production hosting.


## AI Procurement Advisor

The AI Advisor is an optional assistant grounded in the active supplier dataset and scorecard. It can explain rankings, compare suppliers, discuss category shortlists and interpret the separate risk indicators.

- Default provider: Gemini Interactions API using `gemini-4-hydrogen`.
- Optional provider: OpenAI Responses API when an OpenAI key is configured.
- The app sends a compact set of supplier evidence, current score weights and recent chat turns. It does not send the full dataset by default.
- Gemini requests use `store=False`.
- The assistant is instructed to distinguish synthetic data, model output and assumptions. It must not claim live supplier, weather, price, geopolitical or audit information.
- AI recommendations are decision support, not supplier approval or procurement authority. Gemini tool calls are limited to read-only local calculations; no tool can edit supplier records, approve an award or place an order.

### Configure API keys safely in GitHub Codespaces

Do not paste API keys into source files, notebooks, chat messages, screenshots or Git commits.

1. Revoke any API key that has been exposed, then generate a replacement.
2. In GitHub, open **Settings → Codespaces → Codespaces secrets**.
3. Add a secret named `GEMINI_API_KEY` and restrict repository access to `akashnehra1206/fresh_supply`.
4. Optionally add `OPENAI_API_KEY` for the OpenAI provider.
5. Optionally set `GEMINI_MODEL` or `OPENAI_MODEL` as Codespaces secrets to override defaults.
6. Restart or recreate the Codespace so the process receives the updated secrets.
7. Reinstall packages with `python -m pip install -r requirements.txt`.

The Gemini model default is `gemini-4-hydrogen`. The OpenAI model default is `gpt-6.2-sol`; model access depends on the API project and may be changed with `OPENAI_MODEL`.

API usage may incur charges or be subject to provider free-tier quotas and data-handling terms. Use only synthetic or approved data in the academic demo.
