from __future__ import annotations

import asyncio
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
import requests
from sqlalchemy import delete
from sqlalchemy.orm import Session

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.persistence import (  # noqa: E402
    AuditEvent,
    GoodsReceipt,
    ImportBatch,
    PurchaseOrderLine,
    QualityInspection,
    SupplierRecord,
    create_database_engine,
    load_procurement_tables,
)


TENANT_ID = "codespaces-development"
ACTOR_ID = "00000000-0000-0000-0000-000000000001"
BASE_URL = "http://127.0.0.1"


def _runtime_config() -> tuple[str, str]:
    run_browser_e2e = os.getenv("FRESH_SUPPLY_RUN_BROWSER_E2E", "").strip().lower()
    if run_browser_e2e not in {"1", "true", "yes"}:
        pytest.skip("Set FRESH_SUPPLY_RUN_BROWSER_E2E=true to run the real-browser test.")
    control_url = os.getenv("FRESH_SUPPLY_CONTROL_DATABASE_URL", "").strip()
    tenant_url = os.getenv("FRESH_SUPPLY_TENANT_DB_URL_CODESPACES_DEVELOPMENT", "").strip()
    if not control_url or not tenant_url:
        pytest.skip(
            "The Streamlit/MySQL browser test requires the Codespaces control-plane "
            "and restricted tenant database URLs."
        )
    return control_url, tenant_url


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_streamlit(tmp_path: Path, name: str) -> tuple[subprocess.Popen[Any], Any, str, Path]:
    port = _free_port()
    log_path = tmp_path / f"streamlit-{name}.log"
    log_handle = log_path.open("w", encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "FRESH_SUPPLY_ENABLE_PERSISTENCE": "true",
            "FRESH_SUPPLY_AUTH_MODE": "development",
            "FRESH_SUPPLY_ENVIRONMENT": "codespaces",
            "FRESH_SUPPLY_TENANT_ID": TENANT_ID,
            "FRESH_SUPPLY_ACTOR_ID": ACTOR_ID,
        }
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "app.py",
            "--server.headless=true",
            "--server.address=127.0.0.1",
            f"--server.port={port}",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        text=True,
    )
    url = f"{BASE_URL}:{port}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            log_handle.flush()
            raise RuntimeError(
                f"Streamlit exited before becoming healthy. Log: {log_path}\n"
                f"{log_path.read_text(encoding='utf-8', errors='replace')}"
            )
        try:
            response = requests.get(f"{url}/_stcore/health", timeout=2)
            if response.ok:
                return process, log_handle, url, log_path
        except requests.RequestException:
            pass
        time.sleep(1)
    _stop_streamlit(process, log_handle)
    raise TimeoutError(
        f"Streamlit did not become healthy within 90 seconds. Log: {log_path}\n"
        f"{log_path.read_text(encoding='utf-8', errors='replace')}"
    )


def _stop_streamlit(process: subprocess.Popen[Any] | None, log_handle: Any | None) -> None:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
    if log_handle is not None and not log_handle.closed:
        log_handle.close()


def _fixture_files(run_id: str) -> tuple[list[dict[str, Any]], str, dict[str, str]]:
    supplier_id = f"SUP-E2E-{run_id}"
    po_id = f"PO-E2E-{run_id}"
    receipt_id = f"GR-E2E-{run_id}"
    inspection_id = f"QI-E2E-{run_id}"
    supplier_name = f"Fresh Farms E2E {run_id}"

    sources = [
        (
            "suppliers",
            "supplier_id,supplier_name,country,state,district,city,latitude,longitude\n"
            f"{supplier_id},{supplier_name},India,Uttar Pradesh,Agra,Agra,27.18,78.01\n",
        ),
        (
            "purchase-orders",
            "purchase_order_id,po_line_id,supplier_id,category,product,order_date,"
            "promised_delivery_date,quantity_ordered,unit_price,currency,unit\n"
            f"{po_id},1,{supplier_id},Vegetables,Tomatoes,2026-12-01,2026-12-04,100,30,INR,kg\n",
        ),
        (
            "goods-receipts",
            "receipt_id,purchase_order_id,po_line_id,receipt_date,quantity_received\n"
            f"{receipt_id},{po_id},1,2026-12-04,100\n",
        ),
        (
            "quality-inspections",
            "inspection_id,receipt_id,inspection_date,quantity_inspected,quantity_accepted,"
            "quantity_rejected,grade,defect_notes\n"
            f"{inspection_id},{receipt_id},2026-12-04,100,95,5,A,\n",
        ),
    ]
    files = [
        {
            "name": f"fresh-supply-{kind}-{run_id}.csv",
            "mimeType": "text/csv",
            "buffer": content.encode("utf-8"),
        }
        for kind, content in sources
    ]
    identifiers = {
        "supplier_id": supplier_id,
        "po_id": po_id,
        "receipt_id": receipt_id,
        "inspection_id": inspection_id,
        "supplier_name": supplier_name,
    }
    return files, supplier_name, identifiers


