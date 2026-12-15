"""Atomic file storage, scoped path resolution, and bank import parsers."""

from __future__ import annotations

import contextlib
import functools
import io
import json
import logging
import os
import re
import stat
import threading
from collections.abc import Callable, Iterator
from typing import Any, TypeVar
import uuid

import pandas as pd

logger = logging.getLogger("expense_tracker.storage")

# File-level lock: held only while a single file is read or written.
_STORAGE_LOCK = threading.RLock()

# Request-level lock: held across a whole load -> modify -> save sequence so two
# overlapping requests cannot both start from the same snapshot and overwrite each
# other. Reads never take it. The app must run a single worker process for this to hold.
_WRITE_LOCK = threading.RLock()

_F = TypeVar("_F", bound=Callable[..., Any])


@contextlib.contextmanager
def storage_txn() -> Iterator[None]:
    """Serialise a read-modify-write sequence against other writers (reentrant)."""
    with _WRITE_LOCK:
        yield


def serialized(fn: _F) -> _F:
    """Decorator running a whole route handler inside storage_txn()."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with storage_txn():
            return fn(*args, **kwargs)

    return wrapper  # type: ignore[return-value]


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ACCOUNT_SCOPE_PERSONAL = "Personal"
ACCOUNT_SCOPE_JOINT = "Joint"
ACCOUNT_SCOPES = [ACCOUNT_SCOPE_PERSONAL, ACCOUNT_SCOPE_JOINT]

COLS = [
    "Date",
    "Name",
    "Amount",
    "Transaction_Type",
    "Bank",
    "Category",
    "Notes",
    "Financial_Year",
    "Is_Subscription",
    "Is_Exceptional",
]

INTERNAL_CATEGORIES = [
    "Savings",
    "Investments - ISA",
    "Investment - ISA",
    "Transfers",
    "Investment - Crypto",
]

TRUE_INCOME_CATEGORIES = [
    "Income",
    "Salary",
    "Wages",
    "Interest",
    "Bonus",
    "BE Secondary Salary Wages",
]

# Column headings of the owner's Self-Assessment workbook (labels only, no figures).
# "Group > Name" mirrors a two-row heading such as Vehicle Expenses over Fuel.
DEFAULT_SA_COLUMNS = [
    "Stock",
    "Vehicle Expenses > Fuel",
    "Vehicle Expenses > Repairs",
    "Vehicle Expenses > Licence",
    "Vehicle Expenses > Others",
    "Subscriptions",
    "Meter Rental",
    "Tools / P-Clothing",
    "Accountancy / VAT",
    "Office Accommodation",
    "IT, Equipment or Repairs",
    "Websites / Software",
    "Telephone / Postage",
    "Mobile Phone",
    "Travelling / Subsistence",
    "Health Insurance",
    "Clerical Assistance",
    "Printing / Stationery",
    "Advert & Promotions",
    "Education",
    "Bank Charges",
    "Charity Donations",
    "HP Interest",
    "HP Payment",
]

SMART_SUBSCRIPTION_KEYWORDS = [
    "netflix",
    "spotify",
    "amazon prime",
    "amznprime",
    "amzn prm",
    "nordvpn",
    "expressvpn",
    "surfshark",
    "gym",
    "puregym",
    "the gym group",
    "nuffield health",
    "david lloyd",
    "hellofresh",
    "gousto",
    "disney plus",
    "disney+",
    "apple.com/bill",
    "google play",
    "youtube premium",
    "patreon",
    "adobe",
    "microsoft 365",
    "dropbox",
    "icloud",
    "squarespace",
    "wix",
    "aws",
    "digitalocean",
    "strava",
    "zwift",
    "peloton",
    "playstation",
    "xbox live",
    "nintendo",
    "crunchyroll",
    "audible",
    "deliveroo plus",
    "uber one",
]

DEFAULT_DISCRETIONARY_TAXONOMIES: dict[str, list[str]] = {
    "Coffee & Cafes": [
        "coffee",
        "cafe",
        "costa",
        "starbucks",
        "pret",
        "caffe",
        "nero",
        "gail",
        "black sheep",
    ],
    "Takeaways & Fast Food": [
        "deliveroo",
        "just eat",
        "ubereats",
        "uber eats",
        "mcdonald",
        "kfc",
        "greggs",
        "domino",
        "pizza",
        "subway",
        "burger king",
        "nando",
    ],
    "Convenience & Snacks": [
        "co-op",
        "tesco express",
        "sainsbury's local",
        "sainsburys local",
        "spar",
        "whsmith",
        "wh smith",
        "boots",
    ],
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "ignore_suggestions": [],
    "ignore_recurring": [],
    "ignore_exceptional_candidates": [],
    "custom_categories": [],
    "custom_banks": [],
    "committed_categories": [],
    "exceptional_categories": [],
    "true_income_categories": list(TRUE_INCOME_CATEGORIES),
    "sa_columns": list(DEFAULT_SA_COLUMNS),
    "sa_category_map": {},
    "discretionary_leak_taxonomies": DEFAULT_DISCRETIONARY_TAXONOMIES,
    "committed_presets": {},
    "auto_rules": [],
    "monzo_sheet_url": "",
    "monzo_sheet_worksheet": "",
}


def normalize_scope(scope: str | None) -> str:
    """Return validated scope ('Personal' or 'Joint')."""
    if scope == ACCOUNT_SCOPE_JOINT:
        return ACCOUNT_SCOPE_JOINT
    return ACCOUNT_SCOPE_PERSONAL


def get_scoped_filename(base_filename: str, account_scope: str) -> str:
    """Return scoped filename (Personal uses base, Joint appends _joint)."""
    scope = normalize_scope(account_scope)
    if scope == ACCOUNT_SCOPE_PERSONAL:
        return base_filename
    stem, ext = os.path.splitext(base_filename)
    return f"{stem}_joint{ext}"


def resolve_scope_paths(account_scope: str) -> dict[str, str]:
    """Return resolved runtime paths for db, settings, filters, and assets."""
    scope = normalize_scope(account_scope)
    data_dir = os.getenv("EXPENSE_TRACKER_DATA_DIR", BASE_DIR)
    base_db = os.getenv("EXPENSE_TRACKER_DB_FILE", "expense_database.csv")
    base_settings = os.getenv("EXPENSE_TRACKER_SETTINGS_FILE", "settings.json")
    base_filters = os.getenv("EXPENSE_TRACKER_FILTERS_FILE", "saved_filters.json")

    return {
        "data_dir": data_dir,
        "db": os.path.join(data_dir, get_scoped_filename(base_db, scope)),
        "settings": os.path.join(data_dir, get_scoped_filename(base_settings, scope)),
        "filters": os.path.join(data_dir, get_scoped_filename(base_filters, scope)),
        "assets": os.path.join(data_dir, get_scoped_filename("assets.json", scope)),
        "debts": os.path.join(data_dir, get_scoped_filename("debts.json", scope)),
        "mortgage": os.path.join(data_dir, get_scoped_filename("mortgage.json", scope)),
    }


def get_read_path(filepath: str) -> str:
    """Return filepath if it exists, or legacy root-directory fallback if present."""
    if os.path.exists(filepath):
        return filepath
    # Only fall back to BASE_DIR when EXPENSE_TRACKER_DATA_DIR is not explicitly overridden in tests
    env_data_dir = os.getenv("EXPENSE_TRACKER_DATA_DIR")
    if not env_data_dir or os.path.abspath(env_data_dir) == os.path.abspath(BASE_DIR):
        legacy_path = os.path.join(BASE_DIR, os.path.basename(filepath))
        if os.path.exists(legacy_path):
            return legacy_path
    return filepath


def clean_string(val: object) -> str:
    """Normalize string values, stripping whitespace and null-like string tokens."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s.lower() in {"nan", "none", "nat", "null"} else s


