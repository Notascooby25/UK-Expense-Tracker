"""Unit tests for backend/analytics.py wealth and net worth analytics."""

import pandas as pd
from backend.analytics import build_wealth_data


def test_build_wealth_data_with_debts():
    assets_data = {
        "2026-09-30": {"Savings": 10000.0},
        "2026-10-31": {"Savings": 12000.0},
    }
    debts_data = {
        "loans": {"Monzo Loan": {"original_amount": 5000.0}},
        "balances": {
            "2026-10-18": {"Monzo Loan": 4850.0},
        },
    }

    result = build_wealth_data(pd.DataFrame(), assets_data, debts_data)

    assert result["latest_assets_total"] == 12000.0
    assert result["latest_debts_total"] == 4850.0
    assert result["latest_net_worth"] == 7150.0
    assert len(result["loans_summary"]) == 1
    assert result["loans_summary"][0]["name"] == "Monzo Loan"
    assert result["loans_summary"][0]["original_amount"] == 5000.0
    assert result["loans_summary"][0]["current_balance"] == 4850.0
    assert result["loans_summary"][0]["repaid_amount"] == 150.0
    assert result["loans_summary"][0]["pct_repaid"] == 3.0


def test_build_wealth_data_forward_fills_timeline():
    assets_data = {
        "2026-09-30": {"Savings": 10000.0},
        "2026-10-31": {"Savings": 12000.0},
    }
    debts_data = {
        "loans": {"Monzo Loan": {"original_amount": 5000.0}},
        "balances": {
            "2026-10-18": {"Monzo Loan": 4850.0},
        },
    }

    result = build_wealth_data(pd.DataFrame(), assets_data, debts_data)
    timeline = result["net_worth_series"]
    # Dates present in order: 2026-09-30, 2026-10-18, 2026-10-31
    assert len(timeline) == 3
    # On 2026-09-30: Savings=10000, Debt=0 -> NW=10000
    assert timeline[0]["date"] == "2026-09-30"
    assert timeline[0]["assets"] == 10000.0
    assert timeline[0]["debts"] == 0.0
    assert timeline[0]["total"] == 10000.0

    # On 2026-10-18: Savings carried forward (10000), Debt=4850 -> NW=5150
    assert timeline[1]["date"] == "2026-10-18"
    assert timeline[1]["assets"] == 10000.0
    assert timeline[1]["debts"] == 4850.0
    assert timeline[1]["total"] == 5150.0

    # On 2026-10-31: Savings updated (12000), Debt carried forward (4850) -> NW=7150
    assert timeline[2]["date"] == "2026-10-31"
    assert timeline[2]["assets"] == 12000.0
    assert timeline[2]["debts"] == 4850.0
    assert timeline[2]["total"] == 7150.0


def test_dashboard_excludes_individual_exceptional_transactions():
    """Verify individual Is_Exceptional transactions are excluded from dashboard and tracked in summary."""
    from backend.analytics import prepare_filtered_dashboard_df

    # "This Month" compares against today, so these rows must always be this month.
    today = pd.Timestamp.now().normalize()
    df = pd.DataFrame(
        [
            {
                "Date": today,
                "Name": "Pret A Manger",
                "Amount": 4.50,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Dining Out",
                "Notes": "",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            },
            {
                "Date": today,
                "Name": "Apple Store",
                "Amount": 799.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Shopping",
                "Notes": "Replacement phone",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": True,
            },
        ]
    )

    settings = {"exceptional_categories": [], "committed_categories": []}
    filters = {
        "exclude_exceptional": True,
        "time_mode": "Rolling Period",
        "selected_period": "This Month",
    }

    df_filtered, months, _, exc_summary = prepare_filtered_dashboard_df(df, settings, filters)

    # Excluded from active filtered dataframe
    assert len(df_filtered) == 1
    assert df_filtered.iloc[0]["Name"] == "Pret A Manger"

    # Present in exceptional summary
    assert len(exc_summary) == 1
    assert exc_summary[0]["category"] == "Shopping"
    assert exc_summary[0]["total"] == 799.00
    assert exc_summary[0]["count"] == 1


