"""Step 2: forecast quarterly demand per toy line (decisions 4, 5 and 9).

Demand = confirmed orders (cancelled excluded), by the quarter of the order date, using only
complete quarters (all 3 months have an order file in data/raw/).

Regression per line (OLS): units = b0 + b1*t + b2*Q2 + b3*Q3 + b4*Q4 [+ one flag per event quarter].
Each history quarter that overlaps a known one-time event in ONE_TIME_EVENTS gets its own 0/1
flag (decision 11b), so those quarters don't shape the trend or seasonal effects. The flags
are 0 in every forecast quarter.
Forecast distribution: Normal(expected, sd), sd = prediction standard error.
Low / high = 10th / 90th percentile, floored at 0.
High uncertainty: (high - low) / expected > 40%, one of the last 4 residuals > 2 s, or the line
has a flagged one-time event.

Baseline (company's current method): mean of the same quarter-of-year over the last 3 complete
years x (1 + 12-month CPI change at the latest CPI month at or before the data month).

Reads output/planner.db (clean_orders) and data/raw/fred_CPIAUCSL.csv.
Writes tables quarterly_demand and forecasts, and appends to work/runs/<run_id>.log.

Usage:
  python3 scripts/forecast.py [--run-id RUN_ID]
"""

import sys
from statistics import NormalDist

import numpy as np
import pandas as pd

from pipeline_common import (TOY_LINES, RunLog, clear_step, common_args, complete_quarters, connect,
                             get_run, latest_run_id, month_quarter, plan_quarters, quarter_index,
                             quarter_months, quarter_parts, set_status)

LOW_P, HIGH_P = 0.10, 0.90
WIDTH_FLAG = 0.40
RESID_FLAG = 2.0
MIN_QUARTERS = 8

# Known one-time events (decisions 11 and 11b): line -> [(first month, last month, label)].
ONE_TIME_EVENTS = {
    "Galaxy Rangers": [("2025-07", "2025-12", "2025 surprise hit")],
}


def event_share(q, events):
    """Share of quarter q's months that fall inside any of the events."""
    months = quarter_months(q)
    inside = sum(1 for m in months if any(a <= m <= b for a, b, _ in events))
    return inside / len(months)


def design_row(q, event_qs=(), forecast=False):
    _, n = quarter_parts(q)
    row = [1.0, float(quarter_index(q)), float(n == 2), float(n == 3), float(n == 4)]
    row += [0.0 if forecast else float(q == eq) for eq in event_qs]
    return row


def regression(history, targets, events=()):
    """history: Series quarter -> units.
    Returns (rows per target, coefficients, s, residuals, events used, flagged event quarters)."""
    qs = list(history.index)
    # One flag per history quarter that overlaps an event (decision 11b).
    events = [e for e in events if any(event_share(q, [e]) > 0 for q in qs)]
    event_qs = [q for q in qs if event_share(q, events) > 0]
    X = np.array([design_row(q, event_qs) for q in qs])
    y = history.values.astype(float)
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ b
    dof = len(y) - X.shape[1]
    s = float(np.sqrt(resid @ resid / dof))
    xtx_inv = np.linalg.inv(X.T @ X)
    recent_big = bool(np.any(np.abs(resid[-4:]) > RESID_FLAG * s))
    rows = []
    for q in targets:
        x0 = np.array(design_row(q, event_qs, forecast=True))
        mu = float(x0 @ b)
        sd = float(s * np.sqrt(1 + x0 @ xtx_inv @ x0))
        dist = NormalDist(mu, sd) if sd > 0 else None
        low = max(0.0, dist.inv_cdf(LOW_P) if dist else mu)
        high = max(0.0, dist.inv_cdf(HIGH_P) if dist else mu)
        expected = max(0.0, mu)
        width = (high - low) / expected if expected > 0 else float("inf")
        flag = width > WIDTH_FLAG or recent_big or bool(events)
        reasons = []
        if width > WIDTH_FLAG:
            reasons.append("range is {:.0%} of expected".format(width))
        if recent_big:
            reasons.append("a recent quarter missed the fit by more than {:.0f} s".format(RESID_FLAG))
        for a, z, label in events:
            reasons.append("one-time event {} to {} ({}) excluded from trend: {} flagged".format(
                a, z, label, ", ".join(event_qs)))
        rows.append({"quarter": q, "low": low, "expected": expected, "high": high, "sd": sd,
                     "high_uncertainty": int(flag), "note": "; ".join(reasons)})
    return rows, b, s, resid, events, event_qs


def load_cpi(raw_dir, as_of):
    df = pd.read_csv(raw_dir / "fred_CPIAUCSL.csv", dtype={"CPIAUCSL": float})
    df["month"] = df["observation_date"].str[:7]
    return df[df["month"] <= as_of].set_index("month")["CPIAUCSL"]