def parse_db_dates(values: pd.Series) -> pd.Series:
    """Parse the Date column of a transactions CSV, tolerating hand-edited formats.

    The file format is DD/MM/YYYY and is tried first, so day-first dates are never
    misread. Only values that fail it are retried as ISO (2026-01-06) and then as
    loose day-first text (6 Jan 2026, 06/01/26). Anything still unreadable is NaT.
    """
    text = values.astype(str).str.strip()
    out = pd.to_datetime(text, format="%d/%m/%Y", errors="coerce")
    missing = out.isna()
    if missing.any():
        out.loc[missing] = pd.to_datetime(text[missing], format="ISO8601", errors="coerce")
        missing = out.isna()
    if missing.any():
        out.loc[missing] = pd.to_datetime(
            text[missing], dayfirst=True, errors="coerce", format="mixed"
        )
    return out.dt.normalize()


def transaction_fingerprint(date_value: object, name: object, amount: object) -> str:
    """Return a transaction's identity as 'YYYY-MM-DD|Name|0.00'.

    Row ids are positions in the CSV, so they shift whenever a row is deleted. A client
    that sends the fingerprint it last saw lets the server refuse an edit aimed at a row
    that has since moved. Same format as the Intelligence signatures.
    """
    ts = pd.to_datetime(date_value, errors="coerce")
    date_part = ts.strftime("%Y-%m-%d") if pd.notna(ts) else ""
    try:
        amt = round(float(amount), 2)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        amt = 0.0
    return f"{date_part}|{clean_string(name)}|{amt:.2f}"


def calculate_uk_financial_year(date_obj: object) -> str:
    """Calculate UK Financial Year (6 April boundary) in 'YYYY-YYYY' format."""
    if date_obj is None or pd.isna(date_obj):
        return "Unknown"
    try:
        ts = pd.to_datetime(date_obj)
        year = int(ts.year)
        if (ts.month < 4) or (ts.month == 4 and ts.day < 6):
            return f"{year - 1}-{year}"
        return f"{year}-{year + 1}"
    except Exception:
        return "Unknown"


def atomic_write_bytes(filepath: str, payload: bytes) -> None:
    """Atomically write bytes to filepath using a temporary file and os.replace.

    An existing file keeps its permission bits (and owner where allowed), so a
    deliberate chmod survives every save. A new file gets the normal umask-based
    mode rather than the owner-only 0600 that tempfile.NamedTemporaryFile forces,
    which previously made the data files unreadable to the backup job.
    """
    with _STORAGE_LOCK:
        target_dir = os.path.dirname(os.path.abspath(filepath)) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_name = os.path.join(target_dir, f".tmp_expense_{uuid.uuid4().hex}")
        try:
            fd = os.open(tmp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            with os.fdopen(fd, "wb") as tmp_file:
                try:
                    existing = os.stat(filepath)
                except FileNotFoundError:
                    existing = None
                if existing is not None:
                    os.fchmod(tmp_file.fileno(), stat.S_IMODE(existing.st_mode))
                    try:
                        os.fchown(tmp_file.fileno(), existing.st_uid, existing.st_gid)
                    except OSError:
                        pass  # not permitted (not root): keep the current owner
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, filepath)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise


def load_json_file(filepath: str) -> dict[str, Any]:
    """Read a JSON dictionary from disk, returning empty dict on missing/invalid file."""
    with _STORAGE_LOCK:
        candidate = get_read_path(filepath)
        if os.path.exists(candidate):
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                pass
        return {}


def atomic_write_json(filepath: str, data: dict[str, Any]) -> None:
    """Atomically serialize a dictionary as UTF-8 JSON."""
    payload = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    atomic_write_bytes(filepath, payload)


