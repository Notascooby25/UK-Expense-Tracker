"""Integration tests for FastAPI authentication, analytics, and REST endpoints."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.storage import load_settings, save_settings, save_transactions


DUMMY_CRED = "secret123"  # pragma: allowlist secret
WRONG_CRED = "wrong123"  # pragma: allowlist secret


@pytest.fixture()
def api_env(tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """Configure isolated temporary data directory and dev auth for API tests."""
    monkeypatch.setenv("EXPENSE_TRACKER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("EXPENSE_TRACKER_ENV", "development")
    monkeypatch.setenv("EXPENSE_TRACKER_REQUIRE_AUTH_SECRETS", "false")
    monkeypatch.setenv("EXPENSE_TRACKER_DEV_FALLBACK_USER", "admin")
    monkeypatch.setenv("EXPENSE_TRACKER_DEV_FALLBACK_PASS", DUMMY_CRED)
    monkeypatch.setenv("EXPENSE_TRACKER_SECRETS_FILE", str(tmp_path / "nonexistent_secrets.toml"))

    sample_df = pd.DataFrame(
        [
            {
                "Date": pd.Timestamp("2026-01-15"),
                "Name": "ACME Corp",
                "Amount": 3000.00,
                "Transaction_Type": "Income",
                "Bank": "Monzo",
                "Category": "Salary",
                "Notes": "Jan pay",
                "Financial_Year": "2025-2026",
                "Is_Subscription": False,
            },
            {
                "Date": pd.Timestamp("2026-01-18"),
                "Name": "Council Tax",
                "Amount": 150.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Bills",
                "Notes": "",
                "Financial_Year": "2025-2026",
                "Is_Subscription": False,
            },
            {
                "Date": pd.Timestamp("2026-01-20"),
                "Name": "Tesco",
                "Amount": 80.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Groceries",
                "Notes": "Food",
                "Financial_Year": "2025-2026",
                "Is_Subscription": False,
            },
            {
                "Date": pd.Timestamp("2026-02-15"),
                "Name": "ACME Corp",
                "Amount": 3000.00,
                "Transaction_Type": "Income",
                "Bank": "Monzo",
                "Category": "Salary",
                "Notes": "Feb pay",
                "Financial_Year": "2025-2026",
                "Is_Subscription": False,
            },
            {
                "Date": pd.Timestamp("2026-02-18"),
                "Name": "Council Tax",
                "Amount": 150.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Bills",
                "Notes": "",
                "Financial_Year": "2025-2026",
                "Is_Subscription": False,
            },
            {
                "Date": pd.Timestamp("2026-02-22"),
                "Name": "Netflix",
                "Amount": 10.99,
                "Transaction_Type": "Expense",
                "Bank": "HSBC",
                "Category": "Grocerys",  # Intentional typo for standardisation test
                "Notes": "stream",
                "Financial_Year": "2025-2026",
                "Is_Subscription": False,
            },
            {
                "Date": pd.Timestamp("2026-02-25"),
                "Name": "Monzo Pot",
                "Amount": 400.00,
                "Transaction_Type": "Expense",
                "Bank": "Monzo",
                "Category": "Savings",
                "Notes": "ISA transfer",
                "Financial_Year": "2025-2026",
                "Is_Subscription": False,
            },
        ]
    )
    save_transactions("Personal", sample_df)
    save_settings(
        "Personal",
        {
            "committed_categories": ["Bills"],
            "custom_categories": ["Entertainment"],
            "auto_rules": [
                {
                    "name_contains": "Tesco",
                    "notes_contains": "lunch",
                    "max_amount": 15.0,
                    "category": "Eating Out",
                }
            ],
        },
    )
    return tmp_path


def test_auth_protection_and_login_flow(api_env, monkeypatch: pytest.MonkeyPatch):
    """Verify unauthenticated API calls return 401 and login issues valid session cookie."""
    client = TestClient(app)

    # Unauthenticated request to protected endpoint fails with 401
    r_unauth = client.get("/api/bootstrap")
    assert r_unauth.status_code == 401

    # Invalid password fails
    r_bad = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": WRONG_CRED, "remember_me": True},
    )
    assert r_bad.status_code == 401

    # Production mode without secrets.toml blocks login
    monkeypatch.setenv("EXPENSE_TRACKER_REQUIRE_AUTH_SECRETS", "true")
    r_prod = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": True},
    )
    assert r_prod.status_code == 503
    monkeypatch.setenv("EXPENSE_TRACKER_REQUIRE_AUTH_SECRETS", "false")

    # Valid login succeeds and sets session cookie
    r_ok = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": True},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["authenticated"] is True

    # Now bootstrap succeeds
    r_boot = client.get("/api/bootstrap?scope=Personal")
    assert r_boot.status_code == 200
    boot_data = r_boot.json()
    assert boot_data["scope"] == "Personal"
    assert "Groceries" in boot_data["master_categories"]


def test_dashboard_and_category_drilldown(api_env):
    """Verify dashboard KPIs, cashflow breakdown, and click-to-inspect drilldown."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    r_dash = client.get("/api/dashboard?scope=Personal")
    assert r_dash.status_code == 200
    dash = r_dash.json()

    assert dash["metrics"]["total_income"] == 6000.00
    assert dash["metrics"]["committed_expenses"] == 300.00
    assert dash["metrics"]["variable_expenses"] == 90.99
    assert dash["metrics"]["months_in_period"] == 2
    assert dash["metrics"]["avg_income"] == 3000.00
    assert dash["metrics"]["avg_baseline"] == 150.00

    # Click-to-inspect category drilldown for Bills
    r_drill = client.get("/api/dashboard/drilldown?scope=Personal&category=Bills")
    assert r_drill.status_code == 200
    drill = r_drill.json()
    assert drill["category"] == "Bills"
    assert drill["total_expenditure"] == 300.00
    assert len(drill["merchants"]) == 1
    assert drill["merchants"][0]["Name"] == "Council Tax"
    assert len(drill["transactions"]) == 2

    # Click-to-inspect category drilldown for Savings (Internal Category with hide_internal=True)
    r_drill_sav = client.get(
        "/api/dashboard/drilldown?scope=Personal&category=Savings&hide_internal=true"
    )
    assert r_drill_sav.status_code == 200
    drill_sav = r_drill_sav.json()
    assert drill_sav["category"] == "Savings"
    assert drill_sav["total_expenditure"] == 400.00
    assert len(drill_sav["merchants"]) == 1
    assert drill_sav["merchants"][0]["Name"] == "Monzo Pot"
    assert len(drill_sav["transactions"]) == 1
    assert drill_sav["transactions"][0]["Transaction_Type"] == "Expense"

    # Calendar Year with single month selection (February)
    r_dash_feb = client.get(
        "/api/dashboard?scope=Personal&time_mode=Calendar+Year&selected_period=2026&months=February"
    )
    assert r_dash_feb.status_code == 200
    dash_feb = r_dash_feb.json()
    assert dash_feb["metrics"]["months_in_period"] == 1
    assert dash_feb["metrics"]["total_income"] == 3000.00
    assert dash_feb["metrics"]["committed_expenses"] == 150.00
    assert dash_feb["metrics"]["variable_expenses"] == 10.99

    # Rolling Period with "This Month"
    r_dash_tm = client.get(
        "/api/dashboard?scope=Personal&time_mode=Rolling+Period&selected_period=This+Month"
    )
    assert r_dash_tm.status_code == 200
    dash_tm = r_dash_tm.json()
    assert "metrics" in dash_tm

    # Exceptional / One-off category exclusion test
    # Save Grocerys as an exceptional category
    save_settings(
        "Personal",
        {
            "committed_categories": ["Bills"],
            "exceptional_categories": ["Grocerys"],
        },
    )
    # With exclude_exceptional=true (default)
    r_dash_exc = client.get("/api/dashboard?scope=Personal&exclude_exceptional=true")
    assert r_dash_exc.status_code == 200
    dash_exc = r_dash_exc.json()
    assert "exceptional_summary" in dash_exc
    assert len(dash_exc["exceptional_summary"]) == 1
    assert dash_exc["exceptional_summary"][0]["category"] == "Grocerys"
    assert dash_exc["exceptional_summary"][0]["count"] == 1
    # Variable expenses (was 90.99 with Tesco £80 + Netflix £10.99) now drops by 10.99 to 80.00
    assert dash_exc["metrics"]["variable_expenses"] == 80.00

    # With exclude_exceptional=false
    r_dash_inc = client.get("/api/dashboard?scope=Personal&exclude_exceptional=false")
    assert r_dash_inc.status_code == 200
    dash_inc = r_dash_inc.json()
    assert dash_inc["metrics"]["variable_expenses"] == 90.99

    # Drilldown for exceptional category still returns transactions
    r_drill_exc = client.get(
        "/api/dashboard/drilldown?scope=Personal&category=Grocerys&exclude_exceptional=true"
    )
    assert r_drill_exc.status_code == 200
    drill_exc = r_drill_exc.json()
    assert drill_exc["category"] == "Grocerys"
    assert len(drill_exc["transactions"]) == 1


