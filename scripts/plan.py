"""Step 3: rolling 4-quarter build plan (decisions 1, 2, 6, 8, 9 and 10).

Costs: latest FRED month at or before the run's data month (all 3 series present).
  unit cost    = resin_kg x base $/kg x (resin index / Jan 2023)
               + cardboard_kg x base $/kg x (cardboard index / Jan 2023)
               + other_unit_cost x (CPI / Jan 2023 CPI)
  storage cost = storage_cost_per_unit_per_quarter x (CPI / Jan 2023 CPI)
  Prices and discount prices are taken as-is from toy_lines.csv.

Targets (newsvendor, decisions 10 and 12): critical ratio = Cu / (Cu + Co), Cu = profit per unit,
Co = storage x quarters left until year-end + (unit cost - discount price), since a leftover
that never sells is stored until year-end and cleared in January (Q4: just the clearance loss).
Target stock = forecast quantile at the critical ratio; build = target - expected carry-in.

Capacity (decision 8): in a backward pass, a quarter's excess over capacity is built one
quarter earlier (never across a Q4, since leftovers are cleared in January). What can't move
earlier is cut, lowest profit per unit first.

Expected profit: Monte Carlo (seed 42, 10,000 draws), plus all-low/expected/high scenarios.
Starting inventory is zero (decision 9).

Reads output/planner.db (forecasts) and data/raw/ (toy_lines, material_prices, factory, fred_*).
Writes tables costs, plan, plan_summary; output/plan_<run_id>.md; appends to the run log.

Usage:
  python3 scripts/plan.py [--run-id RUN_ID]
"""

import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from pipeline_common import (TOY_LINES, RunLog, clear_step, common_args, connect, get_run, latest_run_id,
                             plan_quarters, quarter_parts, set_status)

SEED = 42
DRAWS = 10_000
CR_MAX = 0.999
FRED = {"resin": "WPU066", "cardboard": "PCU322211322211", "cpi": "CPIAUCSL"}
STD = NormalDist()


def is_q4(q):
    return quarter_parts(q)[1] == 4


def load_index(raw_dir, series, as_of):
    df = pd.read_csv(Path(raw_dir) / "fred_{}.csv".format(series), dtype={series: float})
    df["month"] = df["observation_date"].str[:7]
    return df[df["month"] <= as_of].set_index("month")[series]


def compute_costs(raw_dir, as_of):
    lines = pd.read_csv(Path(raw_dir) / "toy_lines.csv").set_index("toy_line").reindex(TOY_LINES)
    if lines.isna().any().any():
        raise SystemExit("ERROR: toy_lines.csv must have one complete row for each of {}".format(TOY_LINES))
    mat = pd.read_csv(Path(raw_dir) / "material_prices.csv").set_index("material")
    idx = {k: load_index(raw_dir, s, as_of) for k, s in FRED.items()}
    fred_month = min(s.index.max() for s in idx.values())
    ratio = {}
    for k, s in idx.items():
        base_month = mat.loc[k, "base_month"] if k in mat.index else mat["base_month"].iloc[0]
        ratio[k] = float(s[fred_month] / s[base_month])
    costs = pd.DataFrame(index=TOY_LINES)
    costs["price"] = lines["price"]
    costs["discount_price"] = lines["discount_price"]
    costs["unit_cost"] = (lines["resin_kg_per_unit"] * mat.loc["resin", "base_price_per_kg"] * ratio["resin"]
                          + lines["cardboard_kg_per_unit"] * mat.loc["cardboard", "base_price_per_kg"] * ratio["cardboard"]
                          + lines["other_unit_cost"] * ratio["cpi"])
    costs["storage_cost"] = lines["storage_cost_per_unit_per_quarter"] * ratio["cpi"]
    costs["profit_per_unit"] = costs["price"] - costs["unit_cost"]
    costs["priority_rank"] = costs["profit_per_unit"].rank(ascending=False, method="first").astype(int)
    return costs, fred_month, ratio


def leftover_cost(c, q):
    """Co (decision 12): storage for each quarter until year-end, then the January clearance loss."""
    quarters_left = 4 - quarter_parts(q)[1]   # Q1 -> 3, Q2 -> 2, Q3 -> 1, Q4 -> 0
    return c["storage_cost"] * quarters_left + (c["unit_cost"] - c["discount_price"])