def test_spike_detection_with_time_horizon_and_dismissal_signature():
    """Verify spike candidates respect time horizons and dismissal signatures."""
    from backend.analytics import build_intelligence_data

    df = pd.DataFrame(
        [
            # Normal shopping transactions
            {
                "Date": pd.Timestamp("2026-05-01"),
                "Name": "Amazon",
                "Amount": 25.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Shopping",
                "Notes": "",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            },
            {
                "Date": pd.Timestamp("2026-06-01"),
                "Name": "Argos",
                "Amount": 30.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Shopping",
                "Notes": "",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            },
            {
                "Date": pd.Timestamp("2026-07-01"),
                "Name": "IKEA",
                "Amount": 40.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Shopping",
                "Notes": "",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            },
            # Outlier spike in 2026
            {
                "Date": pd.Timestamp("2026-10-01"),
                "Name": "Apple Store",
                "Amount": 650.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Shopping",
                "Notes": "Broken phone replacement",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            },
            # Outlier spike in 2025
            {
                "Date": pd.Timestamp("2025-04-10"),
                "Name": "B&Q",
                "Amount": 450.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Home",
                "Notes": "Garden patio",
                "Financial_Year": "2025/26",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            },
        ]
    )

    settings = {"ignore_exceptional_candidates": []}

    # 1. Horizon 2026 only catches the Apple Store spike
    intel_2026 = build_intelligence_data(df, settings, horizon="2026")
    candidates_2026 = intel_2026["one_off_candidates"]
    assert len(candidates_2026) == 1
    assert candidates_2026[0]["name"] == "Apple Store"
    assert candidates_2026[0]["amount"] == 650.00

    # 2. Dismissing Apple Store with signature suppresses it
    apple_cand = candidates_2026[0]
    assert "category_median" in apple_cand
    assert "notes" in apple_cand
    assert isinstance(apple_cand["category_median"], float)
    apple_sig = apple_cand["signature"]
    settings_dismissed = {"ignore_exceptional_candidates": [apple_sig]}
    intel_dismissed = build_intelligence_data(df, settings_dismissed, horizon="2026")
    assert len(intel_dismissed["one_off_candidates"]) == 0

    # 3. Horizon 2025 catches the B&Q spike
    intel_2025 = build_intelligence_data(df, settings, horizon="2025")
    assert any(c["name"] == "B&Q" for c in intel_2025["one_off_candidates"])


def test_spend_rescuer_lifestyle_habits_and_category_creep():
    """Verify Spend Rescuer identifies repeat lifestyle habits and category creep."""
    from backend.analytics import build_intelligence_data

    # Multiple small coffees across 3 months
    rows = []
    for m in [8, 9, 10]:
        for d in [5, 12, 19, 26]:
            rows.append(
                {
                    "Date": pd.Timestamp(f"2026-{m:02d}-{d:02d}"),
                    "Name": "Pret A Manger",
                    "Amount": 4.25,
                    "Transaction_Type": "Expense",
                    "Bank": "Monzo",
                    "Category": "Dining Out",
                    "Notes": "",
                    "Financial_Year": "2026/27",
                    "Is_Subscription": False,
                    "Is_Exceptional": False,
                }
            )

    # Category creep in Groceries: 6-month baseline ~£200/mo (Jan-Jun), recent 3 months ~£450/mo (Aug-Oct)
    for m in range(1, 7):
        rows.append(
            {
                "Date": pd.Timestamp(f"2026-{m:02d}-15"),
                "Name": "Tesco",
                "Amount": 200.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Groceries",
                "Notes": "",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            }
        )
    for m in [8, 9, 10]:
        rows.append(
            {
                "Date": pd.Timestamp(f"2026-{m:02d}-15"),
                "Name": "Tesco",
                "Amount": 450.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Groceries",
                "Notes": "",
                "Financial_Year": "2026/27",
                "Is_Subscription": False,
                "Is_Exceptional": False,
            }
        )

    df = pd.DataFrame(rows)
    settings = {}
    intel = build_intelligence_data(df, settings, horizon="2026")

    # 1. Pret should be recognized under Coffee & Cafes
    habits = intel["spend_rescue_opportunities"]
    assert len(habits) >= 1
    coffee_habit = next(h for h in habits if h["habit"] == "Coffee & Cafes")
    assert coffee_habit["transaction_count"] == 12
    assert coffee_habit["annual_projected"] > 0
    assert coffee_habit["annual_savings_50pct"] > 0
    assert "sample_merchants" in coffee_habit
    assert "Pret A Manger" in coffee_habit["sample_merchants"]

    # 2. Groceries should trigger creep alert with frontend keys
    creep = intel["category_creep_warnings"]
    groc_creep = next(c for c in creep if c["category"] == "Groceries")
    assert groc_creep["baseline_avg_monthly"] == 200.0
    assert groc_creep["recent_avg_monthly"] == 450.0
    assert groc_creep["monthly_increase"] == 250.0
    assert groc_creep["pct_increase"] == 125.0