def test_transactions_filter_inline_edit_bulk_and_export(api_env):
    """Verify filtered inline edits preserve unfiltered rows, bulk actions save, and CSV exports."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # Filter by bank=HSBC (should match only Netflix row)
    r_tx = client.get("/api/transactions?scope=Personal&bank=HSBC")
    assert r_tx.status_code == 200
    tx_data = r_tx.json()
    assert tx_data["total"] == 1
    netflix_row = tx_data["rows"][0]
    row_id = netflix_row["row_id"]
    assert netflix_row["Name"] == "Netflix"

    # Inline edit Netflix row while filtered: change Date to 2026-04-10 (new FY 2026-2027) and Category
    r_patch = client.patch(
        f"/api/transactions/{row_id}?scope=Personal",
        json={"Date": "2026-04-10", "Category": "Subscriptions", "Amount": 12.99},
    )
    assert r_patch.status_code == 200
    updated_row = r_patch.json()["row"]
    assert updated_row["Category"] == "Subscriptions"
    assert updated_row["Financial_Year"] == "2026-2027"
    assert updated_row["Amount"] == 12.99

    # Verify all 7 rows still exist in the database
    r_all = client.get("/api/transactions?scope=Personal")
    assert r_all.json()["total"] == 7

    # Quick Add a new transaction
    r_add = client.post(
        "/api/transactions?scope=Personal",
        json={
            "Date": "2026-03-01",
            "Name": "Spotify",
            "Amount": 11.99,
            "Transaction_Type": "Expense",
            "Bank": "Monzo",
            "Category": "Subscriptions",
            "Notes": "Music",
            "Is_Subscription": False,
        },
    )
    assert r_add.status_code == 200
    # Smart dictionary should auto-flag Spotify as subscription
    r_all2 = client.get("/api/transactions?scope=Personal&search=Spotify")
    assert r_all2.json()["total"] == 1
    spotify_row = r_all2.json()["rows"][0]
    assert spotify_row["Is_Subscription"] is True

    # Bulk update and delete
    r_bulk_upd = client.post(
        "/api/transactions/bulk?scope=Personal",
        json={
            "action": "update",
            "row_ids": [spotify_row["row_id"]],
            "category": "Entertainment",
        },
    )
    assert r_bulk_upd.status_code == 200

    # Export CSV
    r_exp = client.get("/api/transactions/export?scope=Personal&search=Spotify")
    assert r_exp.status_code == 200
    assert "01/03/2026,Spotify,11.99,Expense,Monzo,Entertainment" in r_exp.text

    # Bulk delete Spotify row
    r_bulk_del = client.post(
        "/api/transactions/bulk?scope=Personal",
        json={"action": "delete", "row_ids": [spotify_row["row_id"]]},
    )
    assert r_bulk_del.status_code == 200
    assert client.get("/api/transactions?scope=Personal").json()["total"] == 7


def test_intelligence_wealth_and_settings_endpoints(api_env):
    """Verify 1-click intelligence actions, wealth balance logging, and settings/rules."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # Intelligence scan
    r_int = client.get("/api/intelligence?scope=Personal")
    assert r_int.status_code == 200
    intel = r_int.json()
    # Netflix should appear in subscription_candidates and standardisation_suggestions
    assert "Netflix" in [c["merchant"] for c in intel["subscription_candidates"]]
    assert any(
        s["From"] == "Grocerys" and s["Suggested"] == "Groceries"
        for s in intel["standardisation_suggestions"]
    )

    # 1-click flag subscription
    r_flag = client.post(
        "/api/intelligence/action?scope=Personal",
        json={"action": "flag_subscriptions", "merchants": ["Netflix"]},
    )
    assert r_flag.status_code == 200

    # 1-click apply category standardisation
    r_std = client.post(
        "/api/intelligence/action?scope=Personal",
        json={
            "action": "apply_standardisation",
            "from_category": "Grocerys",
            "to_category": "Groceries",
        },
    )
    assert r_std.status_code == 200

    # Wealth balances logging
    r_wealth_save = client.post(
        "/api/wealth/balances?scope=Personal",
        json={"month": "2026-02", "balances": {"Trading 212 S&S ISA": 12000.0, "Cash ISA": 4000.0}},
    )
    assert r_wealth_save.status_code == 200
    r_wealth = client.get("/api/wealth?scope=Personal")
    assert r_wealth.status_code == 200
    w_data = r_wealth.json()
    assert w_data["latest_net_worth"] == 16000.0
    assert len(w_data["internal_transactions"]) == 1

    # Settings rule tester
    r_test_rule = client.post(
        "/api/settings/test-rule?scope=Personal",
        json={"name": "Tesco Express", "notes": "quick lunch", "amount": 6.50},
    )
    assert r_test_rule.status_code == 200
    assert r_test_rule.json()["matched"] is True
    assert r_test_rule.json()["rule"]["category"] == "Eating Out"