def with_default_settings(settings: dict[str, Any] | None, scope: str) -> dict[str, Any]:
    """Merge loaded settings with DEFAULT_SETTINGS and scope-appropriate worksheet name."""
    norm_scope = normalize_scope(scope)
    merged: dict[str, Any] = {
        k: (list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v))
        for k, v in DEFAULT_SETTINGS.items()
    }
    default_ws = (
        "Joint Account Transactions"
        if norm_scope == ACCOUNT_SCOPE_JOINT
        else "Personal Account Transactions"
    )
    merged["monzo_sheet_worksheet"] = default_ws
    if isinstance(settings, dict):
        merged.update(settings)
    if not str(merged.get("monzo_sheet_worksheet", "")).strip():
        merged["monzo_sheet_worksheet"] = default_ws
    for list_key in (
        "auto_rules",
        "custom_categories",
        "custom_banks",
        "committed_categories",
        "exceptional_categories",
        "ignore_suggestions",
        "ignore_recurring",
    ):
        if not isinstance(merged.get(list_key), list):
            merged[list_key] = []
    if not isinstance(merged.get("committed_presets"), dict):
        merged["committed_presets"] = {}
    if not isinstance(merged.get("true_income_categories"), list):
        merged["true_income_categories"] = list(TRUE_INCOME_CATEGORIES)
    else:
        seen_inc: set[str] = set()
        cleaned_inc: list[str] = []
        for cat in merged["true_income_categories"]:
            cat_str = clean_string(cat)
            if cat_str and cat_str not in seen_inc:
                seen_inc.add(cat_str)
                cleaned_inc.append(cat_str)
        merged["true_income_categories"] = cleaned_inc

    if not isinstance(merged.get("sa_columns"), list):
        merged["sa_columns"] = list(DEFAULT_SA_COLUMNS)
    else:
        seen_cols: set[str] = set()
        cleaned_cols: list[str] = []
        for col in merged["sa_columns"]:
            col_str = clean_string(col)
            if col_str and col_str not in seen_cols:
                seen_cols.add(col_str)
                cleaned_cols.append(col_str)
        merged["sa_columns"] = cleaned_cols
    raw_map = merged.get("sa_category_map")
    cleaned_map: dict[str, str] = {}
    if isinstance(raw_map, dict):
        for cat_key, col_val in raw_map.items():
            cat_str, col_str = clean_string(cat_key), clean_string(col_val)
            if cat_str and col_str:
                cleaned_map[cat_str] = col_str
    merged["sa_category_map"] = cleaned_map

    sanitized_rules: list[dict[str, Any]] = []
    for r in merged["auto_rules"]:
        if not isinstance(r, dict):
            continue
        rule_dict = dict(r)
        if "pattern" in rule_dict and not rule_dict.get("name_contains"):
            rule_dict["name_contains"] = rule_dict.pop("pattern")
        elif "pattern" in rule_dict:
            rule_dict.pop("pattern", None)

        name_c = clean_string(rule_dict.get("name_contains", ""))
        notes_c = clean_string(rule_dict.get("notes_contains", ""))
        if not name_c and not notes_c:
            continue
        sanitized_rules.append(rule_dict)
    merged["auto_rules"] = sanitized_rules

    return merged


def get_true_income_categories(settings: dict[str, Any] | None) -> set[str]:
    """Return configured True Income categories, falling back to TRUE_INCOME_CATEGORIES."""
    if isinstance(settings, dict) and isinstance(settings.get("true_income_categories"), list):
        return {clean_string(c) for c in settings["true_income_categories"] if clean_string(c)}
    return set(TRUE_INCOME_CATEGORIES)


def load_settings(scope: str) -> dict[str, Any]:
    """Load scoped settings merged with defaults."""
    paths = resolve_scope_paths(scope)
    raw = load_json_file(paths["settings"])
    return with_default_settings(raw, scope)


def save_settings(scope: str, settings: dict[str, Any]) -> dict[str, Any]:
    """Atomically save scoped settings to disk and return normalized dict."""
    paths = resolve_scope_paths(scope)
    normalized = with_default_settings(settings, scope)
    atomic_write_json(paths["settings"], normalized)
    return normalized


def load_filters(scope: str) -> dict[str, Any]:
    """Load saved filter presets for the given scope."""
    paths = resolve_scope_paths(scope)
    return load_json_file(paths["filters"])


def save_filters(scope: str, filters: dict[str, Any]) -> None:
    """Atomically save filter presets for the given scope."""
    paths = resolve_scope_paths(scope)
    atomic_write_json(paths["filters"], filters)


def load_assets(scope: str) -> dict[str, dict[str, float]]:
    """Load monthly asset balances for the given scope."""
    paths = resolve_scope_paths(scope)
    raw = load_json_file(paths["assets"])
    cleaned: dict[str, dict[str, float]] = {}
    for month, balances in raw.items():
        if isinstance(balances, dict):
            cleaned[str(month)] = {
                str(k): round(float(v), 2)
                for k, v in balances.items()
                if v is not None and float(v) >= 0
            }
    return cleaned


def save_assets(scope: str, assets: dict[str, dict[str, float]]) -> None:
    """Atomically save monthly asset balances for the given scope."""
    paths = resolve_scope_paths(scope)
    atomic_write_json(paths["assets"], assets)


def load_debts(scope: str) -> dict[str, Any]:
    """Load loan liabilities and balances for the given scope."""
    paths = resolve_scope_paths(scope)
    raw = load_json_file(paths["debts"])
    if not isinstance(raw, dict):
        return {"loans": {}, "balances": {}}

    loans: dict[str, dict[str, float]] = {}
    if isinstance(raw.get("loans"), dict):
        for l_name, l_meta in raw["loans"].items():
            if isinstance(l_meta, dict):
                orig = l_meta.get("original_amount")
                loans[str(l_name)] = {
                    "original_amount": round(float(orig), 2) if orig is not None else 0.0
                }

    balances: dict[str, dict[str, float]] = {}
    if isinstance(raw.get("balances"), dict):
        for date_key, b_map in raw["balances"].items():
            if isinstance(b_map, dict):
                balances[str(date_key)] = {
                    str(k): round(float(v), 2)
                    for k, v in b_map.items()
                    if v is not None and float(v) >= 0
                }

    return {"loans": loans, "balances": balances}


def save_debts(scope: str, debts: dict[str, Any]) -> None:
    """Atomically save loan liabilities and balances for the given scope."""
    paths = resolve_scope_paths(scope)
    atomic_write_json(paths["debts"], debts)


