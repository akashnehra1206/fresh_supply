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

## Limitations

- Supplier data is synthetic; external supplier systems and live feeds are not connected.
- ESG, food-safety, ethical-labour and certification fields are illustrative flags, not audit evidence.
- This prototype does not approve suppliers, award contracts or replace procurement due diligence.
- Codespaces and other hosted development environments have usage and inactivity limits; the forwarded development app is not permanent production hosting.
