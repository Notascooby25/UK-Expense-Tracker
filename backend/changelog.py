"""Application version and chronological release changelog for UK Expense Tracker."""

from __future__ import annotations

import os
from typing import Any

APP_VERSION = "0.8.15"

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BUILD_ID_FILE = os.path.join(_REPO_ROOT, ".build_id")


def get_build_id() -> str:
    """Return a unique identifier for the running image/build.

    Uses EXPENSE_TRACKER_BUILD_ID if set, then /app/.build_id (stamped at Docker
    build time), falling back to APP_VERSION for local/test runs.
    """
    env_id = os.getenv("EXPENSE_TRACKER_BUILD_ID", "").strip()
    if env_id:
        return env_id
    try:
        with open(_BUILD_ID_FILE, encoding="utf-8") as fh:
            file_id = fh.read().strip()
            if file_id:
                return file_id
    except OSError:
        pass
    return APP_VERSION


CHANGELOG: list[dict[str, Any]] = [
    {
        "version": "0.8.15",
        "date": "2026-12-26",
        "title": "Security Hardening & Production Service Cleanup",
        "items": [
            "Removed the legacy Streamlit service from the production Docker Compose stack so only the hardened web app is exposed.",
            "Hardened session and login security: signed session cookies in app.py, optional dedicated session_secret support, and targeted login throttle eviction.",
            "Sanitised text columns in CSV exports to prevent spreadsheet formula injection.",
            "Added a 25 MB upload limit on CSV imports, bulk action validation, and Google Sheets URL validation.",
        ],
    },
    {
        "version": "0.8.14",
        "date": "2026-12-16",
        "title": "Self-Assessment Parking Column, Refund Netting & Empty-Column Pruning",
        "items": [
            "Added a separate Vehicle Expenses > Parking column so parking costs stay distinct from MOT, tax, and other vehicle expenses.",
            "Export Sheet (.xlsx) now includes only expense and income columns that have non-zero figures, keeping Sheet 1 and the Accounts tab aligned.",
            "Refunds (Income rows) in expense-mapped categories such as BE Phone/Net are now subtracted directly from that expense column instead of appearing under Other Income.",
            "Fixed template SUM formulas that skipped April (row 8) on Charity Donations and other columns, plus fixed Sheet 2 Accounts formula links.",
        ],
    },
    {
        "version": "0.8.13",
        "date": "2026-12-16",
        "title": "Monthly .xlsx Self-Assessment Export & Updated Column Mapping",
        "items": [
            "Updated Self-Assessment column mappings to the exact 17 expense columns plus Sales (BE Secondary Salary Wages) and other income.",
            "Download Self Assessment now exports a monthly .xlsx workbook matching the owner's template formatting, with dynamic tax-year dates.",
        ],
    },
    {
        "version": "0.8.12",
        "date": "15 Dec 2026",
        "title": "Self-Assessment Sheet Column Mapping & Paste-Ready Export",
        "changes": [
            "Added a Sheet Mapping panel on Transactions to map your app categories to your Self-Assessment spreadsheet columns and customise column headings.",
            "Added Export Sheet CSV on Transactions to download filtered rows laid out as Date, Description, Total, and one column per spreadsheet heading (with refunds subtracted and any unmapped categories placed in an Unmapped column with a warning).",
        ],
    },
    {
        "version": "0.8.11",
        "date": "15 Dec 2026",
        "title": "Self-Assessment Summaries, Category Trends & Intelligence Fixes",
        "changes": [
            "Added live Filtered Totals and a Self-Assessment Category Breakdown on Transactions, plus signed Net_Expense on filtered exports and a 1-click Export Summary CSV with per-category totals.",
            "Added a Subscriptions filter (All, Subscriptions Only, Non-Subscriptions) to Transactions and saved Filter Presets.",
            "Added a 12-Month Trend chart inside the Dashboard Category Inspection drill-down to spot seasonal and unusual monthly spend.",
            "Added a True Income Categories configuration grid in Settings so custom income categories classify accurately in analytics and Streamlit.",
            "Fixed all three Intelligence action buttons (Restore, Flag All Subscriptions, and merchant-scoped Apply Standardisation) and added an Ignore button for standardisation suggestions.",
        ],
    },
    {
        "version": "0.8.10",
        "date": "13 Dec 2026",
        "title": "Top Update Bar for New Deployments",
        "changes": [
            "Added an automatic update bar at the top of the app whenever a new container image is deployed—even if there is no new changelog entry—so you can click Update to refresh right away instead of staying on a stale tab.",
            "Every Docker web image now stamps a unique build ID and disables caching on index.html so clicking Update always loads the latest version.",
        ],
    },
    {
        "version": "0.8.9",
        "date": "01 Dec 2026",
        "title": "Accurate Dashboard Averages & Net Spend Charts",
        "changes": [
            "Multi-month averages, the Recent Month Insight banner, and Category Creep warnings now exclude the current unfinished month when completed months exist, so early-month partial data no longer pulls averages down.",
            "Fixed monthly average divisors when filtering Calendar Year 'All' by specific months, when using Rolling Periods on accounts with shorter history, and when clicking 'Last 3 Months' in January or February.",
            "Added a label above the Dashboard KPI cards showing exactly how many months the averages are divided by.",
            "All Dashboard charts (Monthly Cash Flow, Cumulative Wealth, Top Categories, Top Merchants, and Bank & Categories) now subtract refunds so they match the KPI cards and Cash Flow Breakdown.",
            "Net-refunded variable categories now stay visible in the Cash Flow Breakdown, removing mismatches with Avg Spend /Mo, and category drill-downs now respect 'Exclude One-Offs' unless opened from the Excluded One-Off banner.",
            "Fixed the Wage Reduction What-If Calculator so entering £0 works properly, wired up category exclusion filters, and fixed negative difference formatting (-£ instead of £-).",
        ],
    },
    {
        "version": "0.8.8",
        "date": "18 Nov 2026",
        "title": "Easier Tapping on Phones",
        "changes": [
            "Buttons, dropdowns, text boxes and tick boxes are now bigger on touch screens, so they are easier to hit with a thumb. Checkboxes can be ticked by tapping their label too. Table rows get slightly smaller targets so they don't become too tall. Nothing changes on a PC with a mouse.",
        ],
    },
    {
        "version": "0.8.7",
        "date": "18 Nov 2026",
        "title": "Dashboard Fits Phone Screens",
        "changes": [
            "The 'Excluded One-Off Spend' box on the Dashboard no longer pushes the page sideways on phones. Its Inspect buttons now wrap onto extra lines, so nothing is cut off at the edge.",
        ],
    },
    {
        "version": "0.8.6",
        "date": "31 Oct 2026",
        "title": "Closed Accounts & Safer Handling of Odd Dates",
        "changes": [
            "You can now record an asset balance of 0 on the Wealth page. Previously a 0 was silently ignored, so a closed or emptied account kept its old balance and overstated your net worth. Leaving the field blank still means 'carry the previous balance forward'.",
            "Transactions whose date is written as 2026-01-06, 06/01/26 or 6 Jan 2026 are now read correctly instead of disappearing on the next save. Normal DD/MM/YYYY dates are read exactly as before, and are re-saved in that format.",
            "Rows whose date cannot be read at all are no longer deleted on the next save. They are set aside, unchanged, in expense_database.rejected.csv next to the main file, and Settings shows a note when this has happened.",
        ],
    },
    {
        "version": "0.8.5",
        "date": "31 Oct 2026",
        "title": "Stale-Screen Protection: Edits Can No Longer Hit the Wrong Transaction",
        "changes": [
            "Transactions are identified internally by their position in the file, so deleting a row on one device shifted every row after it. A second device still showing the old list could then edit or delete the wrong transaction.",
            "Edits, bulk updates, deletes, the dashboard category picker, the sync review list and 'Mark as One-Off' now send the date, name and amount of the row you were looking at. If the row has changed, the server refuses with a clear message, changes nothing, and the page refreshes.",
            "Bulk actions are all-or-nothing: if any selected row is stale, none are changed.",
            "After updating, refresh the page once (or close and reopen the app on your phone) so it loads the new version.",
        ],
    },
    {
        "version": "0.8.4",
        "date": "31 Oct 2026",
        "title": "Import Fixes: Monzo Split Direction & Complete Review List",
        "changes": [
            "Fixed Monzo split transactions being saved as Income. A £75.50 shop split into Groceries and Household was recorded as £75.50 of refunds, lowering your spend instead of adding to it. Splits now take the direction of the original transaction.",
            "Rows that arrive with a blank type next to split rows now get their Expense/Income type from the sign of the amount instead of staying blank.",
            "The review list after an import now shows every newly added row, including when a previously unsplit transaction was replaced by its splits (it used to show only some of them).",
            "Existing transactions are not changed by this release. Any past splits already saved as Income need a separate, reviewed repair.",
        ],
    },
    {
        "version": "0.8.3",
        "date": "31 Oct 2026",
        "title": "Write Safety: No More Lost Saves, Safety Copy & Backup Readability",
        "changes": [
            "Overlapping saves (two tabs, two devices, or a sync during an edit) are now queued instead of overwriting each other. Previously 24 simultaneous adds could leave a single row on disk.",
            "Every save now keeps the version from before it as expense_database.csv.bak and logs a warning if the row count drops sharply, so a bad import or bulk delete can be undone if you catch it before the next save. The nightly backups remain the long-term safety net.",
            "Data files now keep their permissions when saved. They were being recreated as owner-only (0600) on every save, which silently stopped the nightly backup from reading them.",
            "Added scripts/check_backup_fresh.sh, which fails if the newest backup is missing, older than 26 hours, or fails its checksum.",
        ],
    },
    {
        "version": "0.8.2",
        "date": "31 Oct 2026",
        "title": "Security Hardening: Static File Access, API Docs & Login Protection",
        "changes": [
            "Fixed a flaw that let anyone who could reach the app download files outside the web folder (including settings, secrets and transaction data) without logging in.",
            "Turned off the public API documentation pages in production.",
            "Added a temporary lockout after 5 failed login attempts and made non-standard characters in credentials return a normal 'incorrect' error.",
            "Session cookies are now marked Secure automatically when the app is served over HTTPS (or when EXPENSE_TRACKER_COOKIE_SECURE is set).",
        ],
    },
    {
        "version": "0.8.1",
        "date": "24 Oct 2026",
        "title": "Fix Intelligence Page Blank Screen on Category Creep & Spike Cards",
        "changes": [
            "Fixed a blank-screen crash on the Intelligence page caused by field name mismatches between the backend Category Creep payload and the frontend table renderer.",
            "Added category median and transaction notes fields to One-Off Spike candidates and sample merchant lists to Spend Rescuer cards.",
            "Added defensive numeric fallbacks across all Intelligence tables and excluded categories already marked as Exceptional in Settings from redundant spike and creep alerts.",
        ],
    },
    {
        "version": "0.8.0",
        "date": "24 Oct 2026",
        "title": "Automated Spend Rescuer & One-Off Spike Detection",
        "changes": [
            "Introduced automated Spend Helper with multi-year lookback horizon selector (2026, 2025, 2024, Last 6 Months, All Time).",
            "Added Out-of-Character Spike Detector identifying rare or unusually large spends (e.g. broken phone replacements, DIY materials) with 1-click 'Mark as One-Off' and 'Keep Regular' actions.",
            "Added Monthly Spend Rescuer identifying discretionary lifestyle habits (cafes, takeaways, convenience snacks) with exact 25% and 50% annual savings projections.",
            "Added Category Creep warnings alerting when recent 3-month spending surges by >20% compared to 6-month historical baselines.",
            "Added transaction-level One-Off tagging and filtering in Transactions editor with single-click toggle and floating bulk actions.",
            "Linked Dashboard Excluded One-Off Spend banner directly to the Transactions editor for instant inspection.",
            "Ensured full backwards compatibility with dual-app architecture across Streamlit and FastAPI storage layers.",
        ],
    },
    {
        "version": "0.7.7",
        "date": "24 Oct 2026",
        "title": "Fix Category Filtering for Categories with Commas",
        "changes": [
            "Fixed transaction filtering and CSV exports failing to display transactions when selecting categories that contain commas (such as 'Coffee, Drink & Snacks').",
            "Switched frontend API query parameter serialization to transmit list parameters individually instead of comma-joining them.",
            "Enhanced backend query parser to intelligently recognize master categories and prevent splitting category names containing commas.",
        ],
    },
    {
        "version": "0.7.6",
        "date": "23 Oct 2026",
        "title": "Filter Presets Multi-Category Selection & Tax Return Support",
        "changes": [
            "Upgraded the Category filter on Transactions to a searchable multi-select checkbox dropdown with Select All and Clear All options.",
            "Enabled filter presets to save and restore multiple selected categories alongside financial year filters (e.g. for self-assessment tax returns).",
            "Added an active category filter chip showing currently selected categories with one-click clear.",
            "Integrated multi-category filtering directly into transaction views and CSV exports.",
        ],
    },
    {
        "version": "0.7.5",
        "date": "23 Oct 2026",
        "title": "Bulk Selection & Multi-Delete for Auto-Rules",
        "changes": [
            "Added multi-select checkboxes to the Auto-Categorisation Rules table in Settings.",
            "Added master 'Select All' checkbox in table header with indeterminate state support.",
            "Added Shift+Click range selection: select one rule, hold Shift, and click another rule to select all rules in between.",
            "Added bulk action bar with selected counter, 'Deselect All', and safety confirmation before deleting multiple rules.",
        ],
    },
    {
        "version": "0.7.4",
        "date": "22 Oct 2026",
        "title": "Restore Quiet Sync Flow & Fix Mobile Date Squashing",
        "changes": [
            "Reverted intrusive category conflict prompts during bank sync, restoring seamless and quiet imports where existing database categories are preserved as the trusted source of truth.",
            "Fixed date column squashing on mobile and narrow browser viewports so dates are never truncated to '202'.",
            "Added minimum column widths and non-wrapping table styling across all transaction tables.",
        ],
    },
    {
        "version": "0.7.3",
        "date": "21 Oct 2026",
        "title": "Fix Auto-Rule Wildcard Matching & Sync Categorisation Bug",
        "changes": [
            "Fixed critical sync issue where auto-rules without specific criteria acted as catch-all wildcards, erroneously overriding transaction categories to Concert/Theatre.",
            "Added automatic sanitization for existing settings on startup to heal corrupted or criteria-less rules in settings.json.",
            "Refined sync conflict resolution to remember specific transaction signatures without injecting broad global auto-rules.",
            "Added safety checks preventing empty merchant names from triggering retrospective split replacements.",
        ],
    },
    {
        "version": "0.7.2",
        "date": "20 Oct 2026",
        "title": "Overpayments History Editing, Savings Trajectory & Sync Memorization",
        "changes": [
            "Added full editing support for logged mortgage overpayments (date, amount, type, notes) with automatic balance recalculation.",
            "Integrated logged overpayments into the mortgage savings engine, displaying real interest saved to date and months shaved off prior to future simulations.",
            "Updated the mortgage trajectory graph to show 3 curves: Original Baseline, Current Path with logged overpayments, and Accelerated Simulation.",
            "Added conflict memorization during bank sync: saving chosen categories permanently and creating merchant rules so you aren't prompted repeatedly for the same transactions.",
            "Upgraded Monzo split category parser to safely strip currency symbols (£, $, commas) and automatically replace older unsplit parent transactions with newly split items without duplicates.",
            "Fixed GitHub Actions container build and deployment workflow syntax to ensure automated updates publish to GHCR reliably.",
        ],
    },
    {
        "version": "0.7.1",
        "date": "20 Oct 2026",
        "title": "Mortgage Decimal Precision & Automated NUC Deployment",
        "changes": [
            "Fixed input field rounding in the mortgage tracker, allowing exact figures including pence for mortgage balances, monthly payments, interest rates, and overpayments.",
            "Enhanced the remaining mortgage term selector to accept intuitive Years and Months side-by-side instead of requiring raw month counts.",
            "Enabled direct typing of custom monthly overpayment figures into the simulator in addition to using the slider.",
            "Added automated SSH deployment via GitHub Actions so pushing updates immediately rebuilds and redeploys containers on your NUC.",
        ],
    },
    {
        "version": "0.7.0",
        "date": "20 Oct 2026",
        "title": "Mortgage Tracker, Overpayment Simulator & App Rebrand",
        "changes": [
            "Rebranded the application to UK Finance Tracker to reflect a complete personal finance suite covering expenses, wealth, and mortgages.",
            "Added a dedicated Mortgage tab in top navigation with support for separate Personal and Joint mortgage profiles.",
            "Added saved mortgage profile storage recording balance, interest rate, monthly payment, remaining term, and fixed-rate deal expiry countdown.",
            "Implemented an interactive Overpayment Impact Calculator and Simulator with instant recalculation of years shaved off and interest saved.",
            "Added an interactive Payoff Trajectory comparison graph (Recharts) visualizing standard vs accelerated mortgage payoff curves.",
            "Added a standalone Overpayment History log to track extra payments without altering day-to-day split expense databases.",
            "Added UK 10% annual penalty-free overpayment allowance helper with real-time tracking of current year overpayments.",
        ],
    },
    {
        "version": "0.6.6",
        "date": "19 Oct 2026",
        "title": "Loan & Debt Tracking in Wealth & Net Worth",
        "changes": [
            "Added dedicated Loan & Liability tracking to the Wealth tab, ensuring debts (such as Monzo personal loans) accurately offset assets for a true Total Net Worth.",
            "Added a highlighted Outstanding Loan KPI summary box showing total debt, initial principal, repaid amount, and repayment percentage progress.",
            "Enhanced the Wealth Balance Logger with side-by-side Asset and Loan entry sections and quick-add support for loan/debt accounts.",
            "Updated the Edit History & Account Management modal with a dedicated 'Loans & Liabilities' tab to rename, delete, or inspect loan snapshots independently from assets.",
            "Integrated loan liabilities into the Net Worth progression chart timeline with forward-filled balances across snapshots.",
        ],
    },
    {
        "version": "0.6.5",
        "date": "18 Oct 2026",
        "title": "Exact Day-Level Wealth & Account Balance Tracking",
        "changes": [
            "Upgraded the Wealth Balance Logger from month-only entry to specific date selection (DD/MM/YYYY) with a quick 'Set Today' shortcut.",
            "Enabled recording multiple balance snapshots within the same month (e.g. 30 Oct and 04 Nov) to track precise account balance changes across short intervals.",
            "Updated Net Worth progression and asset breakdown charts to display clean, human-readable UK dates on chart axes and inspection tooltips.",
            "Enhanced the Edit History modal to manage and delete specific date snapshots while keeping full backward compatibility with older monthly records.",
        ],
    },
    {
        "version": "0.6.4",
        "date": "12 Oct 2026",
        "title": "Category Conflict Protection on Monzo Sync & Imports",
        "changes": [
            "Protected manual category changes made in the app from being overwritten during Monzo Google Sheet sync or CSV imports.",
            "Added automatic category conflict detection that highlights whenever an incoming transaction has a different category from the app.",
            "Introduced an interactive Category Differences Review section in the sync modal with per-transaction 'Keep Mine' / 'Use Monzo' actions and one-click bulk 'Keep All in App' / 'Update All to Monzo' buttons.",
            "Kept user app categories safe by default if the sync window is closed without resolving differences.",
        ],
    },
    {
        "version": "0.6.3",
        "date": "11 Oct 2026",
        "title": "Sterling Growth Logo, Favicon & PWA Install Support",
        "changes": [
            "Introduced new 'Sterling Growth' brand identity featuring rising analytics bars and a British Pound (£) badge on a vibrant red background.",
            "Integrated custom favicon across SVG, ICO, and high-DPI PNG formats.",
            "Added Progressive Web App (PWA) manifest and Apple Touch icons for installing the app to mobile and desktop home screens.",
            "Updated in-app header navigation and login screens with the new unified brand logo.",
        ],
    },
    {
        "version": "0.6.2",
        "date": "11 Oct 2026",
        "title": "Wealth History Editor & Account Management Modal",
        "changes": [
            "Added an 'Edit History' button and scrollable popup modal on the Wealth & Net Worth page to edit or delete any recorded monthly balance snapshot.",
            "Added account management tools to rename mistyped accounts or delete unwanted accounts across all recorded months.",
            "Automatically clean up empty month entries when all balances for a month are cleared.",
        ],
    },
    {
        "version": "0.6.1",
        "date": "11 Oct 2026",
        "title": "Dashboard Session Filter Memory",
        "changes": [
            "Preserved Dashboard time period, month selection, toggles, and open Category Inspector state across tab switches during the active session while still defaulting to the current month on initial app load.",
        ],
    },
    {
        "version": "0.6.0",
        "date": "11 Oct 2026",
        "title": "Version Footer, Changelog & Category Inspector Handoff",
        "changes": [
            "Added app version footer (v0.6.0 — View Changelog) and interactive Changelog modal to verify live deployments at a glance.",
            "Added inline Category dropdown editing directly inside the Dashboard's Category Inspector transactions table with automatic refresh.",
            "Updated 'Open in Transactions Editor' to carry over the active Dashboard time period (Date From / Date To, Financial Year, or selected Months) and Bank filter alongside the Category.",
            "Added Exceptional / One-Off Spend category tagging in Settings and a Dashboard callout banner to exclude large one-off costs from monthly run-rate averages.",
            "Made Savings & Investments categories clickable for Category Inspector drilldown and added Income/Expense indicator dots.",
        ],
    },
    {
        "version": "0.5.0",
        "date": "11 Oct 2026",
        "title": "Modern React + FastAPI Web Application",
        "changes": [
            "Launched the full React + TypeScript + FastAPI web application (uk-expense-tracker-web on port 8502) alongside the legacy Streamlit container.",
            "Defaulted the Dashboard time period to Current Month and added an interactive month-pill filter toolbar.",
            "Added Shift-click multi-row range selection in the Transactions Editor table.",
            "Configured native linux/amd64 Docker builds in GitHub Actions for fast deployments on the Intel NUC.",
        ],
    },
    {
        "version": "0.4.0",
        "date": "10 Oct 2026",
        "title": "Subscriptions Intelligence & Design System Overhaul",
        "changes": [
            "Replaced category-based subscription tracking with a dedicated Is_Subscription flag, smart keyword dictionary, bulk mark actions, and one-click database subscription scanning.",
            "Applied the Impeccable high-contrast slate & coral design system across the application.",
            "Added a responsive Desktop Grid vs. Mobile Tabs view toggle for the Dashboard 4-column Cash Flow breakdown.",
            "Introduced automated Ruff linting, Pytest integration testing, and pre-commit secret detection.",
        ],
    },
    {
        "version": "0.3.0",
        "date": "6–9 Oct 2026",
        "title": "Wealth Tracker, Smart Insights & Category Drilldown",
        "changes": [
            "Introduced the Wealth / Assets Tracker, What-If Calculator, Smart Insights, and 4-Column Cash Flow Breakdown (Income, Committed Bills, Variable Spend, Savings).",
            "Added Category Drilldown with merchant summaries (last transaction date, transaction count) and individual transaction notes.",
            "Added max_amount threshold support to auto-categorisation rules and a button to retrospectively apply rules to existing transactions.",
            "Added bulk row deletion and direct table editing even while filters are active.",
        ],
    },
    {
        "version": "0.2.0",
        "date": "5 Jun – 28 Sep 2026",
        "title": "Personal/Joint Account Scopes & Auto-Categorisation Engine",
        "changes": [
            "Added isolated Personal and Joint account scopes with separate transaction databases, settings, and automated daily self-checking backups.",
            "Built the Auto-Categorisation Rules Engine with priority ordering, live rule test preview, rule editing, and notes filtering.",
            "Optimised mobile layouts and added persistent multi-week login sessions.",
        ],
    },
    {
        "version": "0.1.0",
        "date": "30 Apr – 2 May 2026",
        "title": "Initial Release & Intel NUC Docker Architecture",
        "changes": [
            "Initial release of the UK Expense Tracker with UK Financial Year (YYYY/YY) calculations, multi-bank CSV/TSV import, and Google Sheets Monzo sync.",
            "Set up automated GitHub Container Registry (ghcr.io) image builds and Watchtower deployment for the Intel NUC.",
        ],
    },
]