def load_mortgage(scope: str) -> dict[str, Any]:
    """Load mortgage profile and overpayment records for the given scope."""
    paths = resolve_scope_paths(scope)
    raw = load_json_file(paths["mortgage"])
    if not isinstance(raw, dict):
        return {"profile": None, "overpayments": []}

    profile = raw.get("profile")
    if isinstance(profile, dict):
        cleaned_profile = {
            "original_balance": round(float(profile.get("original_balance", 0.0)), 2),
            "current_balance": round(float(profile.get("current_balance", 0.0)), 2),
            "interest_rate": round(float(profile.get("interest_rate", 0.0)), 2),
            "monthly_payment": round(float(profile.get("monthly_payment", 0.0)), 2),
            "remaining_term_months": int(profile.get("remaining_term_months", 0)),
            "deal_expiry_date": clean_string(profile.get("deal_expiry_date", "")),
            "mortgage_type": clean_string(profile.get("mortgage_type", "Fixed Rate"))
            or "Fixed Rate",
            "updated_at": clean_string(profile.get("updated_at", "")),
        }
    else:
        cleaned_profile = None

    raw_ops = raw.get("overpayments", [])
    cleaned_ops: list[dict[str, Any]] = []
    if isinstance(raw_ops, list):
        for op in raw_ops:
            if isinstance(op, dict):
                cleaned_ops.append(
                    {
                        "id": clean_string(op.get("id", "")) or f"op_{uuid.uuid4().hex[:8]}",
                        "date": clean_string(op.get("date", "")),
                        "amount": round(float(op.get("amount", 0.0)), 2),
                        "type": clean_string(op.get("type", "Monthly")) or "Monthly",
                        "notes": clean_string(op.get("notes", "")),
                    }
                )

    return {"profile": cleaned_profile, "overpayments": cleaned_ops}


def save_mortgage(scope: str, data: dict[str, Any]) -> None:
    """Atomically save mortgage profile and overpayments for the given scope."""
    paths = resolve_scope_paths(scope)
    atomic_write_json(paths["mortgage"], data)


def update_mortgage_profile(scope: str, profile_data: dict[str, Any]) -> dict[str, Any]:
    """Upsert mortgage profile for the given scope."""
    with _STORAGE_LOCK:
        mortgage = load_mortgage(scope)
        cleaned_profile = {
            "original_balance": round(float(profile_data.get("original_balance", 0.0)), 2),
            "current_balance": round(float(profile_data.get("current_balance", 0.0)), 2),
            "interest_rate": round(float(profile_data.get("interest_rate", 0.0)), 2),
            "monthly_payment": round(float(profile_data.get("monthly_payment", 0.0)), 2),
            "remaining_term_months": int(profile_data.get("remaining_term_months", 0)),
            "deal_expiry_date": clean_string(profile_data.get("deal_expiry_date", "")),
            "mortgage_type": clean_string(profile_data.get("mortgage_type", "Fixed Rate"))
            or "Fixed Rate",
            "updated_at": clean_string(profile_data.get("updated_at", "")),
        }
        mortgage["profile"] = cleaned_profile
        save_mortgage(scope, mortgage)
        return mortgage


def add_mortgage_overpayment(scope: str, overpayment: dict[str, Any]) -> dict[str, Any]:
    """Record a mortgage overpayment and decrement current mortgage balance."""
    with _STORAGE_LOCK:
        mortgage = load_mortgage(scope)
        op_amount = round(float(overpayment.get("amount", 0.0)), 2)
        op_entry = {
            "id": clean_string(overpayment.get("id", "")) or f"op_{uuid.uuid4().hex[:8]}",
            "date": clean_string(overpayment.get("date", "")),
            "amount": op_amount,
            "type": clean_string(overpayment.get("type", "Monthly")) or "Monthly",
            "notes": clean_string(overpayment.get("notes", "")),
        }

        mortgage["overpayments"].insert(0, op_entry)

        # Decrement profile balance if profile exists
        if mortgage["profile"] and op_amount > 0.0:
            current_bal = float(mortgage["profile"].get("current_balance", 0.0))
            mortgage["profile"]["current_balance"] = round(max(0.0, current_bal - op_amount), 2)

        save_mortgage(scope, mortgage)
        return mortgage


def delete_mortgage_overpayment(scope: str, overpayment_id: str) -> bool:
    """Delete a mortgage overpayment by ID and restore the decremented balance."""
    with _STORAGE_LOCK:
        mortgage = load_mortgage(scope)
        target_idx = None
        target_amount = 0.0

        for idx, op in enumerate(mortgage["overpayments"]):
            if op.get("id") == overpayment_id:
                target_idx = idx
                target_amount = float(op.get("amount", 0.0))
                break

        if target_idx is None:
            return False

        mortgage["overpayments"].pop(target_idx)

        # Restore profile balance
        if mortgage["profile"] and target_amount > 0.0:
            current_bal = float(mortgage["profile"].get("current_balance", 0.0))
            mortgage["profile"]["current_balance"] = round(current_bal + target_amount, 2)

        save_mortgage(scope, mortgage)
        return True


def update_mortgage_overpayment(
    scope: str, overpayment_id: str, updated: dict[str, Any]
) -> dict[str, Any]:
    """Update an existing overpayment and adjust mortgage current balance by the difference."""
    with _STORAGE_LOCK:
        mortgage = load_mortgage(scope)
        target = None
        for op in mortgage.get("overpayments", []):
            if op.get("id") == overpayment_id:
                target = op
                break

        if not target:
            raise ValueError(f"Overpayment {overpayment_id} not found")

        old_amount = float(target.get("amount", 0.0))
        new_amount = round(float(updated.get("amount", old_amount)), 2)
        amount_diff = new_amount - old_amount

        target["date"] = clean_string(updated.get("date", target.get("date", "")))
        target["amount"] = new_amount
        target["type"] = (
            clean_string(updated.get("type", target.get("type", "Monthly"))) or "Monthly"
        )
        target["notes"] = clean_string(updated.get("notes", target.get("notes", "")))

        # Adjust current balance by the change in overpayment amount
        if mortgage.get("profile") and amount_diff != 0.0:
            current_bal = float(mortgage["profile"].get("current_balance", 0.0))
            mortgage["profile"]["current_balance"] = round(max(0.0, current_bal - amount_diff), 2)

        save_mortgage(scope, mortgage)
        return mortgage