def test_transactions_filter_by_date_range_and_months(api_env):
    """Verify /api/transactions supports date_from, date_to, and months filters matching Dashboard."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # Filter Bills in February 2026 via date_from / date_to
    r_feb = client.get(
        "/api/transactions?scope=Personal&category=Bills&date_from=2026-02-01&date_to=2026-02-28"
    )
    assert r_feb.status_code == 200
    feb_data = r_feb.json()
    assert feb_data["total"] == 1
    assert feb_data["rows"][0]["Date"] == "2026-02-18"

    # Filter Bills by explicit month name list (months=January) within full 2026 date range
    r_jan = client.get(
        "/api/transactions?scope=Personal&category=Bills&date_from=2026-01-01&date_to=2026-12-31&months=January"
    )
    assert r_jan.status_code == 200
    jan_data = r_jan.json()
    assert jan_data["total"] == 1
    assert jan_data["rows"][0]["Date"] == "2026-01-18"

    # Export CSV with months=January should only include the January row
    r_exp_jan = client.get(
        "/api/transactions/export?scope=Personal&category=Bills&date_from=2026-01-01&date_to=2026-12-31&months=January"
    )
    assert r_exp_jan.status_code == 200
    assert "18/01/2026,Council Tax" in r_exp_jan.text
    assert "18/02/2026,Council Tax" not in r_exp_jan.text


def test_transactions_multi_category_filter_and_preset_persistence(api_env):
    """Verify /api/transactions and /api/filters support multiple categories in query and preset persistence."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # 1. Multi-category query via categories=Bills,Groceries
    r_multi = client.get("/api/transactions?scope=Personal&categories=Bills,Groceries")
    assert r_multi.status_code == 200
    data = r_multi.json()
    assert data["total"] == 3  # 2 Bills (Council Tax Jan & Feb) + 1 Groceries (Tesco)
    names = {r["Name"] for r in data["rows"]}
    assert names == {"Council Tax", "Tesco"}

    # 2. Multi-category CSV export
    r_exp = client.get("/api/transactions/export?scope=Personal&categories=Bills,Groceries")
    assert r_exp.status_code == 200
    csv_text = r_exp.text
    assert "Council Tax" in csv_text
    assert "Tesco" in csv_text
    assert "ACME Corp" not in csv_text
    assert "Netflix" not in csv_text

    # 3. Filter Presets save & load with multiple categories
    preset_payload = {
        "Tax Deductions 2025-2026": {
            "fy": "2025-2026",
            "type": "Expense",
            "cats": ["Bills", "Groceries"],
            "merchant": "",
            "notes": "",
            "bank": "All",
        }
    }
    r_put = client.put("/api/filters?scope=Personal", json=preset_payload)
    assert r_put.status_code == 200
    put_data = r_put.json()
    assert put_data["saved"] is True
    assert "Tax Deductions 2025-2026" in put_data["saved_filters"]
    assert put_data["saved_filters"]["Tax Deductions 2025-2026"]["cats"] == ["Bills", "Groceries"]

    # Verify bootstrap returns the saved preset
    r_boot = client.get("/api/bootstrap?scope=Personal")
    assert r_boot.status_code == 200
    boot_data = r_boot.json()
    assert "Tax Deductions 2025-2026" in boot_data["saved_filters"]
    assert boot_data["saved_filters"]["Tax Deductions 2025-2026"]["cats"] == ["Bills", "Groceries"]