def expected_leftover(stock, mu, sd):
    """E[(stock - D)+] for D ~ Normal(mu, sd)."""
    if sd <= 0:
        return max(stock - mu, 0.0)
    z = (stock - mu) / sd
    return (stock - mu) * STD.cdf(z) + sd * STD.pdf(z)


def newsvendor(fc, costs, quarters):
    """Unconstrained targets and builds, one line at a time through the quarters."""
    rows = {}
    for line in TOY_LINES:
        c = costs.loc[line]
        carry = 0.0
        for q in quarters:
            f = fc[(line, q)]
            cu = c["profit_per_unit"]
            co = leftover_cost(c, q)
            if cu <= 0:
                cr = 0.0
            elif co <= 0:
                cr = CR_MAX
            else:
                cr = min(cu / (cu + co), CR_MAX)
            if f["sd"] > 0 and cr > 0:
                target = max(0.0, NormalDist(f["expected"], f["sd"]).inv_cdf(cr))
            else:
                target = f["expected"] if cr > 0 else 0.0
            build = max(0.0, target - carry)
            stock = carry + build
            rows[(line, q)] = {"critical_ratio": cr, "target_stock": target, "unconstrained_build": build}
            carry = 0.0 if is_q4(q) else expected_leftover(stock, f["expected"], f["sd"])
    return rows


def apply_capacity(builds, costs, quarters, capacity, log):
    """Backward pass. builds: {(line, q): units}. Returns (builds, built_ahead_out, cut)."""
    b = {k: float(round(v)) for k, v in builds.items()}
    ahead = {k: 0.0 for k in b}   # units built in q for later quarters
    cut = {k: 0.0 for k in b}
    low_first = sorted(TOY_LINES, key=lambda l: costs.loc[l, "priority_rank"], reverse=True)
    for i in range(len(quarters) - 1, -1, -1):
        q = quarters[i]
        excess = sum(b[(l, q)] for l in TOY_LINES) - capacity
        if excess <= 0:
            continue
        prev = quarters[i - 1] if i > 0 else None
        can_move = prev is not None and not is_q4(prev)
        for line in low_first:          # move or cut the lowest-profit units first
            if excess <= 0:
                break
            n = min(b[(line, q)], excess)
            b[(line, q)] -= n
            excess -= n
            if can_move:
                b[(line, prev)] += n
                ahead[(line, prev)] += n
                log("Capacity: {} over capacity; built {:,.0f} {} ahead in {}".format(q, n, line, prev))
            else:
                cut[(line, q)] += n
                log("Capacity: {} over capacity; cut {:,.0f} {} ({})".format(
                    q, n, line, "first quarter in window" if prev is None else "cannot build ahead across Q4"))
    return b, ahead, cut


def simulate(fc, costs, quarters, builds, demand_draws):
    """Flow stock through the quarters. demand_draws: {(line, q): array}. Returns per-cell means."""
    out = {}
    for line in TOY_LINES:
        c = costs.loc[line]
        inv = 0.0
        for q in quarters:
            d = demand_draws[(line, q)]
            stock = inv + builds[(line, q)]
            sold = np.minimum(stock, d)
            left = stock - sold
            if is_q4(q):
                cleared, carry_out = left, np.zeros_like(left)
            else:
                cleared, carry_out = np.zeros_like(left), left
            revenue = sold * c["price"]
            prod = builds[(line, q)] * c["unit_cost"]
            storage = carry_out * c["storage_cost"]
            clear_rev = cleared * c["discount_price"]
            out[(line, q)] = {
                "carry_in": float(np.mean(inv)), "sold": float(np.mean(sold)),
                "carry_out": float(np.mean(carry_out)), "cleared": float(np.mean(cleared)),
                "unfilled": float(np.mean(d - sold)), "revenue": float(np.mean(revenue)),
                "production_cost": float(prod), "storage_cost": float(np.mean(storage)),
                "clearance_revenue": float(np.mean(clear_rev)),
                "profit": float(np.mean(revenue + clear_rev - storage)) - prod,
            }
            inv = carry_out
    return out


SHORTAGE_MIN = 100  # units; smaller expected shortages are normal demand noise


def shortage_rows(plan_rows):
    """Line-quarters where customers are expected to be short, or where a cut was recorded (decision 13)."""
    out = []
    for r in plan_rows:
        if r["unfilled"] >= SHORTAGE_MIN or r["capacity_cut"] > 0:
            share = r["unfilled"] / r["demand_expected"] if r["demand_expected"] > 0 else 0.0
            out.append(dict(r, share=share))
    return out


