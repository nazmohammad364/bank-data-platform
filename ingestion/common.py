"""Shared helpers: settings, database connection, run log, HTTP with retries."""
import os
import time
import uuid
from datetime import date, datetime, timezone

import duckdb
import requests

# ---------- Settings: environment variables with safe defaults ----------
CFPB_URL = os.getenv(
    "CFPB_URL",
    "https://www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/")
FDIC_URL = os.getenv("FDIC_URL", "https://api.fdic.gov/banks/financials")
FRED_URL = os.getenv("FRED_URL", "https://api.stlouisfed.org/fred/series/observations")
FRED_API_KEY = os.getenv("FRED_API_KEY", "")          # a secret: never hard-code it
START_DATE = os.getenv("PIPELINE_START_DATE", "2024-01-01")
END_DATE = os.getenv("PIPELINE_END_DATE", "")         # empty = today
LANDING_DIR = os.getenv("LANDING_DIR", "data/landing")
DB_NAME = os.getenv("DB_NAME", "bank_platform")
BATCH_ID = os.getenv("BATCH_ID", uuid.uuid4().hex[:12])   # one id per pipeline run

# The banks we track. Names differ between sources: this is normal and we map them later.
BANKS = [
    {"cert": 3510, "cfpb_company": "BANK OF AMERICA, NATIONAL ASSOCIATION"},
    {"cert": 4297, "cfpb_company": "CAPITAL ONE FINANCIAL CORPORATION"},
    {"cert": 628,  "cfpb_company": "JPMORGAN CHASE & CO."},
    {"cert": 3511, "cfpb_company": "WELLS FARGO & COMPANY"},
]


def end_date():
    return END_DATE or date.today().isoformat()


def connect():
    """Production = MotherDuck (cloud). Anything else = a local DuckDB file for development."""
    if os.getenv("PIPELINE_TARGET") == "prod":
        con = duckdb.connect("md:")
        con.execute(f"CREATE DATABASE IF NOT EXISTS {DB_NAME}")
        con.execute(f"USE {DB_NAME}")
    else:
        os.makedirs("data", exist_ok=True)
        con = duckdb.connect(f"data/{DB_NAME}.duckdb")
    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    con.execute("CREATE SCHEMA IF NOT EXISTS ops")
    con.execute("""
        CREATE TABLE IF NOT EXISTS ops.ingestion_log (
            batch_id VARCHAR, source VARCHAR, item VARCHAR,
            status VARCHAR,              -- success | skipped | failed
            source_rows BIGINT, loaded_rows BIGINT,
            message VARCHAR, logged_at TIMESTAMP)""")
    return con


def log_run(con, source, item, status, source_rows=None, loaded_rows=None, message=""):
    if FRED_API_KEY:                       # never write a secret into logs or tables
        message = message.replace(FRED_API_KEY, "***")
    con.execute("INSERT INTO ops.ingestion_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [BATCH_ID, source, item, status, source_rows, loaded_rows, message[:500],
                 datetime.now(timezone.utc).replace(tzinfo=None)])
    print(f"[{status.upper():7}] {source:13} {item}  {message}")


def already_loaded(con, source, item):
    """Our watermark: has this exact item been loaded successfully before?"""
    return con.execute(
        "SELECT count(*) FROM ops.ingestion_log "
        "WHERE source = ? AND item = ? AND status = 'success'", [source, item]
    ).fetchone()[0] > 0


def http_get_json(url, params=None, headers=None, retries=3, timeout=60):
    """GET a JSON API with retries and exponential backoff (2s, 4s, ...)."""
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code == 429 or resp.status_code >= 500:   # rate limit / server error
                raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
            resp.raise_for_status()                                  # other 4xx: fail at once
            return resp.json()
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as err:
            status = getattr(getattr(err, "response", None), "status_code", None)
            retryable = status is None or status == 429 or status >= 500
            if attempt == retries or not retryable:
                raise
            wait = 2 ** attempt
            print(f"    attempt {attempt} failed ({err}); retrying in {wait}s")
            time.sleep(wait)


def month_ranges(start, end):
    """[('2024-01-01','2024-01-31'), ...] covering start..end, one tuple per month."""
    from calendar import monthrange
    y, m = int(start[:4]), int(start[5:7])
    out = []
    while f"{y:04d}-{m:02d}" <= end[:7]:
        first = f"{y:04d}-{m:02d}-01"
        last = f"{y:04d}-{m:02d}-{monthrange(y, m)[1]:02d}"
        out.append((first, min(last, end)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out