def _make_tx(
    date: str,
    name: str,
    amount: float,
    tx_type: str = "Expense",
    category: str = "Groceries",
    bank: str = "Monzo",
    fy: str = "2025/26",
    is_exceptional: bool = False,
) -> dict:
    return {
        "Date": pd.Timestamp(date),
        "Name": name,
        "Amount": amount,
        "Transaction_Type": tx_type,
        "Bank": bank,
        "Category": category,
        "Notes": "",
        "Financial_Year": fy,
        "Is_Subscription": False,
        "Is_Exceptional": is_exceptional,
    }


def test_dashboard_calendar_year_all_with_month_filter_divides_by_distinct_months():
    """Calendar Year='All' + specific month selected must divide by distinct year-months, not 1."""
    from backend.analytics import build_dashboard_data

    df = pd.DataFrame(
        [
            _make_tx("2023-01-15", "Tesco", 300.0, fy="2022/23"),
            _make_tx("2024-01-15", "Tesco", 300.0, fy="2023/24"),
            _make_tx("2025-01-15", "Tesco", 300.0, fy="2024/25"),
        ]
    )
    res = build_dashboard_data(
        df,
        {"committed_categories": []},
        {"time_mode": "Calendar Year", "selected_period": "All", "months": ["January"]},
    )
    assert res["metrics"]["months_in_period"] == 3
    assert res["metrics"]["avg_monthly_spend"] == 300.0


def test_dashboard_rolling_period_caps_divisor_to_available_months():
    """Rolling Period with sparse history caps divisor at actual available months."""
    from backend.analytics import build_dashboard_data

    now = pd.Timestamp.now().normalize()
    m1 = (now - pd.DateOffset(months=3)).replace(day=15).strftime("%Y-%m-%d")
    m2 = (now - pd.DateOffset(months=2)).replace(day=15).strftime("%Y-%m-%d")
    m3 = (now - pd.DateOffset(months=1)).replace(day=15).strftime("%Y-%m-%d")

    df = pd.DataFrame(
        [
            _make_tx(m1, "Tesco", 200.0),
            _make_tx(m2, "Tesco", 200.0),
            _make_tx(m3, "Tesco", 200.0),
        ]
    )
    res = build_dashboard_data(
        df,
        {"committed_categories": []},
        {"time_mode": "Rolling Period", "selected_period": "Last 12 Months"},
    )
    assert res["metrics"]["months_in_period"] == 3
    assert res["metrics"]["avg_monthly_spend"] == 200.0


