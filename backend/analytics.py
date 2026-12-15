"""Analytics calculations for Dashboard, Category Drill-Down, Intelligence, and Wealth."""

from __future__ import annotations

import difflib
import re
from typing import Any

import pandas as pd

from backend.storage import (
    DEFAULT_DISCRETIONARY_TAXONOMIES,
    INTERNAL_CATEGORIES,
    SMART_SUBSCRIPTION_KEYWORDS,
    TRUE_INCOME_CATEGORIES,
    clean_string,
    get_pure_monzo_categories,
    get_true_income_categories,
)
from cashflow_utils import (
    compute_committed_breakdown,
    compute_income_breakdown,
    compute_savings_breakdown,
    compute_variable_breakdown,
)

ROLLING_OPTIONS = {
    "This Month": 1,
    "Last 3 Months": 3,
    "Last 6 Months": 6,
    "Last 12 Months": 12,
    "Last 18 Months": 18,
    "Last 2 Years": 24,
}


def assign_spend_type(
    row: pd.Series,
    committed_cats: set[str],
    true_income_cats: set[str] | None = None,
) -> str:
    """Classify a transaction row into True Income, Refund, Committed/Variable Expense, or Internal."""
    cat = str(row.get("Category", "")).strip()
    if cat in INTERNAL_CATEGORIES:
        return "Internal Transfer"

    income_cats = true_income_cats if true_income_cats is not None else set(TRUE_INCOME_CATEGORIES)
    if row.get("Transaction_Type") == "Income":
        if cat not in income_cats:
            if cat in committed_cats:
                return "Committed Refund"
            return "Variable Refund"
        return "True Income"

    if cat in committed_cats:
        return "Committed Expense"
    return "Variable Expense"


def prepare_filtered_dashboard_df(
    df: pd.DataFrame, settings: dict[str, Any], filters: dict[str, Any]
) -> tuple[pd.DataFrame, int, dict[str, list[str]]]:
    """Apply dashboard filters and return (filtered_df, months_in_period, available_options)."""
    if df.empty:
        return (
            pd.DataFrame(),
            1,
            {"financial_years": ["All"], "calendar_years": ["All"], "banks": ["All Banks"]},
            [],
        )

    df_v = df.copy()
    if "_row_id" not in df_v.columns:
        df_v["_row_id"] = df_v.index

    df_v["Category"] = df_v["Category"].astype(str).str.strip()
    df_v = df_v.sort_values("Date")
    df_v["Calendar_Year"] = df_v["Date"].dt.year.astype(str)
    df_v["Month_Year"] = df_v["Date"].dt.to_period("M").astype(str)

    ignore_legacy = bool(filters.get("ignore_legacy", True))
    if ignore_legacy:
        df_v = df_v[df_v["Date"] >= pd.Timestamp("2021-01-01")]

    committed_cats = set(settings.get("committed_categories", []))
    true_income_cats = get_true_income_categories(settings)
    df_v["Spend_Type"] = (
        df_v.apply(lambda r: assign_spend_type(r, committed_cats, true_income_cats), axis=1)
        if not df_v.empty
        else pd.Series(dtype=str)
    )

    available_fys = ["All"] + sorted(
        [str(x) for x in df_v["Financial_Year"].dropna().unique() if str(x).strip()]
    )
    available_cys = ["All"] + sorted(
        [str(x) for x in df_v["Calendar_Year"].dropna().unique() if str(x).strip()]
    )
    available_banks = ["All Banks"] + sorted(
        [str(x) for x in df_v["Bank"].dropna().unique() if str(x).strip()]
    )

    hide_internal = bool(filters.get("hide_internal", True))
    if hide_internal and not df_v.empty:
        cats_to_hide = [c for c in INTERNAL_CATEGORIES if c not in committed_cats]
        df_v = df_v[~df_v["Category"].isin(cats_to_hide)]

    net_spend_mode = bool(filters.get("net_spend_mode", False))
    if net_spend_mode and not df_v.empty:
        df_v = df_v[df_v["Transaction_Type"] == "Expense"]

    time_mode = str(filters.get("time_mode", "Financial Year"))
    selected_period = str(filters.get("selected_period", "All"))

    if time_mode == "Rolling Period":
        if selected_period == "This Month":
            now = pd.Timestamp.now().normalize()
            cutoff = now.replace(day=1)
            if not df_v.empty:
                df_v = df_v[df_v["Date"] >= cutoff]
        else:
            months_back = ROLLING_OPTIONS.get(selected_period, 3)
            cutoff = pd.Timestamp.now().normalize() - pd.DateOffset(months=months_back)
            if not df_v.empty:
                df_v = df_v[df_v["Date"] >= cutoff]
    else:
        target_col = "Calendar_Year" if time_mode == "Calendar Year" else "Financial_Year"
        if selected_period and selected_period != "All" and not df_v.empty:
            df_v = df_v[df_v[target_col] == selected_period]

    selected_bank = str(filters.get("bank", "All Banks"))
    if selected_bank and selected_bank not in {"All Banks", "All"} and not df_v.empty:
        df_v = df_v[df_v["Bank"] == selected_bank]

    selected_months = filters.get("months") or []
    if time_mode == "Calendar Year" and selected_months and not df_v.empty:
        df_v = df_v[
            df_v["Date"].dt.strftime("%B").isin(selected_months)
            | df_v["Date"].dt.strftime("%b").isin(selected_months)
        ]

    incl = filters.get("include_categories") or []
    if incl and not df_v.empty:
        df_v = df_v[df_v["Category"].isin(incl)]

    excl = filters.get("exclude_categories") or []
    if excl and not df_v.empty:
        df_v = df_v[~df_v["Category"].isin(excl)]

    exceptional_summary = []
    exceptional_cats = set(settings.get("exceptional_categories", []))
    if not df_v.empty:
        exc_mask = pd.Series(False, index=df_v.index)
        if exceptional_cats:
            exc_mask = exc_mask | df_v["Category"].isin(exceptional_cats)
        if "Is_Exceptional" in df_v.columns:
            exc_mask = exc_mask | df_v["Is_Exceptional"].fillna(False).astype(bool)

        if exc_mask.any():
            for exc_cat, grp in df_v[exc_mask].groupby("Category"):
                exc_exp = float(grp[grp["Transaction_Type"] == "Expense"]["Amount"].sum())
                exc_inc = float(grp[grp["Transaction_Type"] == "Income"]["Amount"].sum())
                exc_net = round(exc_exp - exc_inc, 2)
                exceptional_summary.append(
                    {
                        "category": str(exc_cat),
                        "total": exc_net if exc_net > 0 else round(exc_exp, 2),
                        "count": int(len(grp)),
                    }
                )
            if bool(filters.get("exclude_exceptional", True)):
                df_v = df_v[~exc_mask]

    avg_df, excluded_current_month = _split_completed_months(df_v, filters)
    months_in_period = _compute_months_in_period(avg_df, filters, excluded_current_month)

    return (
        df_v,
        months_in_period,
        {
            "financial_years": available_fys,
            "calendar_years": available_cys,
            "banks": available_banks,
            "rolling_periods": list(ROLLING_OPTIONS.keys()),
        },
        exceptional_summary,
    )


