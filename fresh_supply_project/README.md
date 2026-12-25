# Fresh Supply Analytics Intelligence Centre

A local-first, responsive procurement decision-support prototype for a fresh produce supply chain. The application uses a reproducible synthetic dataset of 120 fictional suppliers across six regions and six product categories.

## What is included

- Executive dashboard
- Supplier directory with filters and Excel export
- Configurable six-dimension weighted supplier scorecard
- Four sourcing weight presets and custom weights
- Supplier comparison with radar chart
- Sustainable sourcing filters
- Separate supplier risk intelligence view
- Reproducible synthetic data generator
- Basic automated tests

## Important academic and data-integrity notes

All supplier names, supplier scores, operational indicators, emissions values, certifications and risk indicators are synthetic and generated for demonstration. They are not real supplier disclosures, audited ESG information, live geopolitical intelligence or verified industry statistics.

The scorecard has six dimensions:
1. Quality
2. Delivery performance
3. Financial stability
4. Price competitiveness
5. Sustainability
6. Certifications

Supplier risk is assessed separately using five illustrative exposure factors: geopolitical, climate, currency, regulatory and logistics risk. Risk is not silently added as a seventh weighted scorecard dimension.

The default score is:
`sum(dimension_score * dimension_weight / 100)`

All six dimension scores are on a 0-100 higher-is-better scale. The six weights must total exactly 100%.

## Run locally (Windows)

1. Install Python 3.10 or newer.
2. Extract this ZIP.
3. Open a terminal in the extracted `fresh_supply_project` folder.
4. Create and activate a virtual environment:

```powershell
py -m venv .venv
.venv\Scripts\activate
```

5. Install dependencies:

```powershell
pip install -r requirements.txt
```

6. Run the application:

```powershell
streamlit run app.py
```

Open `http://localhost:8501`.

## Regenerate synthetic supplier data

```powershell
python -m src.data_generator
```

This writes `data/suppliers.csv` using a fixed seed for reproducibility.

## Run tests

```powershell
pytest -q
```

## Free online deployment

1. Create a GitHub repository and upload the project files.
2. Sign in to Streamlit Community Cloud using GitHub.
3. Create a new app, select the repository, branch and `app.py`.
4. Deploy and copy the generated public URL.
5. Open the URL in a private/incognito browser and test on both laptop and phone.

Free hosting availability, sleep behaviour and resource limits are controlled by the hosting provider and may change. Deployment is not included in this ZIP and must be completed and verified separately.

## Suggested five-minute demonstration

1. Open Executive dashboard and explain the supplier universe.
2. Filter the Supplier directory to Vegetables and one or more regions.
3. Open Dynamic scorecard, select Cost optimised, then Quality first.
4. Explain the resulting ranking changes.
5. Compare two or three suppliers.
6. Apply ESG filters.
7. Open Risk intelligence and explain the separate risk layer.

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