def test_dashboard_excludes_current_incomplete_month_from_multi_month_averages_and_recent_delta():
    """Multi-month averages and Recent Month Insight exclude the current unfinished month."""
    from backend.analytics import build_dashboard_data

    now = pd.Timestamp.now().normalize()
    cur_date = now.replace(day=1).strftime("%Y-%m-%d")
    m1_dt = (now - pd.DateOffset(months=2)).replace(day=15)
    m2_dt = (now - pd.DateOffset(months=1)).replace(day=15)
    m2_ym = m2_dt.to_period("M").strftime("%Y-%m")

    df = pd.DataFrame(
        [
            _make_tx(
                m1_dt.strftime("%Y-%m-%d"), "Employer", 3000.0, tx_type="Income", category="Income"
            ),
            _make_tx(m1_dt.strftime("%Y-%m-%d"), "Tesco", 400.0),
            _make_tx(
                m2_dt.strftime("%Y-%m-%d"), "Employer", 3000.0, tx_type="Income", category="Income"
            ),
            _make_tx(m2_dt.strftime("%Y-%m-%d"), "Tesco", 600.0),
            # Current unfinished month with a single tiny £10 spend
            _make_tx(cur_date, "Pret", 10.0),
        ]
    )
    res = build_dashboard_data(
        df,
        {"committed_categories": []},
        {"time_mode": "Financial Year", "selected_period": "All"},
    )
    assert res["metrics"]["months_in_period"] == 2
    assert res["metrics"]["excluded_current_month"] is True
    assert res["metrics"]["avg_income"] == 3000.0
    assert res["metrics"]["avg_monthly_spend"] == 500.0
    # Recent Month Insight compares the latest COMPLETED month (m2: £600) vs prior (m1: £400)
    assert res["recent_delta"] is not None
    assert res["recent_delta"]["month"] == m2_ym
    assert res["recent_delta"]["variable_actual"] == 600.0
    assert res["recent_delta"]["variable_avg"] == 400.0
    assert res["recent_delta"]["variable_diff"] == 200.0


def test_dashboard_charts_subtract_refunds_for_net_spend():
    """All dashboard charts and breakdowns must subtract refunds consistently with KPIs."""
    from backend.analytics import build_dashboard_data

    df = pd.DataFrame(
        [
            _make_tx("2025-05-01", "Employer", 2000.0, tx_type="Income", category="Income"),
            _make_tx("2025-05-05", "Zara", 500.0, tx_type="Expense", category="Shopping"),
            _make_tx("2025-05-06", "Zara", 500.0, tx_type="Income", category="Shopping"),
            _make_tx("2025-05-10", "Tesco", 200.0, tx_type="Expense", category="Groceries"),
            # Net-negative variable category (refund > expense)
            _make_tx("2025-05-12", "EasyJet", 50.0, tx_type="Expense", category="Holidays"),
            _make_tx("2025-05-13", "EasyJet", 100.0, tx_type="Income", category="Holidays"),
        ]
    )
    res = build_dashboard_data(
        df,
        {"committed_categories": []},
        {"time_mode": "Calendar Year", "selected_period": "2025"},
    )

    # Net spend = (500-500) + 200 + (50-100) = 150.0
    assert res["metrics"]["net_expenses"] == 150.0
    assert res["metrics"]["avg_monthly_spend"] == 150.0

    # Monthly cashflow chart must reflect net variable spend (150.0), not gross (750.0)
    assert len(res["charts"]["monthly_cashflow"]) == 1
    assert res["charts"]["monthly_cashflow"][0]["variable"] == 150.0
    assert res["charts"]["monthly_cashflow"][0]["total_expense"] == 150.0

    # Cumulative wealth chart must end at 2000 - 150 = 1850.0 (not 2000 - 750 = 1250.0)
    assert res["charts"]["cumulative_wealth"][-1]["cumulative"] == 1850.0

    # Top categories / merchants / bank-category should exclude fully refunded Zara/Shopping (net 0)
    top_cat_map = {x["category"]: x["amount"] for x in res["charts"]["top_categories"]}
    assert "Shopping" not in top_cat_map
    assert top_cat_map == {"Groceries": 200.0}

    top_merch_map = {x["merchant"]: x["amount"] for x in res["charts"]["top_merchants"]}
    assert "Zara" not in top_merch_map
    assert top_merch_map == {"Tesco": 200.0}

    # Cashflow breakdown variable_total matches KPI avg_monthly_spend (150.0) and includes net-negative Holidays
    assert res["cashflow_breakdown"]["variable_total"] == 150.0
    var_map = {x["category"]: x["avg_monthly"] for x in res["cashflow_breakdown"]["variable"]}
    assert var_map["Holidays"] == -50.0


