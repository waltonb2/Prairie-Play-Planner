"""Shared helpers for the clean -> forecast -> plan pipeline.

Database connection and schema (output/planner.db), the per-run log in work/runs/,
toy-line constants and quarter helpers. See decisions.md (2026-11-29 and 2026-11-30).
"""

import argparse
import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

TOY_LINES = ["Turbo Trucks", "Block Builders", "Splash Squad", "Galaxy Rangers"]
ORDER_COLUMNS = ["order_id", "order_date", "toy_line", "customer", "channel", "quantity", "status"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    as_of_month TEXT NOT NULL,
    raw_months TEXT NOT NULL,          -- JSON list of YYYY-MM order months in data/raw/
    raw_files TEXT NOT NULL,           -- JSON {file: sha256}
    fred_month TEXT,
    clean_status TEXT,
    forecast_status TEXT,
    plan_status TEXT
);
CREATE TABLE IF NOT EXISTS clean_orders (
    run_id TEXT, order_id TEXT, order_date TEXT, toy_line TEXT, customer TEXT, channel TEXT,
    quantity INTEGER, status TEXT, demand_month TEXT, source_file TEXT
);
CREATE TABLE IF NOT EXISTS cleaning_issues (
    run_id TEXT, source_file TEXT, line_no INTEGER, order_id TEXT, issue TEXT, action TEXT,
    detail TEXT, needs_review INTEGER
);
CREATE TABLE IF NOT EXISTS cleaning_summary (
    run_id TEXT PRIMARY KEY, raw_rows INTEGER, kept_rows INTEGER, dropped_rows INTEGER,
    duplicates_removed INTEGER, needs_review INTEGER
);
CREATE TABLE IF NOT EXISTS quarterly_demand (
    run_id TEXT, toy_line TEXT, quarter TEXT, units INTEGER
);
CREATE TABLE IF NOT EXISTS forecasts (
    run_id TEXT, toy_line TEXT, quarter TEXT, method TEXT, low REAL, expected REAL, high REAL,
    sd REAL, high_uncertainty INTEGER, note TEXT
);
CREATE TABLE IF NOT EXISTS costs (
    run_id TEXT, toy_line TEXT, fred_month TEXT, price REAL, discount_price REAL, unit_cost REAL,
    storage_cost REAL, profit_per_unit REAL, priority_rank INTEGER
);
CREATE TABLE IF NOT EXISTS plan (
    run_id TEXT, quarter TEXT, toy_line TEXT,
    demand_low REAL, demand_expected REAL, demand_high REAL, demand_sd REAL,
    critical_ratio REAL, target_stock REAL, unconstrained_build REAL, build REAL,
    built_ahead_out REAL, capacity_cut REAL,
    carry_in REAL, sold REAL, carry_out REAL, cleared REAL, unfilled REAL,
    revenue REAL, production_cost REAL, storage_cost REAL, clearance_revenue REAL, profit REAL
);
CREATE TABLE IF NOT EXISTS plan_summary (
    run_id TEXT, scenario TEXT, revenue REAL, production_cost REAL, storage_cost REAL,
    clearance_revenue REAL, profit REAL, unfilled_units REAL, assumptions TEXT
);
"""

STEP_TABLES = {
    "clean": ["clean_orders", "cleaning_issues", "cleaning_summary"],
    "forecast": ["quarterly_demand", "forecasts"],
    "plan": ["costs", "plan", "plan_summary"],
}


def common_args(description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--raw-dir", type=Path, default=REPO_ROOT / "data" / "raw",
                   help="folder with order files and inputs (default: data/raw)")
    p.add_argument("--out-dir", type=Path, default=REPO_ROOT,
                   help="base folder for work/ and output/ (default: repo root)")
    return p


def db_path(out_dir):
    return Path(out_dir) / "output" / "planner.db"


def connect(out_dir):
    path = db_path(out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def clear_step(conn, step, run_id):
    for table in STEP_TABLES[step]:
        conn.execute("DELETE FROM {} WHERE run_id = ?".format(table), (run_id,))


def set_status(conn, run_id, step, status):
    conn.execute("UPDATE runs SET {}_status = ? WHERE run_id = ?".format(step), (status, run_id))


def latest_run_id(conn):
    row = conn.execute(
        "SELECT run_id FROM runs WHERE clean_status = 'ok' ORDER BY created_at DESC, run_id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise SystemExit("ERROR: no successful clean run in the database. Run scripts/clean.py first.")
    return row[0]


def get_run(conn, run_id):
    row = conn.execute("SELECT as_of_month, raw_months FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise SystemExit("ERROR: run {!r} not found in the database.".format(run_id))
    return row[0], json.loads(row[1])


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class RunLog:
    """Appends timestamped lines to work/runs/<run_id>.log."""

    def __init__(self, out_dir, run_id, step):
        self.path = Path(out_dir) / "work" / "runs" / "{}.log".format(run_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.step = step
        self.started = dt.datetime.now()

    def __call__(self, msg):
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(self.path, "a") as fh:
            for line in str(msg).splitlines() or [""]:
                fh.write("{} [{}] {}\n".format(stamp, self.step, line))

    def done(self, ok, msg=""):
        secs = (dt.datetime.now() - self.started).total_seconds()
        self("{} in {:.1f}s{}".format("OK" if ok else "FAILED", secs, ": " + msg if msg else ""))


# --- Quarters -----------------------------------------------------------------

def month_quarter(month):
    """'2025-11' -> '2025Q4'."""
    y, m = int(month[:4]), int(month[5:7])
    return "{}Q{}".format(y, (m - 1) // 3 + 1)


def quarter_parts(q):
    return int(q[:4]), int(q[5])


def quarter_months(q):
    y, n = quarter_parts(q)
    return ["{:04d}-{:02d}".format(y, 3 * (n - 1) + i) for i in (1, 2, 3)]


def next_quarter(q):
    y, n = quarter_parts(q)
    return "{}Q{}".format(y + 1, 1) if n == 4 else "{}Q{}".format(y, n + 1)


def quarter_index(q, origin="2023Q1"):
    y, n = quarter_parts(q)
    y0, n0 = quarter_parts(origin)
    return (y - y0) * 4 + (n - n0)


def plan_quarters(as_of_month, count=4):
    """Decision 9: the next `count` quarters that haven't started as of `as_of_month`."""
    q = next_quarter(month_quarter(as_of_month))
    out = []
    for _ in range(count):
        out.append(q)
        q = next_quarter(q)
    return out


def complete_quarters(raw_months):
    """Quarters whose 3 months all have an order file."""
    months = set(raw_months)
    qs = sorted({month_quarter(m) for m in months})
    return [q for q in qs if all(m in months for m in quarter_months(q))]
