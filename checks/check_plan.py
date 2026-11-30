"""Check a pipeline run (scripts/clean.py -> forecast.py -> plan.py).

Prints PASS/FAIL for each check and exits 1 if any fail. Reads output/planner.db; the cleaner
error tests run clean.py on small temp copies, never on data/raw/. This is the only pipeline
file allowed to read the answer key work/generated_mess_log.csv.

Usage:
  python3 checks/check_plan.py [--run-id RUN_ID]
"""

import argparse
import csv
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from pipeline_common import TOY_LINES, plan_quarters, quarter_parts  # noqa: E402

TOL = 0.01  # dollars / units, for float sums
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("{}  {}{}".format("PASS" if ok else "FAIL", name, "  ({})".format(detail) if detail else ""))


def run_clean(raw_dir, out_dir):
    return subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "clean.py"), "--raw-dir", str(raw_dir),
                           "--out-dir", str(out_dir)], capture_output=True, text=True)


def cleaner_error_tests():
    src = REPO_ROOT / "data" / "raw" / "orders_2023-01.csv"
    lines = src.read_text().splitlines()
    cases = {
        "extra column": [lines[0] + ",note"] + [l + "," for l in lines[1:]],
        "missing column": [",".join(lines[0].split(",")[:-1])] + [",".join(l.split(",")[:-1]) for l in lines[1:]],
        "unknown toy name": [lines[0], lines[1].replace(lines[1].split(",")[2], "Robo Racers")] + lines[2:],
    }
    expect = {"extra column": "extra column", "missing column": "missing column",
              "unknown toy name": "unknown toy name"}
    for name, content in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            raw, out = Path(tmp) / "raw", Path(tmp) / "out"
            raw.mkdir()
            (raw / "orders_2023-01.csv").write_text("\n".join(content) + "\n")
            r = run_clean(raw, out)
            wrote = (out / "work" / "clean_orders.csv").exists() or (out / "output" / "planner.db").exists()
            ok = r.returncode != 0 and expect[name] in r.stderr and not wrote
            check("clean.py stops on {}".format(name), ok, r.stderr.strip().splitlines()[-1][:110] if r.stderr else "no error")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run-id")
    p.add_argument("--db", type=Path, default=REPO_ROOT / "output" / "planner.db")
    args = p.parse_args()
    conn = sqlite3.connect(args.db)
    run_id = args.run_id or conn.execute(
        "SELECT run_id FROM runs WHERE plan_status = 'ok' ORDER BY created_at DESC, run_id DESC LIMIT 1").fetchone()[0]
    as_of, raw_months = conn.execute("SELECT as_of_month, raw_months FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    print("Checking run {} (data through {})\n".format(run_id, as_of))
    q = lambda sql: pd.read_sql(sql, conn, params=(run_id,))  # noqa: E731
    plan = q("SELECT * FROM plan WHERE run_id = ?")
    summary = q("SELECT * FROM plan_summary WHERE run_id = ?").set_index("scenario")
    costs = q("SELECT * FROM costs WHERE run_id = ?").set_index("toy_line")
    fc = q("SELECT * FROM forecasts WHERE run_id = ?")
    cs = q("SELECT * FROM cleaning_summary WHERE run_id = ?").iloc[0]
    issues = q("SELECT * FROM cleaning_issues WHERE run_id = ?")
    n_clean = conn.execute("SELECT COUNT(*) FROM clean_orders WHERE run_id = ?", (run_id,)).fetchone()[0]
    capacity = int(pd.read_csv(REPO_ROOT / "data" / "raw" / "factory.csv")["capacity_units_per_quarter"].iloc[0])
    quarters = plan_quarters(as_of)

    # --- Capacity and negatives ---
    per_q = plan.groupby("quarter")["build"].sum()
    check("capacity never exceeded", (per_q <= capacity + TOL).all(),
          ", ".join("{} {:,.0f}".format(k, v) for k, v in per_q.items()))
    num = ["demand_low", "demand_expected", "demand_high", "target_stock", "unconstrained_build", "build",
           "built_ahead_out", "capacity_cut", "carry_in", "sold", "carry_out", "cleared", "unfilled", "revenue",
           "production_cost", "storage_cost", "clearance_revenue"]
    neg = [(c, int((plan[c] < -TOL).sum())) for c in num if (plan[c] < -TOL).any()]
    check("no negative quantities or costs in plan", not neg, str(neg) if neg else "")
    check("no negative costs or prices", (costs[["price", "discount_price", "unit_cost", "storage_cost"]] >= 0).all().all())
    check("builds are whole units", ((plan["build"] - plan["build"].round()).abs() < 1e-9).all())

    # --- Totals add up ---
    flow = plan["carry_in"] + plan["build"] - plan["sold"] - plan["carry_out"] - plan["cleared"]
    check("carry-in + build = sold + carry-out + cleared", (flow.abs() < 0.5).all(),
          "max gap {:.3f}".format(flow.abs().max()))
    p_calc = plan["revenue"] + plan["clearance_revenue"] - plan["production_cost"] - plan["storage_cost"]
    check("revenue + clearance - costs = profit (each row)", ((p_calc - plan["profit"]).abs() < 1).all())
    sim = summary.loc["simulated (expected profit)"]
    for col in ["revenue", "production_cost", "storage_cost", "clearance_revenue", "profit"]:
        check("summary {} = sum of rows".format(col), abs(plan[col].sum() - sim[col]) < 1,
              "{:,.2f} vs {:,.2f}".format(plan[col].sum(), sim[col]))
    check("summary unfilled = sum of rows", abs(plan["unfilled"].sum() - sim["unfilled_units"]) < 1)
    for line in TOY_LINES:
        rows = plan[plan["toy_line"] == line].set_index("quarter").loc[quarters]
        chain = all(abs(rows["carry_out"].iloc[i] - rows["carry_in"].iloc[i + 1]) < 0.5 for i in range(len(quarters) - 1))
        check("{}: carry-out feeds next quarter's carry-in".format(line), chain)
    check("raw rows = kept + dropped + duplicates removed",
          cs["raw_rows"] == cs["kept_rows"] + cs["dropped_rows"] + cs["duplicates_removed"] and cs["kept_rows"] == n_clean,
          "{} = {} + {} + {}".format(cs["raw_rows"], cs["kept_rows"], cs["dropped_rows"], cs["duplicates_removed"]))

    # --- Structure ---
    check("plan covers 4 consecutive unstarted quarters", sorted(plan["quarter"].unique()) == quarters
          and quarters[0] > "{}Q{}".format(as_of[:4], (int(as_of[5:]) - 1) // 3 + 1), ", ".join(quarters))
    check("one plan row per line and quarter", len(plan) == 16 and not plan.duplicated(["toy_line", "quarter"]).any())
    reg = fc[fc["method"] == "regression"]
    check("4 lines x 4 quarters of regression and baseline forecasts",
          len(reg) == 16 and len(fc[fc["method"] == "baseline"]) == 16)
    check("forecast low <= expected <= high", ((reg["low"] <= reg["expected"] + TOL) & (reg["expected"] <= reg["high"] + TOL)).all())
    q4 = plan[plan["quarter"].map(lambda x: quarter_parts(x)[1] == 4)]
    check("Q4 leftovers are cleared, none carried out", (q4["carry_out"].abs() < TOL).all())
    starts = plan[plan["quarter"] == quarters[0]]
    check("starting inventory is zero", (starts["carry_in"].abs() < TOL).all())
    check("plan states the zero-inventory assumption", "Starting inventory is zero" in sim["assumptions"])
    check("Galaxy Rangers flagged high uncertainty",
          reg[reg["toy_line"] == "Galaxy Rangers"]["high_uncertainty"].astype(bool).all())
    cr = plan.set_index(["toy_line", "quarter"])["critical_ratio"]
    gaps = []
    for l in TOY_LINES:
        c = costs.loc[l]
        cu = c["profit_per_unit"]
        for qq in quarters:
            co = c["storage_cost"] * (4 - quarter_parts(qq)[1]) + (c["unit_cost"] - c["discount_price"])
            want = min(cu / (cu + co), 0.999) if cu > 0 else 0.0
            if abs(cr[(l, qq)] - want) > 1e-9:
                gaps.append("{} {} {:.4f} vs {:.4f}".format(l, qq, cr[(l, qq)], want))
    check("critical ratios = Cu / (Cu + Co), Co per decision 12", not gaps, "; ".join(gaps[:3]))
    events = {"Galaxy Rangers": ["one-time event 2025-07 to 2025-12", "2025Q3, 2025Q4 flagged"]}
    for line, texts in events.items():
        rows = reg[reg["toy_line"] == line]
        noted = all(rows["note"].str.contains(t, regex=False).all() for t in texts)
        check("{}: one flag per event quarter, noted, line flagged high uncertainty".format(line),
              noted and rows["high_uncertainty"].astype(bool).all())

    # --- Priority ---
    rank = costs["priority_rank"].to_dict()
    bad = []
    for qq in quarters:
        rows = plan[plan["quarter"] == qq].set_index("toy_line")
        for line in TOY_LINES:
            if rows.loc[line, "capacity_cut"] > TOL:
                lower_lines = [l for l in TOY_LINES if rank[l] > rank[line]]
                bad += ["{} {} cut while {} built {:,.0f}".format(qq, line, l, rows.loc[l, "build"])
                        for l in lower_lines if rows.loc[l, "build"] > TOL]
    check("cuts follow profit priority (lower-profit lines cut to 0 first)", not bad, "; ".join(bad[:3]))
    exp = costs.sort_values("profit_per_unit", ascending=False).index.tolist()
    check("priority rank = profit per unit order", [l for l, _ in sorted(rank.items(), key=lambda kv: kv[1])] == exp,
          " > ".join(exp))

    # --- Cleaner ---
    cleaner_error_tests()
    # Match by file name: files copied from data/incoming/ are listed there in the answer key.
    key = pd.read_csv(REPO_ROOT / "work" / "generated_mess_log.csv", dtype=str)
    raw_files = set("orders_{}.csv".format(m) for m in json.loads(raw_months))
    key = key[key["file"].map(lambda f: Path(f).name).isin(raw_files)]
    found = set(zip(issues["order_id"], issues["issue"]))
    missed = [(r.order_id, r.issue) for r in key.itertuples() if (r.order_id, r.issue) not in found]
    check("every injected problem in the run's order files was caught (answer key)", not missed,
          "{} of {} caught{}".format(len(key) - len(missed), len(key), "; missed {}".format(missed[:3]) if missed else ""))
    extra = issues[~issues["issue"].isin(["misspelled_toy_line", "missing_quantity", "bad_quantity", "duplicate",
                                          "late_order", "suspicious_text"])]  # suspicious_text: decision 14
    check("no unexpected issue types", extra.empty, ", ".join(extra["issue"].unique()))

    conn.close()
    print("\n{} of {} checks passed.".format(sum(results), len(results)))
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