_MONTH_NAME_TO_NUM: dict[str, int] = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}


def _split_completed_months(
    df_v: pd.DataFrame, filters: dict[str, Any]
) -> tuple[pd.DataFrame, bool]:
    """Return (df_for_averages, excluded_current_month).

    When a multi-month period contains both earlier completed months and the current
    unfinished calendar month, exclude the current month from monthly averages so
    early-month partial data does not drag averages down.
    """
    if df_v.empty:
        return df_v, False

    time_mode = str(filters.get("time_mode", "Financial Year"))
    selected_period = str(filters.get("selected_period", "All"))
    if time_mode == "Rolling Period" and selected_period == "This Month":
        return df_v, False

    current_month_str = pd.Timestamp.now().to_period("M").strftime("%Y-%m")
    has_current = bool((df_v["Month_Year"] == current_month_str).any())
    has_completed = bool((df_v["Month_Year"] < current_month_str).any())
    if has_current and has_completed:
        return df_v[df_v["Month_Year"] < current_month_str], True
    return df_v, False


def _compute_months_in_period(
    avg_df: pd.DataFrame, filters: dict[str, Any], excluded_current_month: bool
) -> int:
    """Calculate the month divisor for monthly averages."""
    time_mode = str(filters.get("time_mode", "Financial Year"))
    selected_period = str(filters.get("selected_period", "All"))
    selected_months = filters.get("months") or []

    actual_months = int(max(1, avg_df["Month_Year"].nunique() if not avg_df.empty else 1))

    if time_mode == "Rolling Period":
        if selected_period == "This Month":
            return 1
        window = int(ROLLING_OPTIONS.get(selected_period, actual_months))
        return int(max(1, min(window, actual_months)))

    if time_mode == "Calendar Year" and selected_months:
        if selected_period == "All":
            return actual_months
        selected_nums = {
            _MONTH_NAME_TO_NUM[str(m).strip().lower()]
            for m in selected_months
            if str(m).strip().lower() in _MONTH_NAME_TO_NUM
        }
        if not selected_nums:
            return actual_months
        now = pd.Timestamp.now()
        if selected_period == str(now.year):
            if excluded_current_month:
                eligible = [m for m in selected_nums if m < now.month]
            else:
                eligible = [m for m in selected_nums if m <= now.month]
            return int(max(1, len(eligible))) if eligible else actual_months
        return int(max(1, len(selected_nums)))

    return actual_months