def test_dashboard_exclude_categories_filter_is_applied():
    """exclude_categories filter must remove specified categories from dashboard data."""
    from backend.analytics import build_dashboard_data

    df = pd.DataFrame(
        [
            _make_tx("2025-05-10", "Tesco", 200.0, category="Groceries"),
            _make_tx("2025-05-11", "Nandos", 50.0, category="Dining Out"),
        ]
    )
    res = build_dashboard_data(
        df,
        {"committed_categories": []},
        {
            "time_mode": "Calendar Year",
            "selected_period": "2025",
            "exclude_categories": ["Dining Out"],
        },
    )
    assert res["metrics"]["net_expenses"] == 200.0


def test_category_drilldown_respects_exclude_exceptional_for_normal_categories():
    """Normal category drilldown honours exclude_exceptional; explicit exceptional category still shows."""
    from backend.analytics import build_category_drilldown

    df = pd.DataFrame(
        [
            _make_tx("2025-05-10", "Amazon", 40.0, category="Shopping", is_exceptional=False),
            _make_tx("2025-05-11", "Apple Store", 800.0, category="Shopping", is_exceptional=True),
            _make_tx("2025-05-12", "Builder", 2000.0, category="Renovation", is_exceptional=False),
        ]
    )
    settings = {"committed_categories": [], "exceptional_categories": ["Renovation"]}
    base_filters = {
        "time_mode": "Calendar Year",
        "selected_period": "2025",
        "exclude_exceptional": True,
    }

    # Clicking normal category "Shopping" with exclude_exceptional=True excludes the £800 one-off
    normal = build_category_drilldown(df, settings, base_filters, "Shopping")
    assert normal["total_expenditure"] == 40.0
    assert len(normal["transactions"]) == 1

    # Explicitly inspecting with exclude_exceptional=False includes the £800 one-off
    with_oneoffs = build_category_drilldown(
        df, settings, {**base_filters, "exclude_exceptional": False}, "Shopping"
    )
    assert with_oneoffs["total_expenditure"] == 840.0
    assert len(with_oneoffs["transactions"]) == 2

    # Clicking an exceptional category ("Renovation") always shows its transactions
    exc_cat = build_category_drilldown(df, settings, base_filters, "Renovation")
    assert exc_cat["total_expenditure"] == 2000.0


def test_category_creep_excludes_current_incomplete_month():
    """Category Creep Warnings must compare completed months, ignoring a partial current month."""
    from backend.analytics import build_intelligence_data

    now = pd.Timestamp.now().normalize()
    rows = []
    # 6 baseline completed months at £200/mo, then 3 recent completed months at £450/mo
    for offset in range(9, 3, -1):
        dt = (now - pd.DateOffset(months=offset)).replace(day=15).strftime("%Y-%m-%d")
        rows.append(_make_tx(dt, "Tesco", 200.0, category="Groceries"))
    for offset in range(3, 0, -1):
        dt = (now - pd.DateOffset(months=offset)).replace(day=15).strftime("%Y-%m-%d")
        rows.append(_make_tx(dt, "Tesco", 450.0, category="Groceries"))
    # Current incomplete month with only £5 spent so far
    rows.append(
        _make_tx(now.replace(day=1).strftime("%Y-%m-%d"), "Tesco", 5.0, category="Groceries")
    )

    intel = build_intelligence_data(pd.DataFrame(rows), {}, horizon="all")
    creep = intel["category_creep_warnings"]
    groc_creep = next(c for c in creep if c["category"] == "Groceries")
    assert groc_creep["baseline_avg_monthly"] == 200.0
    assert groc_creep["recent_avg_monthly"] == 450.0


