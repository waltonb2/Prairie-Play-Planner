"""Forecast accuracy on the held-out 2026 orders: our regression vs. the company's method.

Both forecasts are made with order data through Dec 2025 only (decision 7 holdout), then
compared with the actual 2026Q1-Q3 demand per toy line.

How it works (all in temp folders; data/raw/, work/runs/ and output/planner.db are never written):
1. Forecasts: copy data/raw/orders_2023-01 .. 2025-12 plus the non-order inputs (FRED, toy lines,
   factory, materials) into <tmp>/fc/raw, then run the current scripts/clean.py and
   scripts/forecast.py there. forecast.py writes both methods: "regression" (ours, decisions 5,
   11b) and "baseline" (the company's method: mean of the same quarter over the last 3 years x
   (1 + 12-month CPI change)).
2. Actuals: copy the same files plus data/incoming/orders_2026-01 .. 2026-10 into <tmp>/act/raw
   and run the same clean.py, so the actuals get the same cleaning rules (duplicates, spellings,
   cancellations, late orders counted in their order_date month). The Oct file is included only
   so late September orders count in Q3. Actual demand = confirmed units by demand month.
3. Re-plan test: our forecast is rebuilt again from data through Mar 2026 (the Jan-Mar files
   come from data/incoming/, same bytes as the copies in data/raw/) and compared with the
   Dec 2025 forecast on 2026Q2-Q3, for Galaxy Rangers and overall, to show whether the monthly
   re-plan reduces the error.
4. Cross-check: each recomputed forecast is compared with the stored run on the same data month
   in output/planner.db (read-only), and any difference is printed.

Metrics per toy line (over its 3 quarters) and overall (all 12 line-quarters):
  MAPE  mean |forecast - actual| / actual   (the main "average error")
  MAE   mean |forecast - actual| in units
  Bias  mean (forecast - actual) / actual   (+ = forecast too high)

Writes work/forecast_accuracy.md. This is a report, not a pass/fail check: it exits 0 whichever
method wins, and 1 only if a step fails or a protected file changed.

Usage:
  python3 checks/check_forecast_accuracy.py
"""

import hashlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from pipeline_common import TOY_LINES, month_quarter, quarter_months  # noqa: E402

RAW = REPO / "data" / "raw"
INCOMING = REPO / "data" / "incoming"
DB = REPO / "output" / "planner.db"
REPORT = REPO / "work" / "forecast_accuracy.md"
TRAIN_END = "2025-12"
TEST_QUARTERS = ["2026Q1", "2026Q2", "2026Q3"]
ACTUALS_THROUGH = "2026-10"  # one month past Q3 so late September orders are counted
REPLAN_END = "2026-03"
REPLAN_QUARTERS = ["2026Q2", "2026Q3"]
METHODS = [("regression", "Our forecast"), ("baseline", "Company method")]


def fingerprint(*folders):
    h = hashlib.sha256()
    for folder in folders:
        for p in sorted(Path(folder).rglob("*")):
            if p.is_file():
                h.update(str(p.relative_to(REPO)).encode())
                h.update(p.read_bytes())
    return h.hexdigest()