def main():
    p = common_args(__doc__.splitlines()[0])
    p.add_argument("--run-id", help="run to forecast (default: newest successful clean run)")
    args = p.parse_args()
    conn = connect(args.out_dir)
    run_id = args.run_id or latest_run_id(conn)
    as_of, raw_months = get_run(conn, run_id)
    log = RunLog(args.out_dir, run_id, "forecast")
    log("Start: run {}, data through {}".format(run_id, as_of))

    orders = pd.read_sql("SELECT toy_line, quantity, status, demand_month FROM clean_orders WHERE run_id = ?",
                         conn, params=(run_id,))
    complete = complete_quarters(raw_months)
    if len(complete) < MIN_QUARTERS:
        msg = "need at least {} complete quarters, found {}".format(MIN_QUARTERS, len(complete))
        log("ERROR: " + msg)
        log.done(False)
        sys.exit("ERROR: " + msg)
    conf = orders[orders["status"] == "confirmed"].copy()
    conf["quarter"] = conf["demand_month"].map(month_quarter)
    demand = (conf[conf["quarter"].isin(complete)]
              .pivot_table(index="quarter", columns="toy_line", values="quantity", aggfunc="sum")
              .reindex(index=complete, columns=TOY_LINES).fillna(0).astype(int))
    targets = plan_quarters(as_of)
    log("History: {} complete quarters ({} to {}); forecasting {}".format(
        len(complete), complete[0], complete[-1], ", ".join(targets)))

    cpi = load_cpi(args.raw_dir, as_of)
    cpi_month = cpi.index[-1]
    inflation = float(cpi.iloc[-1] / cpi.iloc[-13] - 1)
    log("Baseline inflation: CPI 12-month change at {} = {:.2%}".format(cpi_month, inflation))

    rows = []
    for line in TOY_LINES:
        reg, b, s, resid, events, event_qs = regression(demand[line], targets, ONE_TIME_EVENTS.get(line, ()))
        log("{}: b0={:.0f} trend={:+.1f}/qtr Q2={:+.0f} Q3={:+.0f} Q4={:+.0f}{} s={:.0f} last-4 resid={}".format(
            line, *b[:5], "".join(" event[{}]={:+.0f}".format(eq, c) for eq, c in zip(event_qs, b[5:])),
            s, [int(round(r)) for r in resid[-4:]]))
        for r in reg:
            rows.append(dict(r, toy_line=line, method="regression"))
        for q in targets:
            _, n = quarter_parts(q)
            same = [c for c in complete if quarter_parts(c)[1] == n][-3:]
            base = float(demand.loc[same, line].mean()) * (1 + inflation)
            rows.append({"toy_line": line, "quarter": q, "method": "baseline", "low": base, "expected": base,
                         "high": base, "sd": None, "high_uncertainty": None,
                         "note": "mean of {} x (1 + {:.2%} CPI)".format(", ".join(same), inflation)})

    with conn:
        clear_step(conn, "forecast", run_id)
        conn.executemany("INSERT INTO quarterly_demand VALUES (?,?,?,?)",
                         [(run_id, line, q, int(demand.loc[q, line])) for q in complete for line in TOY_LINES])
        conn.executemany("INSERT INTO forecasts VALUES (?,?,?,?,?,?,?,?,?,?)",
                         [(run_id, r["toy_line"], r["quarter"], r["method"], r["low"], r["expected"], r["high"],
                           r["sd"], r["high_uncertainty"], r["note"]) for r in rows])
        set_status(conn, run_id, "forecast", "ok")
    conn.close()

    print("Run {}: forecast {} for {} lines".format(run_id, ", ".join(targets), len(TOY_LINES)))
    print("{:<15} {:<7} {:>7} {:>9} {:>7} {:>9}  flag".format("line", "quarter", "low", "expected", "high", "baseline"))
    base = {(r["toy_line"], r["quarter"]): r["expected"] for r in rows if r["method"] == "baseline"}
    for r in rows:
        if r["method"] != "regression":
            continue
        line = "{:<15} {:<7} {:>7,.0f} {:>9,.0f} {:>7,.0f} {:>9,.0f}  {}".format(
            r["toy_line"], r["quarter"], r["low"], r["expected"], r["high"], base[(r["toy_line"], r["quarter"])],
            "HIGH UNCERTAINTY" if r["high_uncertainty"] else "")
        print(line)
        log(line)
    flagged = sorted({r["toy_line"] for r in rows if r.get("high_uncertainty")})
    log("High uncertainty: {}".format(", ".join(flagged) or "none"))
    log("Wrote tables quarterly_demand, forecasts")
    log.done(True)


if __name__ == "__main__":
    main()