async def _upload_and_save(
    url: str,
    files: list[dict[str, Any]],
    streamlit_log_path: Path,
) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page()
            await page.goto(url, wait_until="domcontentloaded")
            nav = page.locator('[data-testid="stSidebar"]')
            await nav.get_by_text(re.compile(r"07\s+Data\s*&\s*Reports")).click()
            await page.get_by_text("Upload the four linked files", exact=False).wait_for(
                timeout=30_000
            )

            for index, file_payload in enumerate(files):
                await page.locator('input[type="file"]').nth(index).set_input_files(
                    file_payload
                )

            validation_success = page.get_by_text(
                "All four files passed cross-table validation.", exact=False
            )
            try:
                await validation_success.wait_for(timeout=30_000)
            except Exception as exc:
                visible_text = await page.locator("body").inner_text()
                log_text = (
                    streamlit_log_path.read_text(encoding="utf-8", errors="replace")
                    if streamlit_log_path.exists()
                    else "<Streamlit log file is missing>"
                )
                raise AssertionError(
                    "The four procurement files did not pass validation. "
                    f"Visible app text:\\n{visible_text[-5000:]}\\n"
                    f"Streamlit server log:\\n{log_text[-8000:]}"
                ) from exc
            save_button = page.get_by_role(
                "button", name="Save validated procurement data"
            )
            await save_button.wait_for(state="visible", timeout=15_000)
            assert await save_button.is_enabled(), (
                "The development tenant did not resolve to a write-enabled role."
            )
            await save_button.click()
            save_confirmation = page.get_by_text(
                re.compile(r"Saved [0-9]+ procurement records|This exact dataset was already saved")
            )
            try:
                await save_confirmation.wait_for(timeout=20_000)
            except Exception as exc:
                visible_text = await page.locator("body").inner_text()
                log_text = (
                    streamlit_log_path.read_text(encoding="utf-8", errors="replace")
                    if streamlit_log_path.exists()
                    else "<Streamlit log file is missing>"
                )
                raise AssertionError(
                    "Streamlit did not show a successful MySQL save confirmation. "
                    f"Visible app text:\\n{visible_text[-5000:]}\\n"
                    f"Streamlit server log:\\n{log_text[-10000:]}"
                ) from exc
        finally:
            await browser.close()


async def _load_after_restart(url: str) -> None:
    from playwright.async_api import async_playwright, expect

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page()
            await page.goto(url, wait_until="domcontentloaded")

            # This selector is only rendered when the app can read the saved tenant data.
            workspace_data = page.get_by_role("radio", name="Workspace data")
            await workspace_data.wait_for(timeout=30_000)

            nav = page.locator('[data-testid="stSidebar"]')
            await nav.get_by_text(re.compile(r"07\s+Data\s*&\s*Reports")).click()
            load_button = page.get_by_role(
                "button", name="Load saved development data"
            )
            await load_button.wait_for(state="visible", timeout=15_000)
            await load_button.click()

            # Verify the metrics populated from MySQL after a new app process
            # has been started. Metrics are accessible DOM elements, unlike the
            # virtualised supplier table.
            expected_counts = {
                "Suppliers": "1",
                "PO lines": "1",
                "Receipts": "1",
                "Inspections": "1",
            }
            for label, expected in expected_counts.items():
                metric = page.locator('[data-testid="stMetric"]').filter(
                    has=page.get_by_text(label, exact=True)
                )
                value = metric.locator('[data-testid="stMetricValue"]')
                await expect(value).to_have_text(expected, timeout=15_000)

            await page.get_by_role("radio", name="Workspace data").click()
            await page.get_by_text(
                "Source: saved tenant procurement records", exact=True
            ).wait_for(timeout=15_000)
            sidebar_metric = page.locator(
                '[data-testid="stSidebar"] [data-testid="stMetric"]'
            ).filter(
                has=page.get_by_text("Supplier/product records", exact=True)
            )
            await expect(
                sidebar_metric.locator('[data-testid="stMetricValue"]')
            ).to_have_text("1", timeout=15_000)
        finally:
            await browser.close()


