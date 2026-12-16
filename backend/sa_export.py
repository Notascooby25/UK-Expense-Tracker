"""Self-Assessment .xlsx workbook export matching the owner's template."""

from __future__ import annotations

import io
import re
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd

from backend.storage import clean_string

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "self_assessment_template.xlsx"

SALARY_INCOME_CATEGORY = "BE Secondary Salary Wages"
INCOME_COLUMNS: tuple[str, ...] = ("Sales", "other", "website")
_INCOME_TEMPLATE_COLS: dict[str, str] = {"Sales": "E", "other": "F", "website": "G"}


@dataclass(frozen=True)
class ExpenseColumnSpec:
    """Layout and style metadata for one Self-Assessment expense column."""

    key: str
    row6: str
    row7: str
    template_col: str
    accounts_label: str


EXPENSE_COLUMN_SPECS: tuple[ExpenseColumnSpec, ...] = (
    ExpenseColumnSpec("Stock", "", "Stock", "E", "Stock"),
    ExpenseColumnSpec("Vehicle Expenses > Fuel", "Vehicle Expenses", "Fuel", "F", "Fuel"),
    ExpenseColumnSpec("Vehicle Expenses > Repairs", "Vehicle Expenses", "Repairs", "G", "Repairs"),
    ExpenseColumnSpec("Vehicle Expenses > Licence", "Vehicle Expenses", "Licence", "H", "Licence"),
    ExpenseColumnSpec("Vehicle Expenses > Parking", "Vehicle Expenses", "Parking", "I", "Parking"),
    ExpenseColumnSpec("Vehicle Expenses > Others", "Vehicle Expenses", "Others", "I", "Others"),
    ExpenseColumnSpec("Subscriptions", "subscriptions", "", "J", "Subscriptions"),
    ExpenseColumnSpec("Meter Rental", "Meter", "Rental", "K", "Rental"),
    ExpenseColumnSpec("Tools/P/Clothing", "Tools", "P/Clothing", "L", "P/Clothing"),
    ExpenseColumnSpec("Acctncy / VAT", "", "Acctncy / VAT", "M", "Acctncy / VAT"),
    ExpenseColumnSpec("Office", "Office", "Accomodtn.", "N", "Accomodtn."),
    ExpenseColumnSpec("IT Equipment or Repairs", "IT, Equipment or", "Repairs", "O", "Repairs"),
    ExpenseColumnSpec("Websites/ Software", "Websites", "Software", "P", "Software"),
    ExpenseColumnSpec("Telephone/Postage", "Telephone", "Postage", "Q", "Postage"),
    ExpenseColumnSpec("Mobile Phone", "Mobile", "Phone", "R", "Phone"),
    ExpenseColumnSpec("Travelling", "Travelling", "Subsistence", "S", "Subsistence"),
    ExpenseColumnSpec("Health Insurance", "Health", "Insurance", "T", "Insurance"),
    ExpenseColumnSpec("Clerical Assistance", "Clerical", "Assistance", "U", "Assistance"),
    ExpenseColumnSpec("Printing / Stationery", "Printing/", "Stationery", "V", "Stationery"),
    ExpenseColumnSpec("Advert & Promotions", "Advert & ", "Promotions", "W", "Promotions"),
    ExpenseColumnSpec("Education", "Education", "", "X", "Books"),
    ExpenseColumnSpec("Bank Charges", "Bank", "Charges", "Y", "Charges"),
    ExpenseColumnSpec("Charity Donation", "Charity ", "Donations", "Z", "Donations"),
    ExpenseColumnSpec("HP Interest", "HP", "Interest", "AA", "HP Interest"),
    ExpenseColumnSpec("HP Payment", "H.P ", "Payment", "AB", "HP Payment"),
)

_SPEC_BY_KEY: dict[str, ExpenseColumnSpec] = {spec.key: spec for spec in EXPENSE_COLUMN_SPECS}

# Backwards-compatible mapping of default heading -> template column letter.
EXPENSE_COLUMN_LETTERS: dict[str, str] = {
    spec.key: spec.template_col
    for spec in EXPENSE_COLUMN_SPECS
    if spec.key
    not in {
        "Stock",
        "Vehicle Expenses > Parking",
        "Meter Rental",
        "Clerical Assistance",
        "Advert & Promotions",
        "Education",
        "HP Interest",
        "HP Payment",
    }
}


