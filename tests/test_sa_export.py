"""Regression tests for Self-Assessment .xlsx export calculations, pruning, and template links."""

from __future__ import annotations

import io
import openpyxl
import pandas as pd

from backend.sa_export import TEMPLATE_PATH, build_self_assessment_xlsx


def test_template_totals_include_april_and_accounts_formulas_valid() -> None:
    wb = openpyxl.load_workbook(TEMPLATE_PATH, data_only=False)
    ws1 = wb[wb.sheetnames[0]]
    for col in ("E", "F", "Z", "AA", "AB"):
        assert ws1[f"{col}22"].value == f"=SUM({col}8:{col}20)"

    ws2 = wb[wb.sheetnames[1]]
    assert ws2["E140"].value == f"='{ws1.title}'!Q$22"
    assert ws2["F150"].value == "=-SUM(E129:E149)"
    assert ws2["I150"].value == "=-SUM(H129:H149)"


def test_parking_column_refund_netting_and_empty_column_pruning() -> None:
    rows = [
        # April 2025 (row 8) — verifies row 8 is included in row 22 SUM
        ("09/04/2025", "Vodafone", 18.05, "Expense", "BE Phone/Net"),
        ("14/04/2025", "Google Store", 69.30, "Expense", "BE Phone/Net"),
        ("10/04/2025", "BP", 58.54, "Expense", "BE Fuel Purchases"),
        ("17/04/2025", "Dementia UK", 50.00, "Expense", "BE Charity Donation"),
        # June 2025 (row 10) — DVLA MOT/Tax vs Parking separated
        ("06/06/2025", "DVLA", 195.00, "Expense", "BE Car Other - MOT etc"),
        ("10/06/2025", "RingGo", 2.90, "Expense", "BE Parking"),
        # December 2025 (row 16) — Phone refund (10.09) exceeds Dec phone expense (8.00) -> -2.09
        ("24/12/2025", "SMARTY", 8.00, "Expense", "BE Phone/Net"),
        ("23/12/2025", "Vodafone", 10.09, "Income", "BE Phone/Net"),
        ("22/12/2025", "MK Karting", 160.00, "Income", "BE Secondary Salary Wages"),
        # Zero-amount expense row in a mapped category with no non-zero entries should not create a column
        ("16/03/2026", "Active check", 0.00, "Expense", "BE Repairs Zero"),
    ]
    df = pd.DataFrame(
        rows,
        columns=["Date", "Name", "Amount", "Transaction_Type", "Category"],
    )
    settings = {
        "sa_category_map": {
            "BE Fuel Purchases": "Vehicle Expenses > Fuel",
            "BE Parking": "Vehicle Expenses > Parking",
            "BE Car Other - MOT etc": "Vehicle Expenses > Others",
            "BE Repairs Zero": "Vehicle Expenses > Repairs",
            "BE Phone/Net": "Mobile Phone",
            "BE Charity Donation": "Charity Donation",
            "BE Secondary Salary Wages": "Sales",
        }
    }

    xlsx_bytes = build_self_assessment_xlsx(df, settings, financial_year="2025-2026")
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    ws1 = wb[wb.sheetnames[0]]
    ws2 = wb[wb.sheetnames[1]]

    # Expected active expense columns in order:
    # E: Fuel, F: Parking, G: Others, H: Mobile Phone, I: Charity Donation (Repairs omitted because £0)
    assert [ws1[f"{col}7"].value for col in ("E", "F", "G", "H", "I")] == [
        "Fuel",
        "Parking",
        "Others",
        "Phone",
        "Donations",
    ]
    assert ws1["J7"].value is None
    assert ws1["J6"].value is None

    # Vehicle Expenses group spans E6:G6
    assert ws1["E6"].value == "Vehicle Expenses"
    assert "E6:G6" in {str(r) for r in ws1.merged_cells.ranges}

    # Parking (F10) and Others (G10) are separate
    assert ws1["F10"].value == 2.90
    assert ws1["G10"].value == 195.00

    # April charity donation (I8 = 50) is included in I22 =SUM(I8:I20)
    assert ws1["I8"].value == 50.00
    assert ws1["I22"].value == "=SUM(I8:I20)"

    # Mobile Phone Dec (H16) nets 8.00 - 10.09 = -2.09; Apr (H8) = 87.35
    assert ws1["H8"].value == 87.35
    assert ws1["H16"].value == -2.09

    # Income: only Sales has figures (160.00 in Dec row 38); 'other' & 'website' omitted
    assert ws1["E29"].value == "Sales"
    assert ws1["E38"].value == 160.00
    assert ws1["F29"].value is None
    assert ws1["F38"].value is None
    assert ws1["G29"].value is None
    assert ws1["D38"].value == "=SUM(E38:E38)"
    assert ws1["D8"].value == "=SUM(E8:I8)"

    # Capital items table (I29:N37) preserved
    assert ws1["I29"].value == "Capital Items Purchased in year ended:"
    assert ws1["N37"].value == "=SUM(N33:N36)"

    # Sheet 2 (Accounts) tracks only the 5 active expense columns & has no #REF!
    assert [ws2[f"A{r}"].value for r in range(129, 134)] == [
        "Fuel",
        "Parking",
        "Others",
        "Phone",
        "Donations",
    ]
    assert [ws2[f"E{r}"].value for r in range(129, 134)] == [
        f"='{ws1.title}'!E$22",
        f"='{ws1.title}'!F$22",
        f"='{ws1.title}'!G$22",
        f"='{ws1.title}'!H$22",
        f"='{ws1.title}'!I$22",
    ]
    assert ws2["A134"].value is None
    assert ws2["E134"].value is None
    assert ws2["F150"].value == "=-SUM(E129:E133)"


def test_nan_amount_and_formula_like_custom_heading_safe() -> None:
    df = pd.DataFrame(
        [
            ("01/05/2025", "Bad Row", "not-a-number", "Expense", "Misc"),
            ("02/05/2025", "Good Row", 12.50, "Expense", "Misc"),
        ],
        columns=["Date", "Name", "Amount", "Transaction_Type", "Category"],
    )
    settings = {"sa_category_map": {"Misc": '=HYPERLINK("http://evil","bad")'}}

    xlsx_bytes = build_self_assessment_xlsx(df, settings, financial_year="2025-2026")
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    ws1 = wb[wb.sheetnames[0]]
    ws2 = wb[wb.sheetnames[1]]

    assert ws1["E9"].value == 12.50
    assert str(ws1["E7"].value).startswith("'")
    assert str(ws2["A129"].value).startswith("'")
