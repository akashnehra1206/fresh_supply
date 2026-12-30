# Streamlit + MySQL end-to-end validation

This test exercises the real Streamlit interface against the Codespaces MySQL development databases. It uploads the four linked procurement CSVs, saves them through the UI, stops the Streamlit process, starts a fresh process, loads the saved records again, and switches the application to **Workspace data** mode.

## Prerequisites

Use the repository's configured Codespaces dev container. Its startup process creates the disposable MySQL 8.4 service, applies the control-plane and tenant migrations, and provides the development-only connection variables.

The test requires:

- `FRESH_SUPPLY_CONTROL_DATABASE_URL`
- `FRESH_SUPPLY_TENANT_DB_URL_CODESPACES_DEVELOPMENT`
- The tenant schema already migrated in `fresh_supply_tenant_codespaces`
- Python dependencies from `fresh_supply_project/requirements.txt`
- Playwright with Chromium

Install the browser test dependency once:

```bash
python -m pip install playwright
python -m playwright install chromium
```

## Run the test

From the repository's `fresh_supply_project` directory:

```bash
FRESH_SUPPLY_RUN_BROWSER_E2E=true pytest tests/e2e/test_streamlit_mysql_e2e.py -q
```

The test starts and stops its own Streamlit processes on a free local port. It uses a uniquely named synthetic supplier and removes its test rows from the development tenant database after the test finishes.

## What the test verifies

1. The Codespaces development identity resolves to its seeded owner membership and restricted tenant database.
2. The four procurement files pass the app's cross-table validation.
3. The Streamlit **Save validated procurement data** action writes supplier, PO, receipt and inspection records to MySQL.
4. A new Streamlit process can read those records after the original process is stopped.
5. The **Load saved development data** action repopulates the preview, and **Workspace data** mode becomes available.

This is a development/CI test only. Use synthetic or anonymised records. It does not provision hosted infrastructure, change the production Streamlit app, or authorise merging into `main`.