def load_transactions(scope: str) -> pd.DataFrame:
    """Load scoped transactions CSV into a normalized DataFrame."""
    with _STORAGE_LOCK:
        paths = resolve_scope_paths(scope)
        db_read_path = get_read_path(paths["db"])
        example_file = os.path.join(BASE_DIR, "expense_database.example.csv")

        if not os.path.exists(db_read_path):
            env_data_dir = os.getenv("EXPENSE_TRACKER_DATA_DIR")
            if (
                not env_data_dir or os.path.abspath(env_data_dir) == os.path.abspath(BASE_DIR)
            ) and os.path.exists(example_file):
                db_read_path = example_file
            else:
                return pd.DataFrame(columns=COLS)

        try:
            df = pd.read_csv(db_read_path, encoding="utf-8")
        except Exception:
            df = pd.read_csv(db_read_path, encoding="ISO-8859-1")

        if df.empty:
            return pd.DataFrame(columns=COLS)

        for col in COLS:
            if col not in df.columns:
                df[col] = False if col in {"Is_Subscription", "Is_Exceptional"} else ""

        df["Date"] = parse_db_dates(df["Date"])
        df = df.dropna(subset=["Date"]).copy()
        df["Amount"] = pd.to_numeric(df["Amount"], errors="coerce").fillna(0.0).abs().round(2)

        for col in ("Name", "Category", "Transaction_Type", "Bank", "Notes", "Financial_Year"):
            df[col] = df[col].fillna("").astype(str).apply(clean_string)

        # Ensure Financial_Year is populated
        missing_fy = df["Financial_Year"] == ""
        if missing_fy.any():
            df.loc[missing_fy, "Financial_Year"] = df.loc[missing_fy, "Date"].apply(
                calculate_uk_financial_year
            )

        for bool_col in ("Is_Subscription", "Is_Exceptional"):
            if bool_col not in df.columns:
                df[bool_col] = False
            else:
                df[bool_col] = (
                    df[bool_col]
                    .apply(
                        lambda x: (
                            str(x).strip().lower() in {"true", "1", "yes"}
                            if not isinstance(x, bool)
                            else x
                        )
                    )
                    .astype(bool)
                )

        return df[COLS].reset_index(drop=True)


def save_transactions(scope: str, df: pd.DataFrame) -> None:
    """Atomically write transactions DataFrame to disk with DD/MM/YYYY dates."""
    with _STORAGE_LOCK:
        paths = resolve_scope_paths(scope)
        if df.empty:
            export_df = pd.DataFrame(columns=COLS)
        else:
            export_df = df.copy()
            for col in COLS:
                if col not in export_df.columns:
                    export_df[col] = False if col in {"Is_Subscription", "Is_Exceptional"} else ""
            export_df["Date"] = pd.to_datetime(export_df["Date"], errors="coerce").dt.normalize()
            export_df = export_df.dropna(subset=["Date"]).copy()
            export_df["Amount"] = (
                pd.to_numeric(export_df["Amount"], errors="coerce").fillna(0.0).abs().round(2)
            )
            for col in ("Name", "Category", "Transaction_Type", "Bank", "Notes"):
                export_df[col] = export_df[col].fillna("").astype(str).apply(clean_string)
            export_df["Financial_Year"] = export_df["Date"].apply(calculate_uk_financial_year)
            export_df["Is_Subscription"] = export_df["Is_Subscription"].fillna(False).astype(bool)
            export_df["Is_Exceptional"] = export_df["Is_Exceptional"].fillna(False).astype(bool)
            export_df["Date"] = export_df["Date"].dt.strftime("%d/%m/%Y")
            export_df = export_df[COLS]

        csv_bytes = export_df.to_csv(index=False, encoding="utf-8").encode("utf-8")
        _keep_previous_version(paths["db"], new_rows=len(export_df))
        atomic_write_bytes(paths["db"], csv_bytes)


def _keep_previous_version(db_path: str, new_rows: int) -> None:
    """Copy the current database file to '<name>.bak' before it is replaced.

    Also logs a warning when the row count drops sharply, so an accidental bulk
    delete or a bad import is visible in the logs and recoverable from the .bak.
    """
    try:
        with open(db_path, "rb") as f:
            previous = f.read()
    except FileNotFoundError:
        return
    except OSError as exc:
        logger.error("Could not read %s to keep a safety copy: %s", db_path, exc)
        return

    try:
        atomic_write_bytes(db_path + ".bak", previous)
    except OSError as exc:
        logger.error("Could not write safety copy %s.bak: %s", db_path, exc)

    _set_aside_unreadable_rows(db_path, previous)

    try:
        old_rows = len(pd.read_csv(io.BytesIO(previous), encoding="utf-8"))
    except Exception:
        return
    if old_rows >= 20 and new_rows < old_rows * 0.9:
        logger.warning(
            "Transactions file shrank from %d to %d rows (%s); previous version kept at %s.bak",
            old_rows,
            new_rows,
            os.path.basename(db_path),
            db_path,
        )


def rejected_rows_path(db_path: str) -> str:
    """Path of the file that holds rows whose date could not be read."""
    return os.path.splitext(db_path)[0] + ".rejected.csv"


def _read_csv_text(raw: bytes) -> pd.DataFrame:
    """Read CSV bytes as strings without altering any value (no NA conversion)."""
    try:
        return pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8")
    except UnicodeDecodeError:
        return pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="ISO-8859-1")


def _set_aside_unreadable_rows(db_path: str, previous: bytes) -> None:
    """Append rows whose Date cannot be read to '<name>.rejected.csv', unchanged.

    load_transactions leaves such rows out, so the next save would otherwise delete
    them from the main file without trace. They are rows that already exist in the
    file being replaced, so each one is set aside exactly once.
    """
    try:
        old = _read_csv_text(previous)
        if old.empty or "Date" not in old.columns:
            return
        bad = old[parse_db_dates(old["Date"]).isna()]
        if bad.empty:
            return
        path = rejected_rows_path(db_path)
        combined = bad
        if os.path.exists(path):
            with open(path, "rb") as f:
                combined = pd.concat([_read_csv_text(f.read()), bad], ignore_index=True)
        atomic_write_bytes(path, combined.to_csv(index=False).encode("utf-8"))
        logger.warning(
            "Set aside %d row(s) with an unreadable date in %s",
            len(bad),
            os.path.basename(path),
        )
    except Exception as exc:  # never let this block the save itself
        logger.error("Could not set aside unreadable rows from %s: %s", db_path, exc)