def run(script, raw_dir, out_dir, extra=()):
    r = subprocess.run([sys.executable, str(REPO / "scripts" / script), "--raw-dir", str(raw_dir),
                        "--out-dir", str(out_dir), *extra], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("ERROR: {} failed:\n{}{}".format(script, r.stdout, r.stderr))
    return r.stdout


def order_month(p):
    return p.stem.split("_")[1]


def build_raw(dest, through):
    """Inputs plus order files through `through`: up to TRAIN_END from data/raw/, later months
    from data/incoming/."""
    dest.mkdir(parents=True)
    for p in RAW.iterdir():
        if not p.name.startswith("orders_") or order_month(p) <= min(through, TRAIN_END):
            shutil.copy2(p, dest / p.name)
    for p in sorted(INCOMING.glob("orders_*.csv")):
        if TRAIN_END < order_month(p) <= through:
            shutil.copy2(p, dest / p.name)


def only_run_id(out_dir):
    conn = sqlite3.connect(out_dir / "output" / "planner.db")
    (run_id,) = conn.execute("SELECT run_id FROM runs").fetchone()
    return conn, run_id


def forecasts(tmp, through, quarters):
    raw, out = tmp / ("fc_" + through) / "raw", tmp / ("fc_" + through)
    build_raw(raw, through)
    run("clean.py", raw, out)
    conn, run_id = only_run_id(out)
    run("forecast.py", raw, out, ["--run-id", run_id])
    df = pd.read_sql("SELECT toy_line, quarter, method, expected FROM forecasts WHERE run_id = ?",
                     conn, params=(run_id,))
    conn.close()
    return df[df["quarter"].isin(quarters)]


def actuals(tmp):
    raw, out = tmp / "act" / "raw", tmp / "act"
    build_raw(raw, ACTUALS_THROUGH)
    missing = [m for q in TEST_QUARTERS for m in quarter_months(q)
               if not (raw / "orders_{}.csv".format(m)).exists()]
    if missing:
        sys.exit("ERROR: missing order files for {}".format(", ".join(missing)))
    run("clean.py", raw, out)
    conn, run_id = only_run_id(out)
    orders = pd.read_sql("SELECT toy_line, quantity, demand_month FROM clean_orders "
                         "WHERE run_id = ? AND status = 'confirmed'", conn, params=(run_id,))
    conn.close()
    orders["quarter"] = orders["demand_month"].map(month_quarter)
    return (orders[orders["quarter"].isin(TEST_QUARTERS)]
            .groupby(["toy_line", "quarter"])["quantity"].sum().rename("actual").reset_index())


def cross_check(fc, as_of, quarters):
    """Compare recomputed forecasts with the latest stored run on the same data month (read-only)."""
    conn = sqlite3.connect("file:{}?mode=ro".format(DB), uri=True)
    row = conn.execute("SELECT run_id FROM runs WHERE as_of_month = ? AND forecast_status = 'ok' "
                       "ORDER BY created_at DESC, run_id DESC LIMIT 1", (as_of,)).fetchone()
    if row is None:
        conn.close()
        return "No stored run on data through {} to compare with.".format(as_of)
    stored = pd.read_sql("SELECT toy_line, quarter, method, expected FROM forecasts WHERE run_id = ?",
                         conn, params=row)
    conn.close()
    m = fc.merge(stored[stored["quarter"].isin(quarters)], on=["toy_line", "quarter", "method"],
                 suffixes=("", "_stored"))
    if len(m) != len(fc):
        return "Stored run {} lacks some forecasts; not compared.".format(row[0])
    diff = (m["expected"] - m["expected_stored"]).abs().max()
    return ("Data through {}: recomputed forecasts match stored run {} (largest difference {:.2f} units)."
            if diff < 0.5 else
            "Data through {}: recomputed forecasts DIFFER from stored run {} (largest difference {:,.0f} "
            "units); the code changed after that run. Figures here use the current code."
            ).format(as_of, row[0], diff)


def summarize(df):
    rows = []
    for line in TOY_LINES + ["Overall"]:
        sub = df if line == "Overall" else df[df["toy_line"] == line]
        r = {"toy_line": line}
        for m, _ in METHODS:
            err = sub[m] - sub["actual"]
            r[m + "_mape"] = (err.abs() / sub["actual"]).mean()
            r[m + "_mae"] = err.abs().mean()
            r[m + "_bias"] = (err / sub["actual"]).mean()
        r["winner"] = "Our forecast" if r["regression_mape"] < r["baseline_mape"] else "Company method"
        rows.append(r)
    return pd.DataFrame(rows)


def md_table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" if i == 0 else "---:" for i in range(len(header))) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def main():
    before = fingerprint(RAW, REPO / "output")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        fc = forecasts(tmp, TRAIN_END, TEST_QUARTERS)
        fc_re = forecasts(tmp, REPLAN_END, REPLAN_QUARTERS)
        act = actuals(tmp)
    after = fingerprint(RAW, REPO / "output")
    if before != after:
        sys.exit("ERROR: data/raw/ or output/ changed during the run")

    wide = fc.pivot_table(index=["toy_line", "quarter"], columns="method", values="expected").reset_index()
    df = wide.merge(act, on=["toy_line", "quarter"], how="left")
    if df["actual"].isna().any() or len(df) != len(TOY_LINES) * len(TEST_QUARTERS):
        sys.exit("ERROR: forecasts and actuals don't line up:\n{}".format(df))
    df["toy_line"] = pd.Categorical(df["toy_line"], TOY_LINES, ordered=True)
    df = df.sort_values(["toy_line", "quarter"])
    df["toy_line"] = df["toy_line"].astype(str)
    summary = summarize(df)

    xchecks = [cross_check(fc, TRAIN_END, TEST_QUARTERS), cross_check(fc_re, REPLAN_END, REPLAN_QUARTERS)]

    # Re-plan test: our forecast from data through Dec 2025 vs. through Mar 2026, on Q2-Q3.
    re = (df[df["quarter"].isin(REPLAN_QUARTERS)][["toy_line", "quarter", "actual", "regression"]]
          .rename(columns={"regression": "dec"})
          .merge(fc_re[fc_re["method"] == "regression"][["toy_line", "quarter", "expected"]]
                 .rename(columns={"expected": "mar"}), on=["toy_line", "quarter"], how="left"))
    if re["mar"].isna().any() or len(re) != len(TOY_LINES) * len(REPLAN_QUARTERS):
        sys.exit("ERROR: re-plan forecasts and actuals don't line up:\n{}".format(re))
    re_rows = []
    for label, sub in [("Galaxy Rangers", re[re["toy_line"] == "Galaxy Rangers"]),
                       ("Other 3 lines", re[re["toy_line"] != "Galaxy Rangers"]), ("Overall", re)]:
        r = [label]
        for col in ("dec", "mar"):
            r.append((sub[col] - sub["actual"]).abs().div(sub["actual"]).mean())
        for col in ("dec", "mar"):
            r.append((sub[col] - sub["actual"]).abs().mean())
        re_rows.append(r)

    # Report.
    pct = "{:.1%}".format
    lines = ["# Forecast accuracy on held-out 2026 orders", "",
             "Both forecasts use order data through {} only. Actuals are 2026Q1–Q3 confirmed orders from "
             "`data/incoming/`, cleaned with the same `clean.py` rules (late orders through {} counted in "
             "their order month).".format(TRAIN_END, ACTUALS_THROUGH),
             "Built by `checks/check_forecast_accuracy.py` in temp folders; `data/raw/` and `output/` unchanged.", "",
             *xchecks, "",
             "## Average error per toy line (3 quarters each) and overall (12 line-quarters)", "",
             "MAPE = mean |forecast − actual| / actual. MAE in units. Bias = mean signed % error (+ = too high).", ""]
    lines += md_table(
        ["Toy line", "Ours MAPE", "Company MAPE", "Ours MAE", "Company MAE", "Ours bias", "Company bias", "Lower error"],
        [[r.toy_line if r.toy_line != "Overall" else "**Overall**", pct(r.regression_mape), pct(r.baseline_mape),
          "{:,.0f}".format(r.regression_mae), "{:,.0f}".format(r.baseline_mae),
          "{:+.1%}".format(r.regression_bias), "{:+.1%}".format(r.baseline_bias), r.winner]
         for r in summary.itertuples()])
    lines += ["", "## Detail per quarter", ""]
    lines += md_table(
        ["Toy line", "Quarter", "Actual", "Ours", "Ours error", "Company", "Company error"],
        [[r.toy_line, r.quarter, "{:,.0f}".format(r.actual),
          "{:,.0f}".format(r.regression), "{:+.1%}".format(r.regression / r.actual - 1),
          "{:,.0f}".format(r.baseline), "{:+.1%}".format(r.baseline / r.actual - 1)]
         for r in df.itertuples()])
    lines += ["", "## Does the monthly re-plan reduce the error? (2026Q2–Q3)", "",
              "Our forecast made with data through {} vs. the same model re-run with data through {} "
              "(3 more months, including the Galaxy Rangers Q1 actuals). Same 2 quarters for both; "
              "overall = 8 line-quarters.".format(TRAIN_END, REPLAN_END), ""]
    lines += md_table(
        ["", "MAPE, data to " + TRAIN_END, "MAPE, data to " + REPLAN_END,
         "MAE, data to " + TRAIN_END, "MAE, data to " + REPLAN_END],
        [["**{}**".format(r[0]) if r[0] == "Overall" else r[0], pct(r[1]), pct(r[2]),
          "{:,.0f}".format(r[3]), "{:,.0f}".format(r[4])] for r in re_rows])
    lines += [""]
    lines += md_table(
        ["Toy line", "Quarter", "Actual", "Data to " + TRAIN_END, "Error", "Data to " + REPLAN_END, "Error"],
        [[r.toy_line, r.quarter, "{:,.0f}".format(r.actual), "{:,.0f}".format(r.dec),
          "{:+.1%}".format(r.dec / r.actual - 1), "{:,.0f}".format(r.mar), "{:+.1%}".format(r.mar / r.actual - 1)]
         for r in re.itertuples()])
    text = "\n".join(lines) + "\n"
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(text)
    print(text)
    print("Wrote {}".format(REPORT.relative_to(REPO)))


if __name__ == "__main__":
    main()