def build_dashboard_data(
    df: pd.DataFrame, settings: dict[str, Any], filters: dict[str, Any]
) -> dict[str, Any]:
    """Compute complete Dashboard payload including KPIs, breakdowns, deltas, and charts."""
    df_v, months_in_period, filter_options, exceptional_summary = prepare_filtered_dashboard_df(
        df, settings, filters
    )

    if df_v.empty:
        return {
            "filter_options": filter_options,
            "exceptional_summary": exceptional_summary,
            "metrics": {
                "total_income": 0.0,
                "committed_expenses": 0.0,
                "variable_expenses": 0.0,
                "net_expenses": 0.0,
                "net_flow": 0.0,
                "months_in_period": 1,
                "excluded_current_month": False,
                "avg_income": 0.0,
                "avg_baseline": 0.0,
                "spare_cash": 0.0,
                "avg_monthly_spend": 0.0,
            },
            "recent_delta": None,
            "cashflow_breakdown": {
                "income_total": 0.0,
                "income": [],
                "committed_total": 0.0,
                "committed": [],
                "variable_total": 0.0,
                "variable": [],
                "savings": [],
            },
            "charts": {
                "monthly_cashflow": [],
                "cumulative_wealth": [],
                "top_categories": [],
                "top_merchants": [],
                "bank_category_breakdown": [],
            },
        }

    # Period totals across all transactions in the selected period
    inc = float(df_v[df_v["Spend_Type"] == "True Income"]["Amount"].sum())
    gross_com = float(df_v[df_v["Spend_Type"] == "Committed Expense"]["Amount"].sum())
    gross_var = float(df_v[df_v["Spend_Type"] == "Variable Expense"]["Amount"].sum())
    ref_com = float(df_v[df_v["Spend_Type"] == "Committed Refund"]["Amount"].sum())
    ref_var = float(df_v[df_v["Spend_Type"] == "Variable Refund"]["Amount"].sum())

    exp_com = round(gross_com - ref_com, 2)
    exp_var = round(gross_var - ref_var, 2)
    exp_total = round(exp_com + exp_var, 2)

    # Monthly averages exclude the current unfinished month when completed months exist
    avg_df, excluded_current_month = _split_completed_months(df_v, filters)
    avg_inc_total = float(avg_df[avg_df["Spend_Type"] == "True Income"]["Amount"].sum())
    avg_com_total = float(
        avg_df[avg_df["Spend_Type"] == "Committed Expense"]["Amount"].sum()
        - avg_df[avg_df["Spend_Type"] == "Committed Refund"]["Amount"].sum()
    )
    avg_var_total = float(
        avg_df[avg_df["Spend_Type"] == "Variable Expense"]["Amount"].sum()
        - avg_df[avg_df["Spend_Type"] == "Variable Refund"]["Amount"].sum()
    )

    avg_baseline = round(avg_com_total / months_in_period, 2)
    avg_variable = round(avg_var_total / months_in_period, 2)
    avg_monthly = round((avg_com_total + avg_var_total) / months_in_period, 2)
    avg_income = round(avg_inc_total / months_in_period, 2)
    spare_cash = round(avg_income - avg_baseline, 2)

    # Recent completed month delta analysis
    recent_delta = None
    distinct_months = avg_df["Month_Year"].nunique()
    if distinct_months >= 2:
        last_month = str(avg_df["Month_Year"].max())
        df_last = avg_df[avg_df["Month_Year"] == last_month]
        df_prev = avg_df[avg_df["Month_Year"] != last_month]

        last_m_com = float(
            df_last[df_last["Spend_Type"] == "Committed Expense"]["Amount"].sum()
            - df_last[df_last["Spend_Type"] == "Committed Refund"]["Amount"].sum()
        )
        last_m_var = float(
            df_last[df_last["Spend_Type"] == "Variable Expense"]["Amount"].sum()
            - df_last[df_last["Spend_Type"] == "Variable Refund"]["Amount"].sum()
        )
        prev_m_count = max(1, df_prev["Month_Year"].nunique())
        avg_m_com = float(
            (
                df_prev[df_prev["Spend_Type"] == "Committed Expense"]["Amount"].sum()
                - df_prev[df_prev["Spend_Type"] == "Committed Refund"]["Amount"].sum()
            )
            / prev_m_count
        )
        avg_m_var = float(
            (
                df_prev[df_prev["Spend_Type"] == "Variable Expense"]["Amount"].sum()
                - df_prev[df_prev["Spend_Type"] == "Variable Refund"]["Amount"].sum()
            )
            / prev_m_count
        )
        recent_delta = {
            "month": last_month,
            "committed_actual": round(last_m_com, 2),
            "committed_avg": round(avg_m_com, 2),
            "committed_diff": round(last_m_com - avg_m_com, 2),
            "variable_actual": round(last_m_var, 2),
            "variable_avg": round(avg_m_var, 2),
            "variable_diff": round(last_m_var - avg_m_var, 2),
        }

    # Cashflow breakdown via cashflow_utils (uses same completed-month avg_df as KPI averages)
    inc_total, inc_cats = compute_income_breakdown(avg_df, months_in_period)
    com_df = compute_committed_breakdown(avg_df, months_in_period)
    var_df = compute_variable_breakdown(avg_df, months_in_period)
    sav_cats = compute_savings_breakdown(avg_df, months_in_period)

    com_records = [
        {"category": str(r["Category"]), "avg_monthly": round(float(r["Avg P/M (£)"]), 2)}
        for _, r in com_df.iterrows()
    ]
    var_records = [
        {"category": str(r["Category"]), "avg_monthly": round(float(r["Avg P/M (£)"]), 2)}
        for _, r in var_df.iterrows()
    ]

    # Monthly cashflow chart series (net of refunds)
    ms = (
        df_v.groupby(["Month_Year", "Spend_Type"])["Amount"]
        .sum()
        .unstack(fill_value=0)
        .reset_index()
    )
    for col in (
        "True Income",
        "Committed Expense",
        "Variable Expense",
        "Committed Refund",
        "Variable Refund",
    ):
        if col not in ms.columns:
            ms[col] = 0.0
    monthly_cashflow = []
    for _, r in ms.iterrows():
        m_com = round(float(r["Committed Expense"]) - float(r["Committed Refund"]), 2)
        m_var = round(float(r["Variable Expense"]) - float(r["Variable Refund"]), 2)
        monthly_cashflow.append(
            {
                "month": str(r["Month_Year"]),
                "income": round(float(r["True Income"]), 2),
                "committed": m_com,
                "variable": m_var,
                "total_expense": round(m_com + m_var, 2),
            }
        )

    # Cumulative wealth chart series (net of refunds)
    daily_records = []
    for dt_val, grp in df_v.groupby("Date"):
        day_inc = float(grp[grp["Spend_Type"] == "True Income"]["Amount"].sum())
        day_exp = float(grp[grp["Spend_Type"].str.contains("Expense")]["Amount"].sum())
        day_ref = float(grp[grp["Spend_Type"].str.contains("Refund")]["Amount"].sum())
        daily_records.append(
            {"date": dt_val.strftime("%Y-%m-%d"), "net": day_inc - (day_exp - day_ref)}
        )
    running = 0.0
    cumulative_wealth = []
    for item in daily_records:
        running = round(running + item["net"], 2)
        cumulative_wealth.append({"date": item["date"], "cumulative": running})

    # Signed net spend DataFrame for Top Categories, Top Merchants, and Bank > Category charts
    spend_mask = df_v["Spend_Type"].isin(
        {"Committed Expense", "Variable Expense", "Committed Refund", "Variable Refund"}
    )
    net_spend_df = df_v[spend_mask].copy()
    if not net_spend_df.empty:
        net_spend_df["Net_Amount"] = net_spend_df["Amount"].where(
            net_spend_df["Spend_Type"].str.contains("Expense"),
            -net_spend_df["Amount"],
        )

    # Top 10 Categories & Top 10 Merchants (net spend > 0)
    if not net_spend_df.empty:
        cat_net = net_spend_df.groupby("Category")["Net_Amount"].sum()
        top_cats_s = cat_net[cat_net > 0].nlargest(10).reset_index()
        merch_net = net_spend_df.groupby("Name")["Net_Amount"].sum()
        top_merch_s = merch_net[merch_net > 0].nlargest(10).reset_index()
    else:
        top_cats_s = pd.DataFrame(columns=["Category", "Net_Amount"])
        top_merch_s = pd.DataFrame(columns=["Name", "Net_Amount"])

    # Bank > Category breakdown (net spend > 0)
    bank_cat_breakdown = []
    if not net_spend_df.empty:
        bc_grp = (
            net_spend_df.assign(
                Category=net_spend_df["Category"]
                .replace("", "Uncategorized")
                .fillna("Uncategorized")
            )
            .groupby(["Bank", "Category"])["Net_Amount"]
            .sum()
            .reset_index()
        )
        for _, r in (
            bc_grp[bc_grp["Net_Amount"] > 0].sort_values("Net_Amount", ascending=False).iterrows()
        ):
            bank_cat_breakdown.append(
                {
                    "bank": str(r["Bank"]),
                    "category": str(r["Category"]),
                    "amount": round(float(r["Net_Amount"]), 2),
                }
            )

    return {
        "filter_options": filter_options,
        "exceptional_summary": exceptional_summary,
        "metrics": {
            "total_income": round(inc, 2),
            "committed_expenses": exp_com,
            "variable_expenses": exp_var,
            "net_expenses": exp_total,
            "net_flow": round(inc - exp_total, 2),
            "months_in_period": months_in_period,
            "excluded_current_month": excluded_current_month,
            "avg_income": avg_income,
            "avg_baseline": avg_baseline,
            "spare_cash": spare_cash,
            "avg_monthly_spend": avg_monthly,
        },
        "recent_delta": recent_delta,
        "cashflow_breakdown": {
            "income_total": round(float(inc_total), 2),
            "income": [
                {
                    "category": cat,
                    "avg_monthly": round(cat_sum, 2),
                    "merchants": [
                        {"name": m, "avg_monthly": round(val, 2)} for m, val in merchants
                    ],
                }
                for cat, cat_sum, merchants in inc_cats
            ],
            "committed_total": avg_baseline,
            "committed": com_records,
            "variable_total": avg_variable,
            "variable": var_records,
            "savings": [
                {
                    "category": cat,
                    "avg_monthly": round(cat_net, 2),
                    "merchants": [
                        {"name": m, "avg_monthly": round(val, 2)} for m, val in merchants
                    ],
                }
                for cat, cat_net, merchants in sav_cats
            ],
        },
        "charts": {
            "monthly_cashflow": monthly_cashflow,
            "cumulative_wealth": cumulative_wealth,
            "top_categories": [
                {"category": str(r["Category"]), "amount": round(float(r["Net_Amount"]), 2)}
                for _, r in top_cats_s.iterrows()
            ],
            "top_merchants": [
                {"merchant": str(r["Name"]), "amount": round(float(r["Net_Amount"]), 2)}
                for _, r in top_merch_s.iterrows()
            ],
            "bank_category_breakdown": bank_cat_breakdown,
        },
    }


