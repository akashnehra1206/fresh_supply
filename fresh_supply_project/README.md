# Fresh Supply | Procurement Intelligence Platform

Fresh Supply is an academic procurement decision-support prototype for exploring supplier capability, sourcing concentration, sustainability indicators and illustrative supply-chain risk scenarios.

## Version 2.0 experience

The Streamlit application includes:

- **Executive cockpit** — portfolio KPIs, supplier leaders, regional coverage, risk mix and review signals.
- **Supplier 360°** — detailed supplier profile, six-dimension radar chart, model score explanation, operating indicators and risk-factor profile.
- **Supplier directory** — searchable, filterable supplier universe with Excel export.
- **Smart scorecard** — six adjustable weights, four presets, ranking movements and exports.
- **Supplier comparison** — side-by-side capability radar chart for up to four suppliers.
- **Scenario simulator** — illustrative supplier unavailability, price shock, delivery decline and risk increase scenarios.
- **Risk intelligence** — portfolio risk by region and exposure driver, with a prioritised risk register.
- **Sustainable sourcing** — sustainability and carbon-intensity exploration with synthetic indicator filters.
- **Data quality & imports** — completeness checks and preview-only validation for uploaded CSV or Excel supplier files.
- **Reports centre** — consolidated Excel workbook with rankings, risk register, sustainability view, scoring configuration and data notes.

## Data and decision integrity

All records and attributes in the bundled dataset are synthetic and generated for demonstration. Supplier names, scores, delivery metrics, carbon values, certificates and risk indicators are not real supplier disclosures, audited ESG information, live geopolitical intelligence or verified industry statistics.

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

Scenario simulations use explicit illustrative assumptions. They are not forecasts, price elasticity estimates or statements about actual supplier capacity.

Uploaded files are validated and previewed only. They do not replace the bundled dataset or persist across sessions.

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
├── data/
│   └── suppliers.csv
├── src/
│   ├── __init__.py
│   ├── data_generator.py
│   └── scoring.py
└── tests/
    └── test_scoring.py
```

## Version 3.0 decision-support workflows

The application now also includes:

- **Smart sourcing studio** — buyer-defined eligibility gates for category/product, maximum risk exposure, minimum quality/delivery and optional positive compliance indicators. Eligible suppliers are ranked using the active six-dimension scorecard. A JSON decision pack captures the criteria, shortlist evidence and required human checks. It is not an award approval.
- **Perishability planner** — user-entered demand, remaining shelf life, transit time and target cover are combined with synthetic supplier average-delay indicators. The app calculates expected arrival, remaining shelf life, freshness buffer and illustrative cover gap.
- **Risk watchlist** — a configurable rule-based review queue based on risk score, on-time indicator, average delay and synthetic compliance flags. This is not machine-learning prediction and does not use live external risk feeds.
- **Document intelligence** — locally extracts text from searchable PDFs, DOCX, TXT, Markdown and CSV. AI analysis is only sent after an explicit user confirmation. Scanned image-only PDFs are not OCR processed.
- **AI action explanations** — Gemini or optional OpenAI can explain a shortlist, draft mitigation actions and review supplier documents using supplied evidence.

### Important modelling boundaries

No historical demand, sales, inventory, actual shelf-life, temperature log or supplier lead-time series is included. The perishability planner is therefore a transparent what-if calculator using assumptions entered by the user, not a statistical demand forecast or spoilage prediction.

The watchlist is rule-based. Calling it predictive AI would be misleading until time-stamped historical data and a validated forecasting/risk model exist.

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