def test_transactions_filter_category_with_commas(api_env):
    """Verify filtering and export correctly match categories containing commas (e.g. 'Coffee, Drink & Snacks')."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # 1. Create a transaction with a category containing a comma
    create_resp = client.post(
        "/api/transactions?scope=Personal",
        json={
            "Date": "2026-02-20",
            "Name": "Costa Coffee",
            "Amount": 4.50,
            "Transaction_Type": "Expense",
            "Bank": "Monzo",
            "Category": "Coffee, Drink & Snacks",
            "Notes": "Morning latte",
            "Is_Subscription": False,
        },
    )
    assert create_resp.status_code == 200

    # 2. Query transactions using the category with a comma
    r_cat = client.get(
        "/api/transactions?scope=Personal&categories=Coffee%2C%20Drink%20%26%20Snacks"
    )
    assert r_cat.status_code == 200
    data = r_cat.json()
    assert data["total"] == 1
    assert data["rows"][0]["Name"] == "Costa Coffee"
    assert data["rows"][0]["Category"] == "Coffee, Drink & Snacks"

    # 3. Export transactions using the category with a comma
    r_exp = client.get(
        "/api/transactions/export?scope=Personal&categories=Coffee%2C%20Drink%20%26%20Snacks"
    )
    assert r_exp.status_code == 200
    assert "Costa Coffee" in r_exp.text
    assert "Coffee, Drink & Snacks" in r_exp.text

    # 4. Multi-category query combining comma category and normal category
    r_multi = client.get(
        "/api/transactions?scope=Personal&categories=Coffee%2C%20Drink%20%26%20Snacks&categories=Bills"
    )
    assert r_multi.status_code == 200
    multi_data = r_multi.json()
    assert multi_data["total"] == 3  # Costa Coffee + 2 Council Tax bills
    names = {r["Name"] for r in multi_data["rows"]}
    assert "Costa Coffee" in names
    assert "Council Tax" in names


def test_version_and_changelog_exposed_in_auth_and_bootstrap(api_env):
    """Verify /api/auth/status and /api/bootstrap expose current APP_VERSION and changelog."""
    from backend.changelog import APP_VERSION, CHANGELOG

    client = TestClient(app)

    r_status = client.get("/api/auth/status")
    assert r_status.status_code == 200
    status_data = r_status.json()
    assert status_data["version"] == APP_VERSION
    assert "changelog" in status_data
    assert len(status_data["changelog"]) == len(CHANGELOG)
    assert status_data["changelog"][0]["version"] == APP_VERSION
    assert status_data["changelog"][-1]["version"] == "0.1.0"

    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )
    r_boot = client.get("/api/bootstrap?scope=Personal")
    assert r_boot.status_code == 200
    boot_data = r_boot.json()
    assert boot_data["version"] == APP_VERSION
    assert boot_data["changelog"] == status_data["changelog"]


def test_wealth_delete_month_and_manage_accounts(api_env):
    """Verify deleting a month snapshot and renaming/deleting an account across wealth history."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    client.post(
        "/api/wealth/balances?scope=Personal",
        json={"month": "2026-01", "balances": {"Cash ISA": 3000.0, "Crytpo": 500.0}},
    )
    client.post(
        "/api/wealth/balances?scope=Personal",
        json={"month": "2026-02", "balances": {"Cash ISA": 4000.0, "Crytpo": 600.0}},
    )

    # Rename mistyped account "Crytpo" -> "Crypto" across all months
    r_ren = client.post(
        "/api/wealth/accounts?scope=Personal",
        json={"action": "rename", "account": "Crytpo", "new_name": "Crypto"},
    )
    assert r_ren.status_code == 200
    w_ren = r_ren.json()["wealth"]
    assert "Crypto" in w_ren["known_assets"]
    assert "Crytpo" not in w_ren["known_assets"]
    assert w_ren["assets_by_month"]["2026-02"]["Crypto"] == 600.0

    # Delete account "Crypto" across all months
    r_del_acc = client.post(
        "/api/wealth/accounts?scope=Personal",
        json={"action": "delete", "account": "Crypto"},
    )
    assert r_del_acc.status_code == 200
    w_del_acc = r_del_acc.json()["wealth"]
    assert "Crypto" not in w_del_acc["known_assets"]
    assert w_del_acc["latest_net_worth"] == 4000.0

    # Delete 2026-01 month snapshot completely
    r_del_month = client.delete("/api/wealth/balances/2026-01?scope=Personal")
    assert r_del_month.status_code == 200
    w_del_month = r_del_month.json()["wealth"]
    assert "2026-01" not in w_del_month["assets_by_month"]
    assert "2026-02" in w_del_month["assets_by_month"]

    # Saving empty balances for 2026-02 removes the month entry instead of leaving {}
    r_clear = client.post(
        "/api/wealth/balances?scope=Personal",
        json={"month": "2026-02", "balances": {}},
    )
    assert r_clear.status_code == 200
    assert "2026-02" not in r_clear.json()["wealth"]["assets_by_month"]