def get_pure_monzo_categories(df: pd.DataFrame) -> set[str]:
    """Return distinct non-empty Monzo categories excluding Miscellaneous/Unknown."""
    if df.empty or "Bank" not in df.columns or "Category" not in df.columns:
        return set()
    raw = set(df[df["Bank"] == "Monzo"]["Category"].dropna().unique())
    return {clean_string(c) for c in raw if clean_string(c) not in {"Miscellaneous", "Unknown", ""}}


def get_master_categories(df: pd.DataFrame, settings: dict[str, Any]) -> list[str]:
    """Return sorted list of master categories for dropdowns."""
    pure_monzo = get_pure_monzo_categories(df)
    custom = {clean_string(c) for c in settings.get("custom_categories", []) if clean_string(c)}
    used = (
        {clean_string(c) for c in df["Category"].dropna().unique() if clean_string(c)}
        if not df.empty and "Category" in df.columns
        else set()
    )
    master = sorted(pure_monzo.union(custom).union(used).union({"Subscriptions"}))
    if not master or master == ["Subscriptions"]:
        return [
            "Groceries",
            "Miscellaneous",
            "Savings",
            "Subscriptions",
            "Travel",
            "Utilities",
        ]
    return master


def get_master_banks(df: pd.DataFrame, settings: dict[str, Any]) -> list[str]:
    """Return sorted list of master banks."""
    used = (
        {clean_string(b) for b in df["Bank"].dropna().unique() if clean_string(b)}
        if not df.empty and "Bank" in df.columns
        else set()
    )
    custom = {clean_string(b) for b in settings.get("custom_banks", []) if clean_string(b)}
    return sorted(used.union(custom))


def process_monzo_splits(df: pd.DataFrame) -> pd.DataFrame:
    """Scan for Monzo split columns, drop parent row, and append separated split rows."""
    split_col = None
    for col in ("Category split", "Categories", "metadata_categories"):
        if col in df.columns:
            split_col = col
            break
    if not split_col:
        return df

    new_rows: list[dict[str, Any]] = []
    rows_to_drop: list[Any] = []
    for index, row in df.iterrows():
        split_data = str(row[split_col])
        if split_data != "nan" and split_data.strip() != "" and ":" in split_data:
            rows_to_drop.append(index)
            try:
                splits = split_data.split(",")
                parent_date = row.get("Date", "")
                parent_name = str(row.get("Name", "")).strip()
                raw_parent_amt = str(row.get("Amount", "0.0"))
                clean_parent_amt = re.sub(r"[^\d.-]", "", raw_parent_amt)
                parent_signed = float(clean_parent_amt) if clean_parent_amt else 0.0
                parent_amt = abs(parent_signed)
                # Amounts are stored as positive numbers, so the direction must be set
                # here: once abs() is applied, the sign-based inference downstream would
                # read every split of a spend as Income.
                parent_type = clean_string(row.get("Transaction_Type", ""))

                for split in splits:
                    if ":" not in split:
                        continue
                    cat, amount = split.split(":", 1)
                    clean_amt = re.sub(r"[^\d.-]", "", amount.strip())
                    if not clean_amt:
                        continue
                    signed_split = float(clean_amt)
                    new_dict = row.to_dict()
                    new_dict["Category"] = cat.strip()
                    new_dict["Amount"] = abs(signed_split)
                    if not parent_type:
                        direction = parent_signed if parent_signed != 0 else signed_split
                        if direction != 0:
                            new_dict["Transaction_Type"] = "Income" if direction > 0 else "Expense"
                    new_dict["_parent_split_date"] = parent_date
                    new_dict["_parent_split_name"] = parent_name
                    new_dict["_parent_split_amount"] = parent_amt
                    new_rows.append(new_dict)
            except Exception:
                if index in rows_to_drop:
                    rows_to_drop.remove(index)

    out = df.copy()
    if rows_to_drop:
        out = out.drop(rows_to_drop)
    if new_rows:
        out = pd.concat([out, pd.DataFrame(new_rows)], ignore_index=True)
    return out


def apply_smart_dictionary(df: pd.DataFrame) -> pd.DataFrame:
    """Flag transactions whose Name or Notes match SMART_SUBSCRIPTION_KEYWORDS."""
    if df.empty:
        return df
    out = df.copy()
    if "Is_Subscription" not in out.columns:
        out["Is_Subscription"] = False

    for idx, row in out.iterrows():
        name = str(row.get("Name", "")).lower()
        notes = str(row.get("Notes", "")).lower()
        for keyword in SMART_SUBSCRIPTION_KEYWORDS:
            if keyword in name or keyword in notes:
                out.at[idx, "Is_Subscription"] = True
                break
    return out


def rule_contains(text: object, fragment: object) -> bool:
    """Case-insensitive substring check; empty fragment always matches."""
    frag = clean_string(fragment)
    if not frag:
        return True
    return frag.lower() in clean_string(text).lower()


def get_matching_auto_rule(
    row: dict[str, Any] | pd.Series, rules: list[dict[str, Any]]
) -> tuple[int | None, dict[str, Any] | None]:
    """Return (rule_index, rule_dict) for the first matching auto-categorisation rule."""
    if not rules:
        return None, None

    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            continue
        name_pattern = clean_string(rule.get("name_contains") or rule.get("pattern", ""))
        notes_pattern = clean_string(rule.get("notes_contains", ""))

        # An auto-rule must have at least one criteria to match against
        if not name_pattern and not notes_pattern:
            continue

        if notes_pattern and not rule_contains(row.get("Notes", ""), notes_pattern):
            continue
        if name_pattern and not rule_contains(row.get("Name", ""), name_pattern):
            continue

        max_amt = rule.get("max_amount")
        if max_amt is not None:
            try:
                max_amt_f = float(max_amt)
            except (TypeError, ValueError):
                max_amt_f = 0.0
            if max_amt_f > 0:
                row_amt = row.get("Amount")
                if row_amt is not None:
                    try:
                        if float(row_amt) >= max_amt_f:
                            continue
                    except (TypeError, ValueError):
                        pass

        return idx, rule

    return None, None