def _wait_for_mysql_rows(
    tenant_url: str,
    identifiers: dict[str, str],
    streamlit_log_path: Path,
) -> None:
    engine = create_database_engine(tenant_url)
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            tables = load_procurement_tables(engine, tenant_id=TENANT_ID)
            suppliers = tables["suppliers"]
            if (
                suppliers["supplier_id"].astype(str).eq(identifiers["supplier_id"]).any()
                and tables["purchase_orders"]["purchase_order_id"]
                .astype(str)
                .eq(identifiers["po_id"])
                .any()
                and tables["goods_receipts"]["receipt_id"]
                .astype(str)
                .eq(identifiers["receipt_id"])
                .any()
                and tables["quality_inspections"]["inspection_id"]
                .astype(str)
                .eq(identifiers["inspection_id"])
                .any()
            ):
                return
            time.sleep(1)
        log_text = (
            streamlit_log_path.read_text(encoding="utf-8", errors="replace")
            if streamlit_log_path.exists()
            else "<Streamlit log file is missing>"
        )
        raise AssertionError(
            "The Streamlit save confirmation appeared but all four linked rows "
            f"were not found in MySQL. Streamlit server log:\\n{log_text[-10000:]}"
        )
    finally:
        engine.dispose()


def _cleanup_test_rows(tenant_url: str, identifiers: dict[str, str]) -> None:
    engine = create_database_engine(tenant_url)
    try:
        with Session(engine) as session, session.begin():
            supplier = session.get(
                SupplierRecord, (TENANT_ID, identifiers["supplier_id"])
            )
            batch_id = supplier.last_import_batch_id if supplier is not None else None
            if batch_id:
                session.execute(
                    delete(AuditEvent).where(
                        AuditEvent.tenant_id == TENANT_ID,
                        AuditEvent.batch_id == batch_id,
                    )
                )
            session.execute(
                delete(QualityInspection).where(
                    QualityInspection.tenant_id == TENANT_ID,
                    QualityInspection.inspection_id == identifiers["inspection_id"],
                )
            )
            session.execute(
                delete(GoodsReceipt).where(
                    GoodsReceipt.tenant_id == TENANT_ID,
                    GoodsReceipt.receipt_id == identifiers["receipt_id"],
                )
            )
            session.execute(
                delete(PurchaseOrderLine).where(
                    PurchaseOrderLine.tenant_id == TENANT_ID,
                    PurchaseOrderLine.purchase_order_id == identifiers["po_id"],
                )
            )
            session.execute(
                delete(SupplierRecord).where(
                    SupplierRecord.tenant_id == TENANT_ID,
                    SupplierRecord.supplier_id == identifiers["supplier_id"],
                )
            )
            if batch_id:
                session.execute(
                    delete(ImportBatch).where(
                        ImportBatch.tenant_id == TENANT_ID,
                        ImportBatch.batch_id == batch_id,
                    )
                )
    finally:
        engine.dispose()


def test_streamlit_mysql_import_survives_full_app_restart(tmp_path: Path) -> None:
    """Upload through Streamlit, persist to MySQL, restart, and reload the records."""
    _, tenant_url = _runtime_config()
    run_id = uuid.uuid4().hex[:10]
    files, supplier_name, identifiers = _fixture_files(run_id)
    first_process = second_process = None
    first_log = second_log = None

    try:
        first_process, first_log, first_url, first_log_path = _start_streamlit(
            tmp_path, "before-restart"
        )
        asyncio.run(_upload_and_save(first_url, files, first_log_path))
        _wait_for_mysql_rows(tenant_url, identifiers, first_log_path)

        # A fresh process and browser session prove that the database, not
        # Streamlit session state, is the source of truth.
        _stop_streamlit(first_process, first_log)
        first_process = first_log = None

        second_process, second_log, second_url, _ = _start_streamlit(
            tmp_path, "after-restart"
        )
        asyncio.run(_load_after_restart(second_url))
    finally:
        _stop_streamlit(first_process, first_log)
        _stop_streamlit(second_process, second_log)
        _cleanup_test_rows(tenant_url, identifiers)