def _norm_heading(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


_SPEC_BY_NORM: dict[str, ExpenseColumnSpec] = {
    _norm_heading(spec.key): spec for spec in EXPENSE_COLUMN_SPECS
}
_ALIAS_KEYS: dict[str, str] = {
    "vehicle expense fuel": "Vehicle Expenses > Fuel",
    "vehicle expense repairs": "Vehicle Expenses > Repairs",
    "vehicle expense licence": "Vehicle Expenses > Licence",
    "vehicle expense license": "Vehicle Expenses > Licence",
    "vehicle expense parking": "Vehicle Expenses > Parking",
    "vehicle expenses parking": "Vehicle Expenses > Parking",
    "parking": "Vehicle Expenses > Parking",
    "vehicle expense other": "Vehicle Expenses > Others",
    "vehicle expense others": "Vehicle Expenses > Others",
    "vehicle expenses other": "Vehicle Expenses > Others",
    "website software": "Websites/ Software",
    "websites software": "Websites/ Software",
    "charity donations": "Charity Donation",
    "postage": "Telephone/Postage",
    "telephone postage": "Telephone/Postage",
    "accountancy vat": "Acctncy / VAT",
    "acctncy vat": "Acctncy / VAT",
    "office accommodation": "Office",
    "travelling subsistence": "Travelling",
    "it equipment or repairs": "IT Equipment or Repairs",
    "tools p clothing": "Tools/P/Clothing",
    "h p payment": "HP Payment",
}
for _alias, _canonical in _ALIAS_KEYS.items():
    _SPEC_BY_NORM[_alias] = _SPEC_BY_KEY[_canonical]

_INCOME_NORM_MAP: dict[str, str] = {
    "sales": "Sales",
    "other": "other",
    "other income": "other",
    "website": "website",
}


def _resolve_income_col_key(target: str | None) -> str | None:
    if not target:
        return None
    return _INCOME_NORM_MAP.get(_norm_heading(target))


def _resolve_expense_col_spec(target: str | None) -> ExpenseColumnSpec | None:
    if not target:
        return None
    if _resolve_income_col_key(target) is not None:
        return None
    if target in _SPEC_BY_KEY:
        return _SPEC_BY_KEY[target]
    norm = _norm_heading(target)
    if norm in _SPEC_BY_NORM:
        return _SPEC_BY_NORM[norm]
    if ">" in target:
        group, sub = [part.strip() for part in target.split(">", 1)]
        template_col = "I" if _norm_heading(group).startswith("vehicle expense") else "P"
        return ExpenseColumnSpec(target, group, sub, template_col, sub or target)
    return ExpenseColumnSpec(target, "", target.strip(), "P", target.strip())


def _safe_cell_text(text: str | None) -> str | None:
    """Neutralise leading formula characters in user-supplied heading strings."""
    if not text:
        return None
    return "'" + text if text[:1] in {"=", "+", "-", "@", "\t", "\r"} else text


def _resolve_expense_col_letter(target: str | None) -> str | None:
    spec = _resolve_expense_col_spec(target)
    return spec.template_col if spec and spec.key in EXPENSE_COLUMN_LETTERS else None


def _resolve_tax_year_bounds(financial_year: str, df: pd.DataFrame) -> tuple[int, int]:
    """Return (start_year, end_year) for a UK tax year string like '2024-25'."""
    match = re.match(r"^\s*(\d{4})\s*-\s*(\d{2,4})\s*$", financial_year or "")
    if match:
        start_year = int(match.group(1))
        end_part = match.group(2)
        end_year = (
            int(end_part) if len(end_part) == 4 else (start_year // 100) * 100 + int(end_part)
        )
        if end_year < start_year:
            end_year += 100
        return start_year, end_year

    # Infer from latest transaction date if financial_year is 'All' or unspecified.
    if not df.empty and "Date" in df.columns:
        dates = pd.to_datetime(df["Date"], dayfirst=True, format="mixed", errors="coerce").dropna()
        if not dates.empty:
            latest = dates.max()
            start_year = (
                latest.year
                if (latest.month > 4 or (latest.month == 4 and latest.day >= 6))
                else latest.year - 1
            )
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


def _copy_cell_style(src: Any, dst: Any) -> None:
    if src.has_style:
        dst.font = copy(src.font)
        dst.fill = copy(src.fill)
        dst.border = copy(src.border)
        dst.alignment = copy(src.alignment)
        dst.number_format = src.number_format


def _clear_cell(cell: Any) -> None:
    cell.value = None
    cell.border = Border()
    cell.fill = PatternFill(fill_type=None)


def _snapshot_col_styles(
    ws: Any, col_letters: list[str], rows: range
) -> dict[tuple[str, int], dict[str, Any]]:
    snap: dict[tuple[str, int], dict[str, Any]] = {}
    for col in col_letters:
        for r in rows:
            c = ws[f"{col}{r}"]
            snap[(col, r)] = {
                "font": copy(c.font) if c.has_style else Font(name="Arial", size=9),
                "fill": copy(c.fill) if c.has_style else PatternFill(fill_type=None),
                "border": copy(c.border) if c.has_style else Border(),
                "alignment": copy(c.alignment) if c.has_style else Alignment(),
                "number_format": c.number_format if c.has_style else "General",
            }
    return snap


def _apply_style_dict(cell: Any, style: dict[str, Any]) -> None:
    cell.font = copy(style["font"])
    cell.fill = copy(style["fill"])
    cell.border = copy(style["border"])
    cell.alignment = copy(style["alignment"])
    cell.number_format = style["number_format"]


def _border_with(
    base: Border,
    *,
    top: Side | None = None,
    bottom: Side | None = None,
    left: Side | None = None,
    right: Side | None = None,
) -> Border:
    return Border(
        top=top if top is not None else copy(base.top),
        bottom=bottom if bottom is not None else copy(base.bottom),
        left=left if left is not None else copy(base.left),
        right=right if right is not None else copy(base.right),
    )


def build_self_assessment_xlsx(
    df: pd.DataFrame,
    settings: dict[str, Any],
    financial_year: str = "All",
) -> bytes:
    """Populate a copy of the Self-Assessment template with monthly totals."""
    wb = openpyxl.load_workbook(TEMPLATE_PATH)
    ws = wb[wb.sheetnames[0]]
    ws_accounts = wb[wb.sheetnames[1]] if len(wb.sheetnames) > 1 else None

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
    custom_specs: dict[str, ExpenseColumnSpec] = {}

    if not df.empty:
        ordered = df.copy()
        ordered["Date"] = pd.to_datetime(
            ordered["Date"], dayfirst=True, format="mixed", errors="coerce"
        )
        for _, row in ordered.iterrows():
            slot = _tax_year_month_slot(row["Date"], start_year, end_year)
            if slot is None:
                continue
            raw_amt = pd.to_numeric(row["Amount"], errors="coerce")
            amount = 0.0 if pd.isna(raw_amt) else float(raw_amt)
            is_income = str(row["Transaction_Type"]).strip() == "Income"
            cat = clean_string(row["Category"]) or "Uncategorised"
            target = cat_map.get(cat)
            income_key = _resolve_income_col_key(target)
            expense_spec = _resolve_expense_col_spec(target)
            if expense_spec and expense_spec.key not in _SPEC_BY_KEY:
                custom_specs.setdefault(expense_spec.key, expense_spec)

            if is_income:
                if cat == SALARY_INCOME_CATEGORY or income_key == "Sales":
                    key = (slot, "Sales")
                    income_totals[key] = income_totals.get(key, 0.0) + amount
                elif income_key == "website":
                    key = (slot, "website")
                    income_totals[key] = income_totals.get(key, 0.0) + amount
                elif income_key == "other":
                    key = (slot, "other")
                    income_totals[key] = income_totals.get(key, 0.0) + amount
                elif expense_spec is not None:
                    # Refund / credit on an expense-mapped category reduces that expense column.
                    key = (slot, expense_spec.key)
                    expense_totals[key] = expense_totals.get(key, 0.0) - amount
                else:
                    key = (slot, "other")
                    income_totals[key] = income_totals.get(key, 0.0) + amount
            else:
                if expense_spec is not None:
                    key = (slot, expense_spec.key)
                    expense_totals[key] = expense_totals.get(key, 0.0) + amount

    custom_vehicle_specs = [s for s in custom_specs.values() if s.row6 == "Vehicle Expenses"]
    other_custom_specs = [s for s in custom_specs.values() if s.row6 != "Vehicle Expenses"]
    others_idx = next(
        (i for i, s in enumerate(EXPENSE_COLUMN_SPECS) if s.key == "Vehicle Expenses > Others"),
        len(EXPENSE_COLUMN_SPECS) - 1,
    )
    all_expense_specs = [
        *EXPENSE_COLUMN_SPECS[: others_idx + 1],
        *custom_vehicle_specs,
        *EXPENSE_COLUMN_SPECS[others_idx + 1 :],
        *other_custom_specs,
    ]
    active_expense_specs = [
        spec
        for spec in all_expense_specs
        if any(round(expense_totals.get((slot, spec.key), 0.0), 2) != 0 for slot in range(13))
    ]
    if not active_expense_specs:
        # Keep a single placeholder column so Excel SUM(E..E) formulas remain valid.
        fallback_spec = None
        for spec in all_expense_specs:
            if any(_resolve_expense_col_spec(t) == spec for t in cat_map.values()):
                fallback_spec = spec
                break
        active_expense_specs = [fallback_spec or _SPEC_BY_KEY["Vehicle Expenses > Fuel"]]

    active_income_cols = [
        col_key
        for col_key in INCOME_COLUMNS
        if any(round(income_totals.get((slot, col_key), 0.0), 2) != 0 for slot in range(13))
    ]
    if not active_income_cols:
        active_income_cols = ["Sales"]

    # Snapshot template styles before clearing unused columns.
    template_exp_cols = [get_column_letter(i) for i in range(5, 29)]  # E..AB
    exp_styles = _snapshot_col_styles(ws, template_exp_cols, range(6, 23))
    exp_widths = {col: ws.column_dimensions[col].width for col in template_exp_cols}
    inc_styles = _snapshot_col_styles(ws, ["E", "F", "G"], range(29, 45))

    # Unmerge any existing row-6 merges (e.g. G6:I6) before rebuilding active columns.
    for merge_range in list(ws.merged_cells.ranges):
        if merge_range.min_row == 6 and merge_range.max_row == 6:
            ws.unmerge_cells(str(merge_range))

    # Clear expense columns E..AB (rows 6..22 only so rows 29+ remain intact).
    for col in template_exp_cols:
        for r in range(6, 23):
            _clear_cell(ws[f"{col}{r}"])

    thin = Side(style="thin")
    medium = Side(style="medium")
    veh_indices = [i for i, s in enumerate(active_expense_specs) if s.row6 == "Vehicle Expenses"]
    veh_first = veh_indices[0] if veh_indices else None
    veh_last = veh_indices[-1] if veh_indices else None

    for idx, spec in enumerate(active_expense_specs):
        col_idx = 5 + idx  # Start at Column E
        col_letter = get_column_letter(col_idx)
        ref_col = spec.template_col
        ws.column_dimensions[col_letter].width = max(exp_widths.get(ref_col) or 10.5, 10.5)

        for r in range(6, 23):
            _apply_style_dict(ws[f"{col_letter}{r}"], exp_styles[(ref_col, r)])

        # Clean up borders for dynamic Vehicle Expenses grouping.
        if spec.row6 == "Vehicle Expenses":
            is_first = idx == veh_first
            is_last = idx == veh_last
            left_side = medium if is_first else thin
            right_side = medium if is_last else thin
            ws[f"{col_letter}6"].font = Font(name="Arial", size=9, bold=True, italic=True)
            ws[f"{col_letter}6"].alignment = Alignment(horizontal="center", vertical="center")
            ws[f"{col_letter}6"].border = Border(
                top=medium,
                bottom=thin,
                left=left_side,
                right=right_side,
            )
            ws[f"{col_letter}7"].border = _border_with(
                ws[f"{col_letter}7"].border, left=left_side, right=right_side
            )
            for r in range(8, 22):
                ws[f"{col_letter}{r}"].border = _border_with(
                    ws[f"{col_letter}{r}"].border, left=left_side, right=right_side
                )
            ws[f"{col_letter}22"].border = _border_with(
                ws[f"{col_letter}22"].border, left=left_side, right=right_side, bottom=medium
            )

        ws[f"{col_letter}6"] = _safe_cell_text(spec.row6)
        ws[f"{col_letter}7"] = _safe_cell_text(spec.row7)

        for slot in range(13):
            total = expense_totals.get((slot, spec.key), 0.0)
            rounded = round(total, 2)
            if rounded != 0:
                ws[f"{col_letter}{8 + slot}"] = rounded

        ws[f"{col_letter}22"] = f"=SUM({col_letter}8:{col_letter}20)"

    if veh_first is not None and veh_last is not None and veh_last > veh_first:
        first_l = get_column_letter(5 + veh_first)
        last_l = get_column_letter(5 + veh_last)
        ws.merge_cells(f"{first_l}6:{last_l}6")

    last_exp_col = get_column_letter(4 + len(active_expense_specs))
    for r in range(8, 21):
        ws[f"D{r}"] = f"=SUM(E{r}:{last_exp_col}{r})"
    ws["D22"] = "=SUM(D8:D20)"

    # Clear and repopulate Income columns (E..G, rows 29..44 only).
    for col in ("E", "F", "G"):
        for r in range(29, 45):
            _clear_cell(ws[f"{col}{r}"])

    for idx, inc_key in enumerate(active_income_cols):
        col_letter = get_column_letter(5 + idx)
        ref_col = _INCOME_TEMPLATE_COLS[inc_key]
        for r in range(29, 45):
            _apply_style_dict(ws[f"{col_letter}{r}"], inc_styles[(ref_col, r)])
        ws[f"{col_letter}29"] = inc_key
        for slot in range(13):
            total = income_totals.get((slot, inc_key), 0.0)
            rounded = round(total, 2)
            if rounded != 0:
                ws[f"{col_letter}{30 + slot}"] = rounded
        ws[f"{col_letter}44"] = f"=SUM({col_letter}30:{col_letter}43)"

    last_inc_col = get_column_letter(4 + len(active_income_cols))
    for r in range(30, 43):
        ws[f"D{r}"] = f"=SUM(E{r}:{last_inc_col}{r})"
    ws["D44"] = "=SUM(D30:D43)"

    # Keep Sheet 2 (Accounts) expenditure rows synced to active Sheet 1 columns.
    if ws_accounts is not None:
        max_template_acct_rows = 21  # rows 129..149
        extra_rows = max(0, len(active_expense_specs) - max_template_acct_rows)
        if extra_rows > 0:
            ws_accounts.insert_rows(150, amount=extra_rows)
        a_style = _snapshot_col_styles(ws_accounts, ["A", "E", "H"], range(129, 130))

        last_acct_row = 128 + max(len(active_expense_specs), 1)
        for idx, spec in enumerate(active_expense_specs):
            r = 129 + idx
            col_letter = get_column_letter(5 + idx)
            _apply_style_dict(ws_accounts[f"A{r}"], a_style[("A", 129)])
            _apply_style_dict(ws_accounts[f"E{r}"], a_style[("E", 129)])
            _apply_style_dict(ws_accounts[f"H{r}"], a_style[("H", 129)])
            ws_accounts[f"A{r}"] = _safe_cell_text(spec.accounts_label)
            ws_accounts[f"E{r}"] = f"='{ws.title}'!{col_letter}$22"
            ws_accounts[f"H{r}"] = 0

        for r in range(129 + len(active_expense_specs), 150):
            ws_accounts[f"A{r}"] = None
            ws_accounts[f"E{r}"] = None
            ws_accounts[f"H{r}"] = None

        total_row = 150 + extra_rows
        surplus_row = 152 + extra_rows
        ws_accounts[f"F{total_row}"] = f"=-SUM(E129:E{last_acct_row})"
        ws_accounts[f"I{total_row}"] = f"=-SUM(H129:H{last_acct_row})"
        ws_accounts[f"A{surplus_row}"] = (
            f'=IF(F{surplus_row}>0,"SURPLUS OF INCOME OVER  EXPENDITURE",'
            '"EXCESS OF EXPENDITURE OVER INCOME")'
        )
        ws_accounts[f"F{surplus_row}"] = f"=F126+F{total_row}"
        ws_accounts[f"I{surplus_row}"] = f"=I126+I{total_row}"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