def test_configurable_true_income_categories_and_default_fallback():
    """Custom true_income_categories classifies custom revenue as True Income; omitted falls back to defaults."""
    from backend.analytics import build_dashboard_data
    from backend.storage import TRUE_INCOME_CATEGORIES, with_default_settings

    df = pd.DataFrame(
        [
            _make_tx("2025-05-01", "Employer", 3000.0, tx_type="Income", category="Salary"),
            _make_tx(
                "2025-05-10", "Client Co", 1200.0, tx_type="Income", category="Self-Employment"
            ),
            _make_tx("2025-05-15", "Tesco", 200.0, tx_type="Expense", category="Groceries"),
            _make_tx("2025-05-16", "Tesco", 25.0, tx_type="Income", category="Groceries"),
        ]
    )
    filters = {"time_mode": "Calendar Year", "selected_period": "2025"}

    # Without custom setting: default 6 categories apply, so Self-Employment Income acts as a Variable Refund
    res_default = build_dashboard_data(df, {"committed_categories": []}, filters)
    assert res_default["metrics"]["total_income"] == 3000.0
    assert res_default["metrics"]["variable_expenses"] == -1025.0  # (200 - 25) - 1200

    # With custom setting adding Self-Employment: total_income includes £1200 and Groceries refund stays -£25
    res_custom = build_dashboard_data(
        df,
        {"committed_categories": [], "true_income_categories": ["Salary", "Self-Employment"]},
        filters,
    )
    assert res_custom["metrics"]["total_income"] == 4200.0
    assert res_custom["metrics"]["variable_expenses"] == 175.0

    # with_default_settings keeps explicit empty list, and fills missing key with defaults
    assert with_default_settings({}, "Personal")["true_income_categories"] == list(
        TRUE_INCOME_CATEGORIES
    )
    assert (
        with_default_settings({"true_income_categories": []}, "Personal")["true_income_categories"]
        == []
    )


def test_category_drilldown_returns_contiguous_12_month_trend_and_income_flag():
    """build_category_drilldown returns 12 contiguous months (with £0 months) even in single-month view."""
    from backend.analytics import build_category_drilldown

    df = pd.DataFrame(
        [
            # Earlier month inside 12-month trailing window ending May 2025
            _make_tx("2024-08-10", "Tesco", 150.0, category="Groceries"),
            # Refund month inside window
            _make_tx("2025-02-12", "Tesco", 100.0, tx_type="Expense", category="Groceries"),
            _make_tx("2025-02-14", "Tesco", 30.0, tx_type="Income", category="Groceries"),
            # Active selected month (May 2025)
            _make_tx("2025-05-05", "Tesco", 220.0, category="Groceries"),
            # Custom True Income category
            _make_tx("2025-05-20", "Client Co", 950.0, tx_type="Income", category="Freelance"),
        ]
    )
    settings = {
        "committed_categories": [],
        "true_income_categories": ["Salary", "Freelance"],
    }
    filters = {
        "time_mode": "Calendar Year",
        "selected_period": "2025",
        "months": ["May"],
    }

    groc_drill = build_category_drilldown(df, settings, filters, "Groceries")
    assert groc_drill["is_income_category"] is False
    assert groc_drill["total_expenditure"] == 220.0
    trend = groc_drill["monthly_trend"]
    assert len(trend) == 12
    assert trend[0]["month"] == "2024-06"
    assert trend[-1]["month"] == "2025-05"
    by_month = {pt["month"]: pt for pt in trend}
    assert by_month["2024-07"]["net_spend"] == 0.0
    assert by_month["2024-08"]["net_spend"] == 150.0
    assert by_month["2025-02"]["expenses"] == 100.0
    assert by_month["2025-02"]["income"] == 30.0
    assert by_month["2025-02"]["net_spend"] == 70.0
    assert by_month["2025-05"]["net_spend"] == 220.0

    inc_drill = build_category_drilldown(df, settings, filters, "Freelance")
    assert inc_drill["is_income_category"] is True
    assert inc_drill["monthly_trend"][-1]["net_income"] == 950.0