def test_resolve_sync_conflicts_endpoint(api_env):
    """Verify /api/sync/resolve-conflicts updates conflicting categories atomically."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    tx_before = client.get("/api/transactions?scope=Personal").json()
    target_row_id = tx_before["rows"][0]["row_id"]
    orig_cat = tx_before["rows"][0]["Category"]
    target_cat = "Holidays" if orig_cat != "Holidays" else "Eating Out"

    # Resolve conflict for target_row_id
    resp = client.post(
        "/api/sync/resolve-conflicts?scope=Personal",
        json={"resolutions": [{"row_id": target_row_id, "category": target_cat}]},
    )
    assert resp.status_code == 200
    assert resp.json()["saved"] is True
    assert resp.json()["applied_count"] == 1

    # Verify transaction row category was updated
    tx_after = client.get("/api/transactions?scope=Personal").json()
    row_after = next(r for r in tx_after["rows"] if r["row_id"] == target_row_id)
    assert row_after["Category"] == target_cat

    # Verify signature was remembered in resolved_conflicts and auto_rules was not polluted
    settings_after = load_settings("Personal")
    row_date = row_after["Date"]
    row_name = row_after["Name"]
    row_amt = round(float(row_after["Amount"]), 2)
    sig = f"{row_date}|{row_name}|{row_amt}"
    assert sig in settings_after.get("resolved_conflicts", {})
    assert settings_after["resolved_conflicts"][sig] == target_cat
    # Ensure no empty/wildcard auto-rules were created
    for r in settings_after.get("auto_rules", []):
        assert r.get("name_contains") or r.get("notes_contains")


def test_wealth_day_level_snapshots(api_env):
    """Verify logging balances on specific dates (YYYY-MM-DD), mixed date/month sorting, and date deletion."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # 1. Save an older monthly balance 2026-09
    r_month = client.post(
        "/api/wealth/balances?scope=Personal",
        json={"month": "2026-09", "balances": {"Trading 212": 14000.0, "Cash ISA": 4500.0}},
    )
    assert r_month.status_code == 200

    # 2. Save a specific date snapshot for 2026-10-30
    r_day1 = client.post(
        "/api/wealth/balances?scope=Personal",
        json={"date": "2026-10-30", "balances": {"Trading 212": 15000.0, "Cash ISA": 5000.0}},
    )
    assert r_day1.status_code == 200

    # 3. Save another snapshot close by on 2026-11-04
    r_day2 = client.post(
        "/api/wealth/balances?scope=Personal",
        json={"date": "2026-11-04", "balances": {"Trading 212": 15200.0, "Cash ISA": 5050.0}},
    )
    assert r_day2.status_code == 200

    w_data = r_day2.json()["wealth"]
    assert "2026-09" in w_data["assets_by_month"]
    assert "2026-10-30" in w_data["assets_by_month"]
    assert "2026-11-04" in w_data["assets_by_month"]

    # Verify chronological ordering in net_worth_series
    months_in_series = [entry["month"] for entry in w_data["net_worth_series"]]
    assert "2026-09" in months_in_series
    assert "2026-10-30" in months_in_series
    assert "2026-11-04" in months_in_series
    assert months_in_series.index("2026-09") < months_in_series.index("2026-10-30")
    assert months_in_series.index("2026-10-30") < months_in_series.index("2026-11-04")

    # Verify latest_balances reflect 2026-11-04
    assert w_data["latest_balances"]["Trading 212"] == 15200.0
    assert w_data["latest_net_worth"] == 20250.0

    # 4. Delete date snapshot 2026-10-30
    r_del = client.delete("/api/wealth/balances/2026-10-30?scope=Personal")
    assert r_del.status_code == 200
    w_del = r_del.json()["wealth"]
    assert "2026-10-30" not in w_del["assets_by_month"]
    assert "2026-11-04" in w_del["assets_by_month"]


