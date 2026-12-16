"""Self-Assessment .xlsx workbook export matching the owner's template."""

from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

from backend.storage import clean_string

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "self_assessment_template.xlsx"

# Exact column letters in the owner's VAT / Self-Assessment workbook template.
EXPENSE_COLUMN_LETTERS: dict[str, str] = {
    "Vehicle Expenses > Fuel": "F",
    "Vehicle Expenses > Repairs": "G",
    "Vehicle Expenses > Licence": "H",
    "Vehicle Expenses > Others": "I",
    "Subscriptions": "J",
    "Tools/P/Clothing": "L",
    "Acctncy / VAT": "M",
    "Office": "N",
    "IT Equipment or Repairs": "O",
    "Websites/ Software": "P",
    "Telephone/Postage": "Q",
    "Mobile Phone": "R",
    "Travelling": "S",
    "Health Insurance": "T",
    "Printing / Stationery": "V",
    "Bank Charges": "Y",
    "Charity Donation": "Z",
}


def _norm_heading(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


_NORMALIZED_EXPENSE_COLS: dict[str, str] = {
    _norm_heading(k): v for k, v in EXPENSE_COLUMN_LETTERS.items()
}
_NORMALIZED_EXPENSE_COLS.update(
    {
        "vehicle expense fuel": "F",
        "vehicle expense repairs": "G",
        "vehicle expense licence": "H",
        "vehicle expense license": "H",
        "vehicle expense other": "I",
        "vehicle expense others": "I",
        "vehicle expenses other": "I",
        "website software": "P",
        "websites software": "P",
        "charity donations": "Z",
        "postage": "Q",
        "telephone postage": "Q",
        "accountancy vat": "M",
        "acctncy vat": "M",
        "it equipment or repairs": "O",
        "tools p clothing": "L",
    }
)


def _resolve_expense_col_letter(target: str | None) -> str | None:
    if not target:
        return None
    if target in EXPENSE_COLUMN_LETTERS:
        return EXPENSE_COLUMN_LETTERS[target]
    return _NORMALIZED_EXPENSE_COLS.get(_norm_heading(target))

SALARY_INCOME_CATEGORY = "BE Secondary Salary Wages"
INCOME_SALES_COL = "E"
INCOME_OTHER_COL = "F"


def _resolve_tax_year_bounds(financial_year: str, df: pd.DataFrame) -> tuple[int, int]:
    """Return (start_year, end_year) for a UK tax year string like '2024-25'."""
    match = re.match(r"^\s*(\d{4})\s*-\s*(\d{2,4})\s*$", financial_year or "")
    if match:
        start_year = int(match.group(1))
        end_part = match.group(2)
        end_year = int(end_part) if len(end_part) == 4 else (start_year // 100) * 100 + int(end_part)
        if end_year < start_year:
            end_year += 100
        return start_year, end_year

    # Infer from latest transaction date if financial_year is 'All' or unspecified.
    if not df.empty and "Date" in df.columns:
        dates = pd.to_datetime(df["Date"], dayfirst=True, format="mixed", errors="coerce").dropna()
        if not dates.empty:
            latest = dates.max()
            start_year = latest.year if (latest.month > 4 or (latest.month == 4 and latest.day >= 6)) else latest.year - 1
            return start_year, start_year + 1

    now = datetime.now()
    start_year = now.year if (now.month > 4 or (now.month == 4 and now.day >= 6)) else now.year - 1
    return start_year, start_year + 1


def _tax_year_month_slot(dt: pd.Timestamp, start_year: int, end_year: int) -> int | None:
    """Map a transaction date to its 0..12 monthly row slot in the UK tax year."""
    if pd.isna(dt):
        return None
    y, m, d = dt.year, dt.month, dt.day
    if y == start_year and m == 4 and d >= 6:
        return 0
    if y == start_year and 5 <= m <= 12:
        return m - 4  # May=1 .. Dec=8
    if y == end_year and 1 <= m <= 3:
        return m + 8  # Jan=9 .. Mar=11
    if y == end_year and m == 4 and d <= 5:
        return 12
    return None


def build_self_assessment_xlsx(
    df: pd.DataFrame,
    settings: dict[str, Any],
    financial_year: str = "All",
) -> bytes:
    """Populate a copy of the Self-Assessment template with monthly totals."""
    wb = openpyxl.load_workbook(TEMPLATE_PATH)
    ws = wb[wb.sheetnames[0]]

    start_year, end_year = _resolve_tax_year_bounds(financial_year, df)

    # Update Year/Period Ended (C4) and monthly date labels (A8:A20).
    # A30:A42, D27, M29, and G4 reference C4 and A8:A20 via formulas.
    ws["C4"] = datetime(end_year, 4, 5)
    for slot in range(13):
        month = 4 + slot
        year = start_year if month <= 12 else end_year
        norm_month = month if month <= 12 else month - 12
        ws[f"A{8 + slot}"] = datetime(year, norm_month, 1)

    cat_map: dict[str, str] = dict(settings.get("sa_category_map", {}))
    expense_totals: dict[tuple[int, str], float] = {}
    income_totals: dict[tuple[int, str], float] = {}

    if not df.empty:
        ordered = df.copy()
        ordered["Date"] = pd.to_datetime(ordered["Date"], dayfirst=True, format="mixed", errors="coerce")
        for _, row in ordered.iterrows():
            slot = _tax_year_month_slot(row["Date"], start_year, end_year)
            if slot is None:
                continue
            amount = float(pd.to_numeric(row["Amount"], errors="coerce") or 0.0)
            is_income = str(row["Transaction_Type"]).strip() == "Income"
            cat = clean_string(row["Category"]) or "Uncategorised"

            if is_income:
                col_letter = (
                    INCOME_SALES_COL
                    if cat == SALARY_INCOME_CATEGORY or cat_map.get(cat) == "Sales"
                    else INCOME_OTHER_COL
                )
                key = (slot, col_letter)
                income_totals[key] = income_totals.get(key, 0.0) + amount
            else:
                target = cat_map.get(cat)
                col_letter = _resolve_expense_col_letter(target)
                if col_letter:
                    key = (slot, col_letter)
                    expense_totals[key] = expense_totals.get(key, 0.0) + amount

    for (slot, col_letter), total in expense_totals.items():
        rounded = round(total, 2)
        if rounded != 0:
            ws[f"{col_letter}{8 + slot}"] = rounded

    for (slot, col_letter), total in income_totals.items():
        rounded = round(total, 2)
        if rounded != 0:
            ws[f"{col_letter}{30 + slot}"] = rounded

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