def apply_auto_rules(df: pd.DataFrame, rules: list[dict[str, Any]]) -> pd.DataFrame:
    """Apply priority auto_rules to set Category on matching rows."""
    if not rules or df.empty:
        return df
    out = df.copy()
    if "Category" not in out.columns:
        out["Category"] = ""

    for idx, row in out.iterrows():
        _, rule = get_matching_auto_rule(row, rules)
        if rule:
            category = clean_string(rule.get("category", ""))
            if category:
                out.at[idx, "Category"] = category
    return out


def parse_and_merge_import(
    existing_df: pd.DataFrame,
    raw_df: pd.DataFrame,
    rules: list[dict[str, Any]],
    source_format: str = "Auto-Detect",
    resolved_conflicts: dict[str, str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[dict[str, Any]]]:
    """
    Parse an incoming DataFrame (Monzo, HSBC, Barclaycard, or Manual/Auto-Detect)
    and merge against existing_df.
    Returns (merged_df, new_rows_df, updated_rows_df, conflicts_list).
    """
    if raw_df is None or raw_df.empty:
        empty = pd.DataFrame(columns=COLS)
        return existing_df.copy(), empty, empty, []

    new_df = raw_df.copy()
    cols_lower = [str(c).lower().strip() for c in new_df.columns]
    is_monzo = "transaction id" in cols_lower or source_format == "Monzo"
    is_hsbc = ("paid out" in cols_lower and "paid in" in cols_lower) or source_format == "HSBC"
    is_barclaycard = source_format == "Barclaycard" or (
        len(new_df.columns) == 7 and not is_hsbc and not is_monzo and "date" not in cols_lower
    )

    if is_monzo:
        new_df = new_df.rename(columns={"Notes and #tags": "Notes"})
        new_df["Bank"] = "Monzo"
        new_df = process_monzo_splits(new_df)

    elif is_hsbc:
        new_df = new_df.rename(columns={"Description": "Name"})
        paid_out = pd.to_numeric(
            new_df["Paid out"].astype(str).str.replace(r"[£,]", "", regex=True), errors="coerce"
        ).fillna(0.0)
        paid_in = pd.to_numeric(
            new_df["Paid in"].astype(str).str.replace(r"[£,]", "", regex=True), errors="coerce"
        ).fillna(0.0)
        new_df["Paid out"] = paid_out
        new_df["Paid in"] = paid_in
        new_df["Amount"] = new_df.apply(
            lambda r: r["Paid in"] if r["Paid in"] > 0 else r["Paid out"], axis=1
        )
        new_df["Transaction_Type"] = new_df.apply(
            lambda r: "Income" if r["Paid in"] > 0 else "Expense", axis=1
        )
        new_df["Bank"] = "HSBC"

    elif is_barclaycard:
        if (
            not isinstance(new_df.columns[0], (int, float))
            and str(new_df.columns[0]).lower() != "date"
        ):
            header_row = pd.DataFrame([new_df.columns.values], columns=new_df.columns)
            new_df = pd.concat([header_row, new_df], ignore_index=True)

        new_df.columns = range(len(new_df.columns))
        if len(new_df.columns) >= 7:
            new_df["Date"] = new_df.iloc[:, 0]
            new_df["Name"] = new_df.iloc[:, 1]
            new_df["Bank"] = "Barclaycard"

            raw_cat = new_df.iloc[:, 4].astype(str).str.strip()
            new_df["Category"] = raw_cat.replace(
                ["", "nan", "NaN", "None", "Unnamed: 4", "n/a"], "Transfers"
            )

            col_in = pd.to_numeric(
                new_df.iloc[:, 5].astype(str).str.replace(r"[^\d.-]", "", regex=True),
                errors="coerce",
            ).fillna(0.0)
            col_out = pd.to_numeric(
                new_df.iloc[:, 6].astype(str).str.replace(r"[^\d.-]", "", regex=True),
                errors="coerce",
            ).fillna(0.0)

            new_df["Amount"] = col_in.abs() + col_out.abs()
            new_df["Transaction_Type"] = col_in.apply(lambda x: "Income" if x != 0 else "Expense")

    if "Date" not in new_df.columns:
        empty = pd.DataFrame(columns=COLS)
        return existing_df.copy(), empty, empty, []

    if "Amount" in new_df.columns:
        raw_amt = pd.to_numeric(
            new_df["Amount"].astype(str).str.replace(r"[^\d.-]", "", regex=True),
            errors="coerce",
        ).fillna(0.0)
        inferred_type = raw_amt.apply(lambda x: "Income" if x > 0 else "Expense")
        if "Transaction_Type" not in new_df.columns:
            new_df["Transaction_Type"] = inferred_type
            new_df["Amount"] = raw_amt.abs()
        else:
            # Fill only the blanks (e.g. ordinary rows next to split rows); a type that
            # is already set is never overridden.
            blank = new_df["Transaction_Type"].apply(clean_string) == ""
            new_df.loc[blank, "Transaction_Type"] = inferred_type[blank]

    for c in COLS:
        if c not in new_df.columns:
            new_df[c] = False if c in {"Is_Subscription", "Is_Exceptional"} else ""

    new_df["Date"] = pd.to_datetime(new_df["Date"], dayfirst=True, errors="coerce").dt.normalize()
    new_df = new_df.dropna(subset=["Date"]).copy()
    new_df["Financial_Year"] = new_df["Date"].apply(calculate_uk_financial_year)
    new_df["Amount"] = pd.to_numeric(new_df["Amount"], errors="coerce").fillna(0.0).abs().round(2)
    for col in ("Name", "Category", "Transaction_Type", "Bank", "Notes"):
        new_df[col] = new_df[col].apply(clean_string)

    new_df = apply_smart_dictionary(new_df)
    new_df = apply_auto_rules(new_df, rules)

    merged_df = existing_df.copy() if not existing_df.empty else pd.DataFrame(columns=COLS)

    # Retrospective split check: if incoming rows contain splits from an unsplit parent in merged_df,
    # drop the unsplit parent transaction so the separated split rows replace it cleanly without duplicates.
    if (
        not merged_df.empty
        and "_parent_split_date" in new_df.columns
        and "_parent_split_name" in new_df.columns
        and "_parent_split_amount" in new_df.columns
    ):
        parent_candidates = (
            new_df[["_parent_split_date", "_parent_split_name", "_parent_split_amount"]]
            .dropna()
            .drop_duplicates()
        )
        parents_to_remove = []
        for _, p in parent_candidates.iterrows():
            p_date = pd.to_datetime(p["_parent_split_date"], dayfirst=True, errors="coerce")
            p_name = clean_string(p["_parent_split_name"])
            try:
                p_amt = round(float(p["_parent_split_amount"]), 2)
            except Exception:
                p_amt = 0.0

            if pd.isna(p_date) or p_amt <= 0.0 or not p_name:
                continue

            p_date_norm = p_date.normalize()
            db_names = merged_df["Name"].fillna("").astype(str).str.strip()
            p_mask = (
                (merged_df["Date"] == p_date_norm)
                & (db_names == p_name)
                & (pd.to_numeric(merged_df["Amount"]).round(2) == p_amt)
            )
            matched_parents = list(merged_df.index[p_mask])
            if matched_parents:
                parents_to_remove.extend(matched_parents)

        if parents_to_remove:
            merged_df = merged_df.drop(index=list(set(parents_to_remove))).reset_index(drop=True)

    new_list: list[pd.Series] = []
    updated_list: list[pd.Series] = []
    conflicts_list: list[dict[str, Any]] = []
    matched_indexes: set[Any] = set()

    for _, row in new_df.iterrows():
        if merged_df.empty:
            new_list.append(row[COLS])
            continue

        db_names = merged_df["Name"].fillna("").astype(str).str.strip()
        row_name = str(row["Name"]).strip() if pd.notna(row["Name"]) else ""

        mask = (
            (merged_df["Date"] == row["Date"])
            & (db_names == row_name)
            & (pd.to_numeric(merged_df["Amount"]).round(2) == round(float(row["Amount"]), 2))
        )

        matches = [i for i in merged_df.index[mask] if i not in matched_indexes]
        if matches:
            idx = matches[0]
            matched_indexes.add(idx)
            old_cat = clean_string(merged_df.loc[idx, "Category"])
            new_cat = clean_string(row["Category"])
            row_date_str = str(pd.to_datetime(merged_df.loc[idx, "Date"]).strftime("%Y-%m-%d"))
            row_amt_val = float(merged_df.loc[idx, "Amount"])
            row_sig = f"{row_date_str}|{row_name}|{round(row_amt_val, 2)}"

            if old_cat == "" and new_cat != "":
                merged_df.loc[idx, "Category"] = new_cat
                updated_list.append(row[COLS])
            # If old_cat already exists, leave it completely untouched (database is source of truth)
        else:
            new_list.append(row[COLS])

    new_rows_df = pd.DataFrame(new_list, columns=COLS) if new_list else pd.DataFrame(columns=COLS)
    updated_rows_df = (
        pd.DataFrame(updated_list, columns=COLS) if updated_list else pd.DataFrame(columns=COLS)
    )

    if not new_rows_df.empty:
        merged_df = pd.concat([merged_df, new_rows_df], ignore_index=True)

    return (
        merged_df.reset_index(drop=True),
        new_rows_df.reset_index(drop=True),
        updated_rows_df.reset_index(drop=True),
        conflicts_list,
    )


def get_startup_health(
    scope: str, has_auth_secrets: bool, require_auth_secrets: bool
) -> dict[str, Any]:
    """Return startup health check diagnostics for the active scope."""
    paths = resolve_scope_paths(scope)
    checks = [
        ("Database", paths["db"], os.path.join(BASE_DIR, "expense_database.example.csv")),
        ("Settings", paths["settings"], os.path.join(BASE_DIR, "settings.example.json")),
        ("Saved filters", paths["filters"], os.path.join(BASE_DIR, "saved_filters.example.json")),
    ]
    errors: list[str] = []
    notes: list[str] = []

    for label, runtime_file, template_file in checks:
        read_path = get_read_path(runtime_file)
        if os.path.exists(read_path):
            if read_path != runtime_file:
                notes.append(f"{label} is loading from legacy path: {read_path}")
            continue
        if os.path.exists(template_file):
            notes.append(f"{label} will initialize from template on first save: {runtime_file}")
        else:
            errors.append(f"{label} file missing: {runtime_file}")

    rejected_path = rejected_rows_path(paths["db"])
    if os.path.exists(rejected_path):
        try:
            with open(rejected_path, "rb") as f:
                count = len(_read_csv_text(f.read()))
            notes.append(
                f"{count} row(s) with an unreadable date were set aside in "
                f"{os.path.basename(rejected_path)}; they are not shown in the app."
            )
        except Exception:
            notes.append(f"Unreadable rows were set aside in {os.path.basename(rejected_path)}.")

    if not has_auth_secrets:
        if require_auth_secrets:
            errors.append(
                "Auth secrets missing. Set [auth] username/password in .streamlit/secrets.toml."
            )
        else:
            notes.append(
                "Auth secrets missing. Development fallback auth is enabled; do not use in production."
            )

    return {
        "healthy": len(errors) == 0,
        "errors": errors,
        "notes": notes,
        "data_dir": paths["data_dir"],
        "db_file": os.path.basename(paths["db"]),
        "settings_file": os.path.basename(paths["settings"]),
        "filters_file": os.path.basename(paths["filters"]),
        "assets_file": os.path.basename(paths["assets"]),
    }