def totals(cells):
    keys = ["revenue", "production_cost", "storage_cost", "clearance_revenue", "profit", "unfilled"]
    return {k: sum(c[k] for c in cells.values()) for k in keys}


def write_markdown(path, run_id, as_of, fred_month, quarters, costs, plan_rows, summaries, assumptions, capacity):
    L = ["# Build plan", "",
         "Run `{}` · data through **{}** · FRED costs at **{}** · capacity {:,} units/quarter".format(
             run_id, as_of, fred_month, capacity), "",
         "## Assumptions", ""] + ["- " + a for a in assumptions] + [
         "", "## Costs and priority", "",
         "| Priority | Toy line | Price | Unit cost | Profit/unit | Storage/qtr | Discount |",
         "|---:|---|---:|---:|---:|---:|---:|"]
    for line in costs.sort_values("priority_rank").index:
        c = costs.loc[line]
        L.append("| {} | {} | ${:.2f} | ${:.2f} | ${:.2f} | ${:.2f} | ${:.2f} |".format(
            int(c["priority_rank"]), line, c["price"], c["unit_cost"], c["profit_per_unit"], c["storage_cost"],
            c["discount_price"]))
    L += ["", "## Build quantities", "", "| Toy line | " + " | ".join(quarters) + " |",
          "|---|" + "---:|" * len(quarters)]
    by = {(r["toy_line"], r["quarter"]): r for r in plan_rows}
    for line in TOY_LINES:
        L.append("| {} | ".format(line) + " | ".join("{:,.0f}".format(by[(line, q)]["build"]) for q in quarters) + " |")
    L.append("| **Total** | " + " | ".join("**{:,.0f}**".format(sum(by[(l, q)]["build"] for l in TOY_LINES))
                                          for q in quarters) + " |")
    L += ["", "## Expected profit", "", "| Scenario | Revenue | Clearance | Production | Storage | Profit | Unfilled units |",
          "|---|---:|---:|---:|---:|---:|---:|"]
    for s, t in summaries.items():
        L.append("| {} | ${:,.0f} | ${:,.0f} | ${:,.0f} | ${:,.0f} | **${:,.0f}** | {:,.0f} |".format(
            s, t["revenue"], t["clearance_revenue"], t["production_cost"], t["storage_cost"], t["profit"], t["unfilled"]))
    L += ["", "## Unfilled orders (expected units, simulation)", "",
          "| Toy line | " + " | ".join(quarters) + " |", "|---|" + "---:|" * len(quarters)]
    for line in TOY_LINES:
        L.append("| {} | ".format(line) + " | ".join("{:,.0f}".format(by[(line, q)]["unfilled"]) for q in quarters) + " |")
    L += ["", "## Where shortages land (decision 13)", "",
          "Capacity cuts are recorded in the quarter where the plan ran out of room (the Cut column below). "
          "Built-ahead stock isn't reserved for the quarter it was built for, so it sells to the first orders "
          "that arrive, and a cut can show up as unfilled orders in a later quarter. This table shows where "
          "customers are expected to be short (expected unfilled of at least {:,} units, or any cut), so the "
          "manager can override.".format(SHORTAGE_MIN), ""]
    rows = shortage_rows(plan_rows)
    if rows:
        L += ["| Quarter | Toy line | Expected demand | Expected unfilled | Share | Cut recorded in this quarter |",
              "|---|---|---:|---:|---:|---:|"]
        for r in rows:
            L.append("| {quarter} | {toy_line} | {demand_expected:,.0f} | **{unfilled:,.0f}** | {share:.1%} | "
                     "{capacity_cut:,.0f} |".format(**r))
    else:
        L.append("No quarter has a meaningful expected shortage.")
    L += ["", "## Detail", "",
          "| Quarter | Toy line | Demand low/exp/high | CR | Target | Pre-capacity build | Build | Built ahead | Cut | Sold | Carry out | Cleared | Profit |",
          "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in plan_rows:
        L.append("| {quarter} | {toy_line} | {demand_low:,.0f} / {demand_expected:,.0f} / {demand_high:,.0f} | "
                 "{critical_ratio:.2f} | {target_stock:,.0f} | {unconstrained_build:,.0f} | {build:,.0f} | {built_ahead_out:,.0f} | {capacity_cut:,.0f} | "
                 "{sold:,.0f} | {carry_out:,.0f} | {cleared:,.0f} | ${profit:,.0f} |".format(**r))
    path.write_text("\n".join(L) + "\n")


def main():
    p = common_args(__doc__.splitlines()[0])
    p.add_argument("--run-id", help="run to plan (default: newest successful clean run)")
    args = p.parse_args()
    conn = connect(args.out_dir)
    run_id = args.run_id or latest_run_id(conn)
    as_of, _ = get_run(conn, run_id)
    log = RunLog(args.out_dir, run_id, "plan")
    log("Start: run {}, data through {}".format(run_id, as_of))

    quarters = plan_quarters(as_of)
    fc_df = pd.read_sql("SELECT toy_line, quarter, low, expected, high, sd FROM forecasts "
                        "WHERE run_id = ? AND method = 'regression'", conn, params=(run_id,))
    fc = {(r.toy_line, r.quarter): {"low": r.low, "expected": r.expected, "high": r.high, "sd": r.sd}
          for r in fc_df.itertuples()}
    missing = [(l, q) for l in TOY_LINES for q in quarters if (l, q) not in fc]
    if missing:
        msg = "forecasts missing for {}. Run scripts/forecast.py first.".format(missing[:4])
        log("ERROR: " + msg)
        log.done(False)
        sys.exit("ERROR: " + msg)

    capacity = int(pd.read_csv(Path(args.raw_dir) / "factory.csv")["capacity_units_per_quarter"].iloc[0])
    costs, fred_month, ratio = compute_costs(args.raw_dir, as_of)
    conn.execute("UPDATE runs SET fred_month = ? WHERE run_id = ?", (fred_month, run_id))
    log("Plan quarters: {}; capacity {:,}/quarter; starting inventory 0".format(", ".join(quarters), capacity))
    log("FRED month {}: index ratios vs Jan 2023 resin {:.3f}, cardboard {:.3f}, CPI {:.3f}".format(
        fred_month, ratio["resin"], ratio["cardboard"], ratio["cpi"]))
    for line in costs.sort_values("priority_rank").index:
        c = costs.loc[line]
        log("Priority {}: {} profit/unit ${:.2f} (unit cost ${:.2f})".format(
            int(c["priority_rank"]), line, c["profit_per_unit"], c["unit_cost"]))

    nv = newsvendor(fc, costs, quarters)
    builds, ahead, cut = apply_capacity({k: v["unconstrained_build"] for k, v in nv.items()},
                                        costs, quarters, capacity, log)

    rng = np.random.default_rng(SEED)
    draws = {}
    for line in TOY_LINES:
        for q in quarters:
            f = fc[(line, q)]
            draws[(line, q)] = np.maximum(rng.normal(f["expected"], f["sd"], DRAWS), 0.0)
    sim = simulate(fc, costs, quarters, builds, draws)
    summaries = {"simulated (expected profit)": totals(sim)}
    for name in ("low", "expected", "high"):
        fixed = {k: np.array([fc[k][name]]) for k in fc if k[1] in quarters}
        summaries["all {}".format(name)] = totals(simulate(fc, costs, quarters, builds, fixed))

    assumptions = [
        "Starting inventory is zero: there are no production or inventory records (decision 9).",
        "Plans the 4 quarters that have not started as of {} (decision 9).".format(as_of),
        "Demand = confirmed orders; stores that know we are sold out may never order, so some demand "
        "never appears (decision 4).",
        "Costs use FRED indexes at {}, the latest month at or before the data month; no price "
        "forecast (decision 6).".format(fred_month),
        "Leftovers carry to the next quarter at the storage cost; Q4 leftovers are cleared at the "
        "discount price in January (decision 2). Stock left after a final non-Q4 quarter is valued at 0.",
        "Builds follow the newsvendor rule, then capacity: excess moves one quarter earlier (not "
        "across a Q4) or is cut, lowest profit per unit first (decisions 8 and 10).",
        "Pre-capacity build = target stock - expected carry-in, where expected carry-in is the expected "
        "leftover of the previous quarter's target stock, calculated from the forecast (decisions 10 and 12). "
        "Capacity then moves units: build = pre-capacity build + units built ahead for the next quarter "
        "('Built ahead') - units built a quarter earlier for this one - any cut. The simulated carry-in "
        "and carry-out include built-ahead stock, so they can be much larger than the expected carry-in.",
        "Expected profit is the mean of {:,} simulated demand draws (seed {}); quarters and lines are "
        "drawn independently.".format(DRAWS, SEED),
        "Known limitation: built-ahead stock isn't reserved for the quarter it was built for. It sells to "
        "the first orders that arrive, so a cut recorded in one quarter can show up as unfilled orders in a "
        "later quarter; see 'Where shortages land' (decision 13).",
    ]

    plan_rows = []
    for q in quarters:
        for line in TOY_LINES:
            k = (line, q)
            f = fc[k]
            plan_rows.append(dict(
                quarter=q, toy_line=line, demand_low=f["low"], demand_expected=f["expected"],
                demand_high=f["high"], demand_sd=f["sd"], critical_ratio=nv[k]["critical_ratio"],
                target_stock=nv[k]["target_stock"], unconstrained_build=nv[k]["unconstrained_build"],
                build=builds[k], built_ahead_out=ahead[k], capacity_cut=cut[k], **sim[k]))

    cols = ["quarter", "toy_line", "demand_low", "demand_expected", "demand_high", "demand_sd", "critical_ratio",
            "target_stock", "unconstrained_build", "build", "built_ahead_out", "capacity_cut", "carry_in", "sold",
            "carry_out", "cleared", "unfilled", "revenue", "production_cost", "storage_cost", "clearance_revenue",
            "profit"]
    with conn:
        clear_step(conn, "plan", run_id)
        conn.executemany("INSERT INTO costs VALUES (?,?,?,?,?,?,?,?,?)",
                         [(run_id, l, fred_month, *(float(costs.loc[l, c]) for c in
                           ["price", "discount_price", "unit_cost", "storage_cost", "profit_per_unit"]),
                           int(costs.loc[l, "priority_rank"])) for l in TOY_LINES])
        conn.executemany("INSERT INTO plan VALUES ({})".format(",".join("?" * (len(cols) + 1))),
                         [(run_id,) + tuple(r[c] for c in cols) for r in plan_rows])
        conn.executemany("INSERT INTO plan_summary VALUES (?,?,?,?,?,?,?,?,?)",
                         [(run_id, s, t["revenue"], t["production_cost"], t["storage_cost"], t["clearance_revenue"],
                           t["profit"], t["unfilled"], "\n".join(assumptions)) for s, t in summaries.items()])
        set_status(conn, run_id, "plan", "ok")
    conn.close()

    md = Path(args.out_dir) / "output" / "plan_{}.md".format(run_id)
    write_markdown(md, run_id, as_of, fred_month, quarters, costs, plan_rows, summaries, assumptions, capacity)

    for a in assumptions:
        log("Assumption: " + a)
    for q in quarters:
        log("{} build: {} (total {:,.0f})".format(q, ", ".join("{} {:,.0f}".format(l, builds[(l, q)]) for l in TOY_LINES),
                                                  sum(builds[(l, q)] for l in TOY_LINES)))
    for s, t in summaries.items():
        log("Profit {}: ${:,.0f}; unfilled {:,.0f} units".format(s, t["profit"], t["unfilled"]))
    for r in shortage_rows(plan_rows):
        log("Shortage lands: {} {} expected unfilled {:,.0f} of {:,.0f} ({:.1%}); cut recorded here {:,.0f}".format(
            r["quarter"], r["toy_line"], r["unfilled"], r["demand_expected"], r["share"], r["capacity_cut"]))
    log("Wrote tables costs, plan, plan_summary and {}".format(md.relative_to(args.out_dir)))
    log.done(True)

    print("Run {}: plan for {}".format(run_id, ", ".join(quarters)))
    print("{:<15}".format("build") + "".join("{:>9}".format(q) for q in quarters))
    for line in TOY_LINES:
        print("{:<15}".format(line) + "".join("{:>9,.0f}".format(builds[(line, q)]) for q in quarters))
    print("{:<15}".format("total") + "".join("{:>9,.0f}".format(sum(builds[(l, q)] for l in TOY_LINES)) for q in quarters))
    for s, t in summaries.items():
        print("Profit {:<28} ${:>12,.0f}   unfilled {:>8,.0f} units".format(s + ":", t["profit"], t["unfilled"]))
    print("Wrote {}".format(md.relative_to(args.out_dir)))


if __name__ == "__main__":
    main()