def test_wealth_api_supports_debt_balances_and_summary(api_env):
    """Verify saving debts, calculating loan progress summary, and targeted deletion."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # 1. Save both asset and debt on date
    payload = {
        "date": "2026-10-18",
        "asset_balances": {"Savings": 10000.0},
        "debt_balances": {"Monzo Loan": 4850.0},
        "loans_metadata": {"Monzo Loan": {"original_amount": 5000.0}},
    }
    res = client.post("/api/wealth/balances?scope=Personal", json=payload)
    assert res.status_code == 200
    data = res.json()["wealth"]
    assert data["latest_net_worth"] == 5150.0
    assert data["latest_assets_total"] == 10000.0
    assert data["latest_debts_total"] == 4850.0
    assert len(data["loans_summary"]) == 1
    assert data["loans_summary"][0]["name"] == "Monzo Loan"
    assert data["loans_summary"][0]["original_amount"] == 5000.0
    assert data["loans_summary"][0]["repaid_amount"] == 150.0
    assert data["loans_summary"][0]["pct_repaid"] == 3.0

    # 2. Targeted delete: delete only debts for 2026-10-18, assets must be preserved!
    del_res = client.delete("/api/wealth/balances/2026-10-18?scope=Personal&target=debts")
    assert del_res.status_code == 200
    after_data = del_res.json()["wealth"]
    assert after_data["latest_assets_total"] == 10000.0
    assert after_data["latest_debts_total"] == 0.0
    assert after_data["latest_net_worth"] == 10000.0
    assert "2026-10-18" in after_data["assets_by_month"]
    assert "2026-10-18" not in after_data["debts_by_month"]


def test_intelligence_actions_and_patch_one_off(api_env):
    """Verify GET /api/intelligence with horizon, mark_one_off, dismiss_one_off, and PATCH Is_Exceptional."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # 1. Test GET /api/intelligence?horizon=2026
    res = client.get("/api/intelligence?horizon=2026&scope=Personal")
    assert res.status_code == 200
    data = res.json()
    assert "one_off_candidates" in data
    assert "spend_rescue_opportunities" in data
    assert "category_creep_warnings" in data

    # 2. Test PATCH /api/transactions/1 to set Is_Exceptional = True
    patch_res = client.patch(
        "/api/transactions/1?scope=Personal",
        json={"Is_Exceptional": True},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["row"]["Is_Exceptional"] is True

    # 3. Test POST /api/intelligence/action mark_one_off
    action_res = client.post(
        "/api/intelligence/action?scope=Personal",
        json={"action": "mark_one_off", "row_id": 2},
    )
    assert action_res.status_code == 200
    assert "intelligence" in action_res.json()

    # Verify row 2 is now Is_Exceptional
    tx_res = client.get("/api/transactions?scope=Personal")
    assert tx_res.status_code == 200
    rows = tx_res.json()["rows"]
    row_map = {r["row_id"]: r for r in rows}
    assert row_map[1]["Is_Exceptional"] is True
    assert row_map[2]["Is_Exceptional"] is True

    # 4. Test POST /api/intelligence/action dismiss_one_off
    sig = "2026-01-18|Council Tax|150.00"
    dismiss_res = client.post(
        "/api/intelligence/action?scope=Personal",
        json={"action": "dismiss_one_off", "signature": sig},
    )
    assert dismiss_res.status_code == 200
    st_res = client.get("/api/bootstrap?scope=Personal")
    assert st_res.status_code == 200
    assert sig in st_res.json()["settings"].get("ignore_exceptional_candidates", [])


def test_intelligence_frontend_action_names_and_merchant_scoped_standardisation(api_env):
    """Verify Intelligence buttons' canonical and alias actions plus merchant-scoped standardisation."""
    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # Add a second non-Monzo merchant sharing the same non-Monzo category ("Grocerys")
    r_add = client.post(
        "/api/transactions?scope=Personal",
        json={
            "Date": "2026-02-23",
            "Name": "Corner Shop",
            "Amount": 5.50,
            "Transaction_Type": "Expense",
            "Bank": "HSBC",
            "Category": "Grocerys",
            "Notes": "",
            "Is_Subscription": False,
        },
    )
    assert r_add.status_code == 200

    # Seed ignored recurring merchants to test both restore action names
    current_settings = load_settings("Personal")
    current_settings["ignore_recurring"] = ["Council Tax", "Spotify"]
    save_settings("Personal", current_settings)

    # 1. Restore ignored recurring merchant (both frontend alias and canonical name)
    r_restore_alias = client.post(
        "/api/intelligence/action?scope=Personal",
        json={"action": "restore_ignored_recurring", "merchant": "Council Tax"},
    )
    assert r_restore_alias.status_code == 200
    assert "Council Tax" not in r_restore_alias.json()["intelligence"]["ignored_recurring"]
    assert "Spotify" in r_restore_alias.json()["intelligence"]["ignored_recurring"]

    r_restore_canon = client.post(
        "/api/intelligence/action?scope=Personal",
        json={"action": "restore_recurring", "merchant": "Spotify"},
    )
    assert r_restore_canon.status_code == 200
    assert "Spotify" not in r_restore_canon.json()["intelligence"]["ignored_recurring"]

    # 2. Flag all subscriptions (both frontend alias and canonical name)
    r_flag_alias = client.post(
        "/api/intelligence/action?scope=Personal",
        json={"action": "flag_subscriptions_all", "merchants": ["Netflix"]},
    )
    assert r_flag_alias.status_code == 200
    tx_rows = client.get("/api/transactions?scope=Personal&search=Netflix").json()["rows"]
    assert tx_rows[0]["Is_Subscription"] is True

    # 3. Standardisation scoped to clicked merchant leaves Corner Shop untouched
    r_std_alias = client.post(
        "/api/intelligence/action?scope=Personal",
        json={
            "action": "standardise_category",
            "merchant": "Netflix",
            "from_category": "Grocerys",
            "to_category": "Groceries",
        },
    )
    assert r_std_alias.status_code == 200
    netflix_rows = client.get("/api/transactions?scope=Personal&search=Netflix").json()["rows"]
    corner_rows = client.get("/api/transactions?scope=Personal&search=Corner%20Shop").json()["rows"]
    assert netflix_rows[0]["Category"] == "Groceries"
    assert corner_rows[0]["Category"] == "Grocerys"

    # 4. Mute suggestion hides Corner Shop from future suggestions
    r_mute = client.post(
        "/api/intelligence/action?scope=Personal",
        json={"action": "mute_suggestion", "merchant": "Corner Shop"},
    )
    assert r_mute.status_code == 200
    muted_suggestions = r_mute.json()["intelligence"]["standardisation_suggestions"]
    assert not any(s["Merchant"] == "Corner Shop" for s in muted_suggestions)


def test_self_assessment_summary_signed_export_and_subscription_filter(api_env):
    """Verify filtered totals summary, signed Net_Expense CSV, summary CSV export, and subscription filter."""
    import io

    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # Add transactions in 2025-2026:
    # - Software (subscription expense £20, partial refund £5 -> net £15)
    # - Equipment (expense £50, full refund £50 -> net £0.00)
    rows_to_add = [
        {
            "Date": "2026-01-10",
            "Name": "JetBrains",
            "Amount": 20.00,
            "Transaction_Type": "Expense",
            "Bank": "Monzo",
            "Category": "Software",
            "Notes": "IDE",
            "Is_Subscription": True,
        },
        {
            "Date": "2026-01-12",
            "Name": "JetBrains Refund",
            "Amount": 5.00,
            "Transaction_Type": "Income",
            "Bank": "Monzo",
            "Category": "Software",
            "Notes": "Partial refund",
            "Is_Subscription": False,
        },
        {
            "Date": "2026-02-01",
            "Name": "Monitor Co",
            "Amount": 50.00,
            "Transaction_Type": "Expense",
            "Bank": "Monzo",
            "Category": "Equipment",
            "Notes": "Returned",
            "Is_Subscription": False,
        },
        {
            "Date": "2026-02-03",
            "Name": "Monitor Co",
            "Amount": 50.00,
            "Transaction_Type": "Income",
            "Bank": "Monzo",
            "Category": "Equipment",
            "Notes": "Full refund",
            "Is_Subscription": False,
        },
    ]
    for item in rows_to_add:
        assert client.post("/api/transactions?scope=Personal", json=item).status_code == 200

    # 1. Filtered GET /api/transactions returns overall and per-category summary across ALL matching rows
    r_tx = client.get(
        "/api/transactions?scope=Personal&financial_year=2025-2026"
        "&categories=Software&categories=Equipment&limit=1&offset=0"
    )
    assert r_tx.status_code == 200
    tx_body = r_tx.json()
    assert tx_body["total"] == 4
    assert len(tx_body["rows"]) == 1  # paginated, yet summary covers all 4 rows
    summary = tx_body["summary"]
    assert summary["expense_total"] == 70.00
    assert summary["income_total"] == 55.00
    assert summary["net_expense"] == 15.00
    by_cat = {c["category"]: c for c in summary["by_category"]}
    assert by_cat["Software"] == {
        "category": "Software",
        "count": 2,
        "expenses": 20.00,
        "income_or_refunds": 5.00,
        "net_expense": 15.00,
        "net_income": -15.00,
    }
    assert by_cat["Equipment"] == {
        "category": "Equipment",
        "count": 2,
        "expenses": 50.00,
        "income_or_refunds": 50.00,
        "net_expense": 0.00,
        "net_income": 0.00,
    }

    # 2. Line-item export appends signed Net_Expense while preserving first 10 columns
    r_exp = client.get(
        "/api/transactions/export?scope=Personal&financial_year=2025-2026"
        "&categories=Software&categories=Equipment"
    )
    assert r_exp.status_code == 200
    exp_df = pd.read_csv(io.StringIO(r_exp.text))
    assert list(exp_df.columns)[-1] == "Net_Expense"
    assert round(float(exp_df["Net_Expense"].sum()), 2) == 15.00
    jb_refund = exp_df[exp_df["Name"] == "JetBrains Refund"].iloc[0]
    assert float(jb_refund["Net_Expense"]) == -5.00

    # 3. Category Summary CSV export includes per-category totals + final TOTAL row
    r_sum = client.get(
        "/api/transactions/export-summary?scope=Personal&financial_year=2025-2026"
        "&categories=Software&categories=Equipment"
    )
    assert r_sum.status_code == 200
    assert "self_assessment_summary.csv" in r_sum.headers.get("content-disposition", "")
    sum_df = pd.read_csv(io.StringIO(r_sum.text))
    assert list(sum_df.columns) == [
        "Category",
        "Transactions",
        "Expenses_GBP",
        "Income_Refunds_GBP",
        "Net_Expense_GBP",
        "Net_Income_GBP",
    ]
    assert list(sum_df["Category"])[-1] == "TOTAL"
    total_row = sum_df.iloc[-1]
    assert int(total_row["Transactions"]) == 4
    assert float(total_row["Expenses_GBP"]) == 70.00
    assert float(total_row["Income_Refunds_GBP"]) == 55.00
    assert float(total_row["Net_Expense_GBP"]) == 15.00

    # 4. is_subscription filtering across list, export, export-summary, and preset persistence
    r_sub_only = client.get("/api/transactions?scope=Personal&is_subscription=true")
    assert r_sub_only.status_code == 200
    assert r_sub_only.json()["total"] == 1
    assert r_sub_only.json()["rows"][0]["Name"] == "JetBrains"

    r_non_sub = client.get(
        "/api/transactions?scope=Personal&is_subscription=false&search=JetBrains"
    )
    assert r_non_sub.status_code == 200
    assert r_non_sub.json()["total"] == 1
    assert r_non_sub.json()["rows"][0]["Name"] == "JetBrains Refund"

    r_sub_exp = client.get("/api/transactions/export?scope=Personal&is_subscription=true")
    assert "JetBrains" in r_sub_exp.text
    assert "Monitor Co" not in r_sub_exp.text

    r_sub_sum = client.get("/api/transactions/export-summary?scope=Personal&is_subscription=true")
    sub_sum_df = pd.read_csv(io.StringIO(r_sub_sum.text))
    assert list(sub_sum_df["Category"]) == ["Software", "TOTAL"]
    assert float(sub_sum_df.iloc[-1]["Net_Expense_GBP"]) == 20.00

    preset_res = client.put(
        "/api/filters?scope=Personal",
        json={
            "Active Subs": {
                "type": "Expense",
                "is_subscription": True,
                "fy": "All",
                "cats": [],
            }
        },
    )
    assert preset_res.status_code == 200
    assert preset_res.json()["saved_filters"]["Active Subs"]["is_subscription"] is True


def test_self_assessment_sheet_mapping_and_export(api_env):
    """Verify configurable sheet columns, category-to-column mapping, and export-sheet CSV."""
    import io

    client = TestClient(app)
    client.post(
        "/api/auth/login",
        json={"username": "admin", "password": DUMMY_CRED, "remember_me": False},
    )

    # 1. Bootstrap includes default sa_columns and empty sa_category_map
    boot = client.get("/api/bootstrap?scope=Personal").json()
    sa_cols = boot["settings"]["sa_columns"]
    assert "Vehicle Expenses > Fuel" in sa_cols
    assert "Websites / Software" in sa_cols
    assert boot["settings"]["sa_category_map"] == {}

    # 2. Customise sa_columns and sa_category_map via PUT /api/settings
    custom_cols = ["Vehicle Expenses > Fuel", "Websites / Software", "Custom Column"]
    res_set = client.put(
        "/api/settings?scope=Personal",
        json={
            "sa_columns": custom_cols,
            "sa_category_map": {
                "Fuel": "Vehicle Expenses > Fuel",
                "Software": "Websites / Software",
            },
        },
    )
    assert res_set.status_code == 200
    assert res_set.json()["settings"]["sa_columns"] == custom_cols
    assert res_set.json()["settings"]["sa_category_map"] == {
        "Fuel": "Vehicle Expenses > Fuel",
        "Software": "Websites / Software",
    }

    # 3. Seed transactions: mapped expense, mapped refund, formula-prefixed name, and unmapped category
    rows = [
        {
            "Date": "2026-01-15",
            "Name": "Shell Garage",
            "Amount": 60.00,
            "Transaction_Type": "Expense",
            "Bank": "Monzo",
            "Category": "Fuel",
            "Notes": "Diesel",
        },
        {
            "Date": "2026-01-10",
            "Name": "JetBrains",
            "Amount": 25.00,
            "Transaction_Type": "Expense",
            "Bank": "Monzo",
            "Category": "Software",
            "Notes": "IDE",
        },
        {
            "Date": "2026-01-12",
            "Name": "=SUM(A1)",
            "Amount": 5.00,
            "Transaction_Type": "Income",
            "Bank": "Monzo",
            "Category": "Software",
            "Notes": "Refund",
        },
        {
            "Date": "2026-01-20",
            "Name": "Post Office",
            "Amount": 12.00,
            "Transaction_Type": "Expense",
            "Bank": "Monzo",
            "Category": "Misc",
            "Notes": "Unmapped cat",
        },
    ]
    for item in rows:
        assert client.post("/api/transactions?scope=Personal", json=item).status_code == 200

    # 4. Export sheet with unmapped category present -> Unmapped column included & TOTAL row
    r_sheet = client.get(
        "/api/transactions/export-sheet?scope=Personal&financial_year=2025-2026"
        "&categories=Fuel&categories=Software&categories=Misc"
    )
    assert r_sheet.status_code == 200
    assert "self_assessment_sheet.csv" in r_sheet.headers.get("content-disposition", "")
    df_sheet = pd.read_csv(io.StringIO(r_sheet.text))
    assert list(df_sheet.columns) == [
        "Date",
        "Description",
        "Total",
        "Vehicle Expenses > Fuel",
        "Websites / Software",
        "Custom Column",
        "Unmapped",
    ]
    # Ordered chronologically, then TOTAL row
    assert list(df_sheet["Description"]) == [
        "JetBrains",
        "'=SUM(A1)",
        "Shell Garage",
        "Post Office",
        "TOTAL",
    ]
    total_row = df_sheet.iloc[-1]
    assert float(total_row["Total"]) == 92.00
    assert float(total_row["Vehicle Expenses > Fuel"]) == 60.00
    assert float(total_row["Websites / Software"]) == 20.00
    assert float(total_row["Custom Column"]) == 0.00
    assert float(total_row["Unmapped"]) == 12.00

    # 5. Export sheet when all filtered categories are mapped -> no Unmapped column
    r_mapped = client.get(
        "/api/transactions/export-sheet?scope=Personal&financial_year=2025-2026"
        "&categories=Fuel&categories=Software"
    )
    assert r_mapped.status_code == 200
    df_mapped = pd.read_csv(io.StringIO(r_mapped.text))
    assert "Unmapped" not in list(df_mapped.columns)
    assert float(df_mapped.iloc[-1]["Total"]) == 80.00