def _build_category_monthly_trend(
    df: pd.DataFrame,
    settings: dict[str, Any],
    drill_filters: dict[str, Any],
    target: str,
    df_v: pd.DataFrame,
) -> list[dict[str, Any]]:
    """Build a contiguous 12-month trajectory for target ending at the active period."""
    if df.empty or not target:
        return []

    cat_df = df.copy()
    cat_df["Date"] = pd.to_datetime(cat_df["Date"], errors="coerce")
    cat_df = cat_df.dropna(subset=["Date"])
    cat_df["Category"] = cat_df["Category"].fillna("").astype(str).str.strip()
    cat_df = cat_df[cat_df["Category"] == target]

    if bool(drill_filters.get("ignore_legacy", True)):
        cat_df = cat_df[cat_df["Date"] >= pd.Timestamp("2021-01-01")]

    selected_bank = str(drill_filters.get("bank", "All Banks"))
    if selected_bank and selected_bank not in {"All Banks", "All"}:
        cat_df = cat_df[cat_df["Bank"] == selected_bank]

    exceptional_cats = set(settings.get("exceptional_categories", []))
    if (
        bool(drill_filters.get("exclude_exceptional", True))
        and target not in exceptional_cats
        and "Is_Exceptional" in cat_df.columns
    ):
        cat_df = cat_df[~cat_df["Is_Exceptional"].fillna(False).astype(bool)]

    now_p = pd.Timestamp.now().to_period("M")
    time_mode = str(drill_filters.get("time_mode", "Financial Year"))
    selected_period = str(drill_filters.get("selected_period", "All"))
    selected_months = drill_filters.get("months") or []

    anchor_period: pd.Period | None = None
    if time_mode == "Calendar Year" and selected_period.isdigit():
        yr = int(selected_period)
        m_nums = [
            _MONTH_NAME_TO_NUM[str(m).strip().lower()]
            for m in selected_months
            if str(m).strip().lower() in _MONTH_NAME_TO_NUM
        ]
        if m_nums:
            anchor_period = pd.Period(f"{yr}-{max(m_nums):02d}", freq="M")
        elif yr == now_p.year:
            anchor_period = pd.Period(f"{yr}-{now_p.month:02d}", freq="M")
        else:
            anchor_period = pd.Period(f"{yr}-12", freq="M")
    elif time_mode == "Financial Year" and ("-" in selected_period or "/" in selected_period):
        sep = "-" if "-" in selected_period else "/"
        parts = selected_period.split(sep, 1)
        try:
            start_yr = int(parts[0])
            end_part = int(parts[1])
            end_yr = end_part if end_part >= 100 else (start_yr // 100) * 100 + end_part
            fy_end = pd.Period(f"{end_yr}-03", freq="M")
            if not df_v.empty:
                data_max = df_v["Date"].max().to_period("M")
                if data_max > fy_end:
                    fy_end = data_max
            anchor_period = min(fy_end, now_p) if fy_end > now_p else fy_end
        except ValueError:
            anchor_period = None

    if anchor_period is None:
        if time_mode == "Rolling Period":
            anchor_period = now_p if df_v.empty else df_v["Date"].max().to_period("M")
        elif not df_v.empty:
            anchor_period = df_v["Date"].max().to_period("M")
        elif not cat_df.empty:
            anchor_period = cat_df["Date"].max().to_period("M")
        else:
            anchor_period = now_p

    twelve_periods = [anchor_period - i for i in range(11, -1, -1)]
    if not cat_df.empty:
        cat_df = cat_df.copy()
        cat_df["Month_Period"] = cat_df["Date"].dt.to_period("M")
        cat_df = cat_df[cat_df["Month_Period"].isin(twelve_periods)]

    exp_by_m: dict[pd.Period, float] = {}
    inc_by_m: dict[pd.Period, float] = {}
    if not cat_df.empty:
        exp_series = (
            cat_df[cat_df["Transaction_Type"] == "Expense"].groupby("Month_Period")["Amount"].sum()
        )
        inc_series = (
            cat_df[cat_df["Transaction_Type"] == "Income"].groupby("Month_Period")["Amount"].sum()
        )
        exp_by_m = {k: float(v) for k, v in exp_series.items()}
        inc_by_m = {k: float(v) for k, v in inc_series.items()}

    trend: list[dict[str, Any]] = []
    for p in twelve_periods:
        m_exp = round(exp_by_m.get(p, 0.0), 2)
        m_inc = round(inc_by_m.get(p, 0.0), 2)
        trend.append(
            {
                "month": p.strftime("%Y-%m"),
                "label": p.strftime("%b %y"),
                "expenses": m_exp,
                "income": m_inc,
                "net_spend": round(m_exp - m_inc, 2),
                "net_income": round(m_inc - m_exp, 2),
            }
        )
    return trend


def build_category_drilldown(
    df: pd.DataFrame, settings: dict[str, Any], filters: dict[str, Any], category: str
) -> dict[str, Any]:
    """Compute merchant summary, 12-month trend, and individual transactions for a clicked category."""
    target = clean_string(category)
    drill_filters = dict(filters)
    if target in INTERNAL_CATEGORIES:
        drill_filters["hide_internal"] = False
    exceptional_cats = set(settings.get("exceptional_categories", []))
    if target in exceptional_cats:
        drill_filters["exclude_exceptional"] = False
    drill_filters["net_spend_mode"] = False

    true_income_cats = get_true_income_categories(settings)
    is_income_category = bool(target and target in true_income_cats)

    df_v, months_in_period, _, _ = prepare_filtered_dashboard_df(df, settings, drill_filters)
    monthly_trend = _build_category_monthly_trend(df, settings, drill_filters, target, df_v)

    if df_v.empty or not target:
        return {
            "category": target,
            "is_income_category": is_income_category,
            "total_expenditure": 0.0,
            "total_refunds": 0.0,
            "net_cost": 0.0,
            "monthly_average": 0.0,
            "monthly_trend": monthly_trend,
            "merchants": [],
            "transactions": [],
        }

    drill_df = df_v[df_v["Category"] == target].copy()
    if drill_df.empty:
        return {
            "category": target,
            "is_income_category": is_income_category,
            "total_expenditure": 0.0,
            "total_refunds": 0.0,
            "net_cost": 0.0,
            "monthly_average": 0.0,
            "monthly_trend": monthly_trend,
            "merchants": [],
            "transactions": [],
        }

    cat_exp = float(drill_df[drill_df["Transaction_Type"] == "Expense"]["Amount"].sum())
    cat_inc = float(drill_df[drill_df["Transaction_Type"] == "Income"]["Amount"].sum())
    cat_net = round(cat_exp - cat_inc, 2)

    merch_drill = (
        drill_df.groupby(["Name", "Transaction_Type"])
        .agg(
            Total_Amount=("Amount", "sum"),
            Transactions=("Amount", "count"),
            Last_Date=("Date", "max"),
            Is_Subscription=("Is_Subscription", "any"),
        )
        .reset_index()
        .sort_values(by="Total_Amount", ascending=False)
    )

    merchants = [
        {
            "Name": str(r["Name"]),
            "Transaction_Type": str(r["Transaction_Type"]),
            "Total_Amount": round(float(r["Total_Amount"]), 2),
            "Transactions": int(r["Transactions"]),
            "Last_Date": r["Last_Date"].strftime("%d/%m/%Y") if pd.notna(r["Last_Date"]) else "",
            "Is_Subscription": bool(r["Is_Subscription"]),
        }
        for _, r in merch_drill.iterrows()
    ]

    tx_sorted = drill_df.sort_values(by="Date", ascending=False)
    transactions = [
        {
            "row_id": int(r["_row_id"]),
            "Date": r["Date"].strftime("%Y-%m-%d"),
            "Date_Display": r["Date"].strftime("%d/%m/%Y"),
            "Name": str(r["Name"]),
            "Amount": round(float(r["Amount"]), 2),
            "Transaction_Type": str(r["Transaction_Type"]),
            "Bank": str(r["Bank"]),
            "Category": str(r["Category"]),
            "Notes": str(r["Notes"]),
            "Is_Subscription": bool(r["Is_Subscription"]),
        }
        for _, r in tx_sorted.iterrows()
    ]

    return {
        "category": target,
        "is_income_category": is_income_category,
        "total_expenditure": round(cat_exp, 2),
        "total_refunds": round(cat_inc, 2),
        "net_cost": cat_net,
        "monthly_average": round(cat_net / max(1, months_in_period), 2),
        "monthly_trend": monthly_trend,
        "merchants": merchants,
        "transactions": transactions,
    }


def build_intelligence_data(
    df: pd.DataFrame, settings: dict[str, Any], horizon: str = "2026"
) -> dict[str, Any]:
    """Run Intelligence scans (Spikes & One-Offs, Recurring Bills, Subscriptions, Category Cleanup, and Spend Rescuer)."""
    ignore_recurring = [str(x) for x in settings.get("ignore_recurring", [])]
    ignore_exceptional = set(settings.get("ignore_exceptional_candidates", []))
    committed_cats = set(settings.get("committed_categories", []))
    exceptional_cats = set(settings.get("exceptional_categories", []))
    recurring_candidates: list[dict[str, Any]] = []
    one_off_candidates: list[dict[str, Any]] = []

    # 0. Horizon-scoped data for spike detection and intelligence audit
    df_scope = df.copy()
    if not df_scope.empty:
        if "_row_id" not in df_scope.columns:
            df_scope["_row_id"] = df_scope.index
        df_scope["Date"] = pd.to_datetime(df_scope["Date"], errors="coerce")
        df_scope = df_scope.dropna(subset=["Date"]).copy()

        h_str = str(horizon).strip().lower()
        if h_str in {"2026", "2025", "2024", "2023"}:
            df_scope = df_scope[df_scope["Date"].dt.year == int(h_str)]
        elif h_str in {"last 6 months", "last_6_months"}:
            cutoff = pd.Timestamp.now().normalize() - pd.DateOffset(months=6)
            df_scope = df_scope[df_scope["Date"] >= cutoff]
        elif h_str in {"last 12 months", "last_12_months"}:
            cutoff = pd.Timestamp.now().normalize() - pd.DateOffset(months=12)
            df_scope = df_scope[df_scope["Date"] >= cutoff]

    # Calculate category statistics across all variable expenses for reliable baseline comparison
    cat_stats: dict[str, dict[str, float]] = {}
    if not df.empty:
        all_exp_mask = df["Transaction_Type"] == "Expense"
        all_var_mask = (
            all_exp_mask
            & (~df["Category"].isin(committed_cats))
            & (~df["Category"].isin(exceptional_cats))
            & (~df["Category"].isin(INTERNAL_CATEGORIES))
        )
        if "Is_Exceptional" in df.columns:
            all_var_mask = all_var_mask & (~df["Is_Exceptional"].fillna(False).astype(bool))
        df_all_var = df[all_var_mask]
        if not df_all_var.empty:
            for cat_name, grp in df_all_var.groupby("Category"):
                cat_stats[str(cat_name)] = {
                    "median": float(grp["Amount"].median()),
                    "count": float(len(grp)),
                }

    # Spike & One-Off Detection within horizon
    if not df_scope.empty:
        exp_mask = df_scope["Transaction_Type"] == "Expense"
        var_mask = (
            exp_mask
            & (~df_scope["Category"].isin(committed_cats))
            & (~df_scope["Category"].isin(exceptional_cats))
            & (~df_scope["Category"].isin(INTERNAL_CATEGORIES))
        )
        if "Is_Exceptional" in df_scope.columns:
            var_mask = var_mask & (~df_scope["Is_Exceptional"].fillna(False).astype(bool))

        df_var = df_scope[var_mask].copy()
        if not df_var.empty:
            for idx, r in df_var.iterrows():
                row_amt = round(float(r.get("Amount", 0.0)), 2)
                cat = clean_string(r.get("Category", ""))
                stat = cat_stats.get(cat, {"median": row_amt, "count": 1.0})
                cat_med = float(stat["median"])
                cat_cnt = int(stat["count"])

                # Anomaly condition: >= £150 and either rare category (<3 occurrences) or >= 2.5x median
                is_spike = row_amt >= 150.0 and (cat_cnt < 3 or row_amt >= 2.5 * cat_med)
                if is_spike:
                    row_date = pd.to_datetime(r["Date"])
                    row_name = clean_string(r.get("Name", ""))
                    row_notes = clean_string(r.get("Notes", ""))
                    sig = f"{row_date.strftime('%Y-%m-%d')}|{row_name}|{row_amt:.2f}"
                    if sig not in ignore_exceptional:
                        one_off_candidates.append(
                            {
                                "row_id": int(r["_row_id"]) if "_row_id" in r else int(idx),
                                "date": row_date.strftime("%Y-%m-%d"),
                                "date_display": row_date.strftime("%d/%m/%Y"),
                                "name": row_name,
                                "amount": row_amt,
                                "category": cat,
                                "notes": row_notes,
                                "category_median": round(cat_med, 2) if cat_cnt >= 3 else 0.0,
                                "bank": clean_string(r.get("Bank", "")),
                                "signature": sig,
                                "reason": f"£{row_amt:.2f} is significantly higher than typical for {cat}",
                            }
                        )
            one_off_candidates.sort(key=lambda x: x["amount"], reverse=True)

    if not df.empty:
        df_exp = df[df["Transaction_Type"] == "Expense"].copy()
        if not df_exp.empty:
            df_exp["Month_Year"] = df_exp["Date"].dt.to_period("M")
            total_months = int(df_exp["Month_Year"].nunique())
            if total_months >= 2:
                merchant_stats = (
                    df_exp.groupby("Name")
                    .agg(
                        frequency=("Month_Year", "nunique"),
                        avg_amount=("Amount", "mean"),
                        std_amount=("Amount", "std"),
                        category=("Category", "first"),
                    )
                    .reset_index()
                )
                merchant_stats["std_amount"] = merchant_stats["std_amount"].fillna(0.0)

                for _, row in merchant_stats.iterrows():
                    m_name = str(row["Name"])
                    if not m_name or m_name in ignore_recurring:
                        continue
                    freq = int(row["frequency"])
                    avg_amt = float(row["avg_amount"])
                    std_amt = float(row["std_amount"])
                    freq_ratio = freq / total_months
                    cv = std_amt / avg_amt if avg_amt > 0 else 0.0
                    is_frequent = freq_ratio > 0.6 or (freq >= 3 and total_months >= 3)
                    is_stable = cv < 0.20
                    cat = str(row["category"])
                    if (
                        cat not in committed_cats
                        and cat not in INTERNAL_CATEGORIES
                        and is_frequent
                        and is_stable
                    ):
                        recurring_candidates.append(
                            {
                                "Merchant": m_name,
                                "Category": cat,
                                "Freq_Months": freq,
                                "Avg_Monthly": round(avg_amt, 2),
                            }
                        )
                recurring_candidates.sort(key=lambda x: x["Freq_Months"], reverse=True)

    # 2. Unflagged Subscriptions
    subscription_candidates: list[dict[str, Any]] = []
    if not df.empty:
        unflagged = df[~df["Is_Subscription"].astype(bool)]
        matched_rows = []
        for idx, row in unflagged.iterrows():
            name_l = str(row.get("Name", "")).lower()
            notes_l = str(row.get("Notes", "")).lower()
            if any(kw in name_l or kw in notes_l for kw in SMART_SUBSCRIPTION_KEYWORDS):
                matched_rows.append(idx)
        if matched_rows:
            cand_df = df.loc[matched_rows]
            for merch, grp in cand_df.groupby("Name"):
                if str(merch).strip():
                    subscription_candidates.append(
                        {
                            "merchant": str(merch),
                            "count": int(len(grp)),
                            "total_amount": round(float(grp["Amount"].sum()), 2),
                            "category": str(grp["Category"].iloc[0]),
                        }
                    )
            subscription_candidates.sort(key=lambda x: x["merchant"])

    # 3. Category Standardisation
    standardisation_suggestions: list[dict[str, Any]] = []
    if not df.empty:
        pure_monzo_cats = get_pure_monzo_categories(df)
        other_bank_df = df[df["Bank"] != "Monzo"]
        ignore_suggestions = {
            str(x).lower().strip() for x in settings.get("ignore_suggestions", [])
        }
        sim_cache: dict[str, str | None] = {}
        seen_pairs: set[tuple[str, str, str]] = set()

        for _, row in other_bank_df.iterrows():
            m_name = str(row["Name"]).strip()
            if not m_name or m_name.lower() in ignore_suggestions:
                continue
            curr_cat = clean_string(row["Category"])
            if curr_cat and curr_cat not in pure_monzo_cats:
                if curr_cat not in sim_cache:
                    matches = difflib.get_close_matches(
                        curr_cat, list(pure_monzo_cats), n=1, cutoff=0.5
                    )
                    sim_cache[curr_cat] = matches[0] if matches else None
                suggested = sim_cache[curr_cat]
                if suggested:
                    key = (m_name, curr_cat, suggested)
                    if key not in seen_pairs:
                        seen_pairs.add(key)
                        standardisation_suggestions.append(
                            {
                                "Merchant": m_name,
                                "From": curr_cat,
                                "Suggested": suggested,
                            }
                        )

    # 4. Spend Rescuer: Habit Groupings (Discretionary Leaks)
    spend_rescue_opportunities: list[dict[str, Any]] = []
    taxonomies = settings.get("discretionary_leak_taxonomies", DEFAULT_DISCRETIONARY_TAXONOMIES)
    if not df_scope.empty and isinstance(taxonomies, dict):
        df_scope_var = df_scope[
            (df_scope["Transaction_Type"] == "Expense")
            & (~df_scope["Category"].isin(committed_cats))
            & (~df_scope["Category"].isin(exceptional_cats))
            & (~df_scope["Category"].isin(INTERNAL_CATEGORIES))
        ]
        if "Is_Exceptional" in df_scope_var.columns:
            df_scope_var = df_scope_var[~df_scope_var["Is_Exceptional"].fillna(False).astype(bool)]

        span_months = max(
            1, df_scope_var["Date"].dt.to_period("M").nunique() if not df_scope_var.empty else 1
        )

        for habit_name, keywords in taxonomies.items():
            if not isinstance(keywords, list) or not keywords or df_scope_var.empty:
                continue
            kw_clean = [str(k).lower().strip() for k in keywords if str(k).strip()]
            if not kw_clean:
                continue

            name_lower = df_scope_var["Name"].astype(str).str.lower()
            notes_lower = df_scope_var["Notes"].astype(str).str.lower()
            mask = pd.Series(False, index=df_scope_var.index)
            for kw in kw_clean:
                mask = (
                    mask
                    | name_lower.str.contains(re.escape(kw), regex=True)
                    | notes_lower.str.contains(re.escape(kw), regex=True)
                )

            matching = df_scope_var[mask]
            # Habit qualification threshold: at least 3 transactions
            if len(matching) >= 3:
                total_spend = round(float(matching["Amount"].sum()), 2)
                monthly_avg = round(total_spend / span_months, 2)
                annual_proj = round(monthly_avg * 12, 2)
                unique_merchants = sorted(list(matching["Name"].dropna().unique()))
                spend_rescue_opportunities.append(
                    {
                        "habit": habit_name,
                        "transaction_count": int(len(matching)),
                        "total_spend": total_spend,
                        "monthly_avg": monthly_avg,
                        "annual_projected": annual_proj,
                        "annual_savings_25pct": round(annual_proj * 0.25, 2),
                        "annual_savings_50pct": round(annual_proj * 0.50, 2),
                        "merchants": unique_merchants,
                        "sample_merchants": unique_merchants[:5],
                    }
                )
        spend_rescue_opportunities.sort(key=lambda x: x["total_spend"], reverse=True)

    # 5. Category Creep Warnings (Recent 3 completed months vs Preceding 6-month baseline)
    category_creep_warnings: list[dict[str, Any]] = []
    if not df.empty:
        df_all_var_copy = df[
            (df["Transaction_Type"] == "Expense")
            & (~df["Category"].isin(committed_cats))
            & (~df["Category"].isin(exceptional_cats))
            & (~df["Category"].isin(INTERNAL_CATEGORIES))
        ].copy()
        if "Is_Exceptional" in df_all_var_copy.columns:
            df_all_var_copy = df_all_var_copy[
                ~df_all_var_copy["Is_Exceptional"].fillna(False).astype(bool)
            ]

        if not df_all_var_copy.empty:
            df_all_var_copy["Month_Period"] = pd.to_datetime(df_all_var_copy["Date"]).dt.to_period(
                "M"
            )
            all_unique_periods = sorted(list(df_all_var_copy["Month_Period"].unique()))
            current_period = pd.Timestamp.now().to_period("M")
            completed_periods = [p for p in all_unique_periods if p < current_period]
            eval_periods = completed_periods if len(completed_periods) >= 2 else all_unique_periods
            if len(eval_periods) >= 2:
                recent_periods = eval_periods[-3:] if len(eval_periods) >= 3 else eval_periods[-1:]
                baseline_periods = eval_periods[: -len(recent_periods)]
                if len(baseline_periods) > 6:
                    baseline_periods = baseline_periods[-6:]

                if baseline_periods:
                    for cat_name, grp in df_all_var_copy.groupby("Category"):
                        cat_str = str(cat_name)
                        rec_spend = float(
                            grp[grp["Month_Period"].isin(recent_periods)]["Amount"].sum()
                        )
                        base_spend = float(
                            grp[grp["Month_Period"].isin(baseline_periods)]["Amount"].sum()
                        )

                        rec_avg = rec_spend / max(1, len(recent_periods))
                        base_avg = base_spend / max(1, len(baseline_periods))
                        diff = rec_avg - base_avg
                        if base_avg > 0 and diff >= 50.0:
                            pct_inc = round((diff / base_avg) * 100, 1)
                            if pct_inc >= 20.0:
                                base_rounded = round(base_avg, 2)
                                rec_rounded = round(rec_avg, 2)
                                diff_rounded = round(diff, 2)
                                category_creep_warnings.append(
                                    {
                                        "category": cat_str,
                                        "baseline_avg": base_rounded,
                                        "recent_avg": rec_rounded,
                                        "diff": diff_rounded,
                                        "baseline_avg_monthly": base_rounded,
                                        "recent_avg_monthly": rec_rounded,
                                        "monthly_increase": diff_rounded,
                                        "pct_increase": pct_inc,
                                    }
                                )
                    category_creep_warnings.sort(key=lambda x: x["diff"], reverse=True)

    return {
        "one_off_candidates": one_off_candidates,
        "spend_rescue_opportunities": spend_rescue_opportunities,
        "category_creep_warnings": category_creep_warnings,
        "recurring_candidates": recurring_candidates,
        "ignored_recurring": sorted(ignore_recurring),
        "subscription_candidates": subscription_candidates,
        "standardisation_suggestions": standardisation_suggestions,
    }


def build_wealth_data(
    df: pd.DataFrame,
    assets_data: dict[str, dict[str, float]],
    debts_data: dict[str, Any] | None = None,
    ignore_legacy: bool = True,
    timeframe: str = "All Time",
) -> dict[str, Any]:
    """Compute Net Worth series, Asset Balance timeline, and Internal Wealth Movements."""
    default_assets = [
        "Trading 212 S&S ISA",
        "Trading 212 Cash ISA",
        "Crypto",
        "Monzo savings",
    ]
    known_set: set[str] = set()
    for _, month_map in assets_data.items():
        if isinstance(month_map, dict):
            known_set.update(month_map.keys())
    known_assets = sorted(known_set) if known_set else default_assets

    if debts_data is None:
        debts_data = {"loans": {}, "balances": {}}

    loans_metadata: dict[str, dict[str, float]] = debts_data.get("loans", {})
    debts_by_date: dict[str, dict[str, float]] = debts_data.get("balances", {})

    known_debts_set: set[str] = set(loans_metadata.keys())
    for _, b_map in debts_by_date.items():
        if isinstance(b_map, dict):
            known_debts_set.update(b_map.keys())
    known_debts = sorted(known_debts_set)

    all_dates = sorted(set(assets_data.keys()).union(debts_by_date.keys()))

    current_assets: dict[str, float] = {}
    current_debts: dict[str, float] = {}
    net_worth_series: list[dict[str, Any]] = []
    asset_timeline: list[dict[str, Any]] = []

    for d in all_dates:
        if d in assets_data and isinstance(assets_data[d], dict):
            for k, v in assets_data[d].items():
                if v is not None:
                    current_assets[str(k)] = round(float(v), 2)
        if d in debts_by_date and isinstance(debts_by_date[d], dict):
            for k, v in debts_by_date[d].items():
                if v is not None:
                    current_debts[str(k)] = round(float(v), 2)

        d_assets = round(sum(current_assets.values()), 2)
        d_debts = round(sum(current_debts.values()), 2)
        d_nw = round(d_assets - d_debts, 2)

        net_worth_series.append(
            {
                "date": d,
                "month": d,
                "total": d_nw,
                "assets": d_assets,
                "debts": d_debts,
            }
        )

        entry: dict[str, Any] = {"date": d, "month": d}
        for a_name in known_assets:
            entry[a_name] = round(float(current_assets.get(a_name, 0.0)), 2)
        asset_timeline.append(entry)

    latest_assets_total = round(sum(current_assets.values()), 2)
    latest_debts_total = round(sum(current_debts.values()), 2)
    latest_nw = net_worth_series[-1]["total"] if net_worth_series else 0.0
    prev_nw = net_worth_series[-2]["total"] if len(net_worth_series) >= 2 else latest_nw
    nw_delta = round(latest_nw - prev_nw, 2)

    loans_summary: list[dict[str, Any]] = []
    for loan in known_debts:
        curr_bal = round(float(current_debts.get(loan, 0.0)), 2)
        orig = 0.0
        if loan in loans_metadata and isinstance(loans_metadata[loan], dict):
            orig = float(loans_metadata[loan].get("original_amount", 0.0))
        if orig <= 0.0:
            past_bals = [
                float(b[loan]) for b in debts_by_date.values() if isinstance(b, dict) and loan in b
            ]
            orig = max(past_bals) if past_bals else curr_bal

        orig = round(orig, 2)
        repaid = round(max(0.0, orig - curr_bal), 2)
        pct = round((repaid / orig * 100.0), 1) if orig > 0.0 else 0.0

        loans_summary.append(
            {
                "name": loan,
                "original_amount": orig,
                "current_balance": curr_bal,
                "repaid_amount": repaid,
                "pct_repaid": pct,
            }
        )

    # Internal movements
    internal_timeline: list[dict[str, Any]] = []
    internal_transactions: list[dict[str, Any]] = []
    if not df.empty:
        int_df = df[df["Category"].isin(INTERNAL_CATEGORIES)].copy()
        if ignore_legacy:
            int_df = int_df[int_df["Date"] >= pd.Timestamp("2020-01-01")]

        if timeframe != "All Time" and not int_df.empty:
            today = pd.Timestamp.now().normalize()
            offsets = {
                "Last 12 Months": pd.DateOffset(months=12),
                "Last 2 Years": pd.DateOffset(years=2),
                "Last 3 Years": pd.DateOffset(years=3),
                "Last 4 Years": pd.DateOffset(years=4),
            }
            if timeframe in offsets:
                int_df = int_df[int_df["Date"] >= (today - offsets[timeframe])]

        if not int_df.empty:
            int_df["Month_Year"] = int_df["Date"].dt.to_period("M").astype(str)
            piv = (
                int_df.groupby(["Month_Year", "Category"])["Amount"]
                .sum()
                .unstack(fill_value=0.0)
                .reset_index()
            )
            for _, r in piv.iterrows():
                row_dict: dict[str, Any] = {"month": str(r["Month_Year"])}
                for cat in INTERNAL_CATEGORIES:
                    if cat in piv.columns:
                        row_dict[cat] = round(float(r[cat]), 2)
                internal_timeline.append(row_dict)

            for _, r in int_df.sort_values("Date", ascending=False).iterrows():
                internal_transactions.append(
                    {
                        "Date": r["Date"].strftime("%d/%m/%Y"),
                        "Name": str(r["Name"]),
                        "Amount": round(float(r["Amount"]), 2),
                        "Transaction_Type": str(r["Transaction_Type"]),
                        "Bank": str(r["Bank"]),
                        "Category": str(r["Category"]),
                        "Notes": str(r["Notes"]),
                    }
                )

    return {
        "known_assets": known_assets,
        "known_debts": known_debts,
        "assets_by_month": assets_data,
        "debts_by_month": debts_by_date,
        "latest_month": all_dates[-1] if all_dates else pd.Timestamp.now().strftime("%Y-%m"),
        "latest_date": all_dates[-1] if all_dates else pd.Timestamp.now().strftime("%Y-%m-%d"),
        "latest_balances": current_assets,
        "latest_debts": current_debts,
        "latest_assets_total": latest_assets_total,
        "latest_debts_total": latest_debts_total,
        "latest_net_worth": latest_nw,
        "net_worth_delta": nw_delta,
        "loans_summary": loans_summary,
        "net_worth_series": net_worth_series,
        "asset_timeline": asset_timeline,
        "internal_timeline": internal_timeline,
        "internal_transactions": internal_transactions,
    }
