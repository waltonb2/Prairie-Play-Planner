"""Prairie Play Toys build-plan dashboard (for Dana, the operations manager).

Reads the latest run in output/planner.db (read-only) and shows the build decision in plain words.

    streamlit run app.py
"""

import datetime as dt
import sqlite3
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

DB = Path(__file__).resolve().parent / "output" / "planner.db"
TOYS = ["Block Builders", "Galaxy Rangers", "Turbo Trucks", "Splash Squad"]  # profit order, used for display
SHORTAGE_MIN = 100  # same rule as scripts/plan.py (decision 13)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Two series, validated with the dataviz palette checker (light and dark surfaces).
COLORS = {"light": ("#257de0", "#f47230"), "dark": ("#338ced", "#e76624")}

st.set_page_config(page_title="Prairie Play build plan", page_icon="🧸", layout="centered")


def quarter_label(q):
    """'2026Q2' -> 'Apr–Jun 2026'."""
    y, n = q[:4], int(q[5])
    return "{}–{} {}".format(MONTHS[3 * (n - 1)], MONTHS[3 * (n - 1) + 2], y)


def month_label(m):
    """'2026-03' -> 'March 2026'."""
    return dt.date(int(m[:4]), int(m[5:7]), 1).strftime("%B %Y")


@st.cache_data
def load(db_mtime):
    conn = sqlite3.connect("file:{}?mode=ro".format(DB), uri=True)
    run = pd.read_sql("SELECT run_id, created_at, as_of_month FROM runs WHERE plan_status = 'ok' "
                      "ORDER BY as_of_month DESC, created_at DESC LIMIT 1", conn)
    if run.empty:
        conn.close()
        return None
    rid = run["run_id"].iloc[0]
    q = lambda sql: pd.read_sql(sql, conn, params=(rid,))  # noqa: E731
    data = {
        "run": run.iloc[0].to_dict(),
        "plan": q("SELECT * FROM plan WHERE run_id = ?"),
        "summary": q("SELECT * FROM plan_summary WHERE run_id = ?").set_index("scenario"),
        "forecasts": q("SELECT * FROM forecasts WHERE run_id = ?"),
        "costs": q("SELECT * FROM costs WHERE run_id = ?"),
        "demand": q("SELECT * FROM quarterly_demand WHERE run_id = ?"),
    }
    # Forecasts that earlier runs (older data) made for this run's newest complete quarter.
    last_q = data["demand"]["quarter"].max()
    data["last_quarter"] = last_q
    data["prior"] = pd.read_sql(
        "SELECT f.toy_line, f.low, f.expected, f.high FROM forecasts f JOIN runs r USING (run_id) "
        "WHERE f.method = 'regression' AND f.quarter = ? AND r.as_of_month < ? AND r.plan_status = 'ok' "
        "AND r.run_id = (SELECT r2.run_id FROM runs r2 JOIN forecasts f2 USING (run_id) WHERE f2.quarter = ? "
        "AND r2.as_of_month < ? AND r2.plan_status = 'ok' ORDER BY r2.as_of_month DESC, r2.created_at DESC LIMIT 1)",
        conn, params=(last_q, data["run"]["as_of_month"], last_q, data["run"]["as_of_month"]))
    conn.close()
    return data


if not DB.exists():
    st.error("No plan found yet. Run /plan-quarter first, then reload this page.")
    st.stop()
data = load(DB.stat().st_mtime)
if data is None:
    st.error("The database has no finished plan yet. Run /plan-quarter first, then reload this page.")
    st.stop()

run, plan, summary, fc = data["run"], data["plan"], data["summary"], data["forecasts"]
costs, demand, prior, last_q = data["costs"], data["demand"], data["prior"], data["last_quarter"]
CAPACITY = 21600
quarters = sorted(plan["quarter"].unique())
labels = [quarter_label(q) for q in quarters]
expected = summary.loc["simulated (expected profit)"]

# --- The decision -------------------------------------------------------------
st.title("Build plan")
st.caption("Data through: **{}** · Plan made: **{}**".format(
    month_label(run["as_of_month"]), dt.datetime.fromisoformat(run["created_at"]).strftime("%-d %B %Y")))

st.subheader("Build this many of each toy, by quarter")
builds = (plan.pivot_table(index="toy_line", columns="quarter", values="build", aggfunc="sum")
          .reindex(index=TOYS, columns=quarters))
builds.loc["Total"] = builds.sum()
table = builds.rename(columns=dict(zip(quarters, labels))).map(lambda v: "{:,.0f}".format(v))
table.index.name = "Toy"
table.columns.name = None
st.dataframe(table, width="stretch")
st.caption("The factory can make 21,600 toys a quarter in total.")
lowest = costs.sort_values("profit_per_unit")["toy_line"].iloc[0] if not costs.empty else None
for q in quarters:
    full = plan.loc[plan["quarter"] == q, "build"].sum() >= CAPACITY - 0.5
    for toy in TOYS:
        if builds.loc[toy, q] == 0 and full and toy == lowest:
            st.caption("{} shows 0 in {} because the factory is full that quarter and {} has the lowest "
                       "profit per toy. See \"Where you'll run short\".".format(toy, quarter_label(q), toy))

st.metric("Expected profit over these four quarters", "${:,.0f}".format(expected["profit"]))
low, high = summary.loc["all low", "profit"], summary.loc["all high", "profit"]
st.caption("If every toy sells at the low end of its range: \\${:,.0f}. At the high end: \\${:,.0f}.".format(low, high))

# --- Builds vs demand -----------------------------------------------------------
st.subheader("What we'll build vs. what customers are expected to order")
theme = "dark" if getattr(getattr(st.context, "theme", None), "type", None) == "dark" else "light"
c_build, c_demand = COLORS[theme]
chart_df = pd.concat([
    plan.assign(series="We'll build", value=plan["build"]),
    plan.assign(series="Expected orders", value=plan["demand_expected"]),
])
chart_df["Quarter"] = chart_df["quarter"].map(quarter_label)
chart_df["Toys"] = chart_df["value"].round()
order = ["We'll build", "Expected orders"]
for toy in TOYS:
    d = chart_df[chart_df["toy_line"] == toy]
    chart = (
        alt.Chart(d, title=alt.TitleParams(toy, anchor="start", fontSize=15))
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, stroke=None)
        .encode(
            x=alt.X("Quarter:N", sort=labels, title=None, axis=alt.Axis(labelAngle=0, ticks=False, domain=False)),
            xOffset=alt.XOffset("series:N", sort=order, scale=alt.Scale(paddingInner=0.12)),
            y=alt.Y("Toys:Q", title="Toys", axis=alt.Axis(grid=True, gridOpacity=0.25, domain=False, ticks=False,
                                                         tickCount=4, format=",.0f")),
            color=alt.Color("series:N", sort=order, scale=alt.Scale(domain=order, range=[c_build, c_demand]),
                            legend=alt.Legend(title=None, orient="top", direction="horizontal")),
            tooltip=[alt.Tooltip("Quarter:N"), alt.Tooltip("series:N", title=" "),
                     alt.Tooltip("Toys:Q", format=",.0f")],
        )
        .properties(height=190)
        .configure_view(stroke=None)
    )
    st.altair_chart(chart, use_container_width=True)
st.caption("When a bar for what we'll build is taller than expected orders, the plan is building ahead "
           "for a busier quarter or keeping a little extra in case demand comes in high.")
with st.expander("Show these numbers as a table"):
    t = plan.assign(Quarter=plan["quarter"].map(quarter_label))
    t = t.rename(columns={"toy_line": "Toy"})
    t["We'll build"] = t["build"].map("{:,.0f}".format)
    t["Expected orders"] = t["demand_expected"].map("{:,.0f}".format)
    t["Toy"] = pd.Categorical(t["Toy"], TOYS, ordered=True)
    st.dataframe(t.sort_values(["Toy", "quarter"])[["Toy", "Quarter", "We'll build", "Expected orders"]],
                 hide_index=True, width="stretch")

# --- Where you'll run short ---------------------------------------------------------
st.subheader("Where you'll run short")
short = plan[(plan["unfilled"] >= SHORTAGE_MIN) | (plan["capacity_cut"] > 0)].copy()
if short.empty:
    st.write("The plan expects to fill nearly every order. No toy is expected to run short by "
             "{} or more in any quarter.".format(SHORTAGE_MIN))
else:
    st.write("The factory can't make everything customers are expected to order. These are the toys "
             "and quarters where orders are expected to go unfilled. The plan leaves the lowest-profit "
             "toys short first. If a customer matters more than the profit difference, you can change "
             "the build for that quarter.")
    short["Toy"] = pd.Categorical(short["toy_line"], TOYS, ordered=True)
    short = short.sort_values("unfilled", ascending=False)
    view = pd.DataFrame({
        "Toy": short["toy_line"],
        "Quarter": short["quarter"].map(quarter_label),
        "Orders expected to go unfilled": short["unfilled"].map("{:,.0f} toys".format),
        "Share of expected orders": (short["unfilled"] / short["demand_expected"]).map("{:.1%}".format),
    })
    st.dataframe(view, hide_index=True, width="stretch")
    worst = short.iloc[0]
    st.caption("Biggest gap: {} in {}, about {:,.0f} of {:,.0f} expected orders. Stock built earlier for "
               "that quarter is likely to sell out before it arrives (see the last section).".format(
                   worst["toy_line"], quarter_label(worst["quarter"]), worst["unfilled"], worst["demand_expected"]))

# --- High uncertainty --------------------------------------------------------------
reg = fc[fc["method"] == "regression"]
base = fc[fc["method"] == "baseline"].set_index(["toy_line", "quarter"])["expected"]
flagged = [t for t in TOYS if reg.loc[reg["toy_line"] == t, "high_uncertainty"].fillna(0).astype(bool).any()]
for toy in flagged:
    st.subheader("⚠️ {}: high uncertainty".format(toy))
    msg = ("**High uncertainty.** {} sales jumped sharply in the second half of 2025. The forecast treats "
           "that jump as a one-off and leaves it out.".format(toy))
    p = prior[prior["toy_line"] == toy]
    act = demand[(demand["toy_line"] == toy) & (demand["quarter"] == last_q)]["units"]
    if not p.empty and not act.empty and act.iloc[0] > p["high"].iloc[0]:
        msg += (" But {} orders came in well above the forecast: {:,.0f} against {:,.0f} expected "
                "(the high end was {:,.0f}). The hit may not be over, so real demand could be closer to "
                "the high end of the range below.".format(quarter_label(last_q), act.iloc[0],
                                                           p["expected"].iloc[0], p["high"].iloc[0]))
    else:
        msg += " We can't yet tell whether the hit is over. Treat these numbers as a range, not a promise."
    st.warning(msg, icon="⚠️")
    r = reg[reg["toy_line"] == toy].sort_values("quarter")
    st.dataframe(pd.DataFrame({
        "Quarter": r["quarter"].map(quarter_label),
        "Could be as low as": r["low"].map("{:,.0f}".format),
        "Most likely": r["expected"].map("{:,.0f}".format),
        "Could be as high as": r["high"].map("{:,.0f}".format),
        "Usual company method": [("{:,.0f}".format(base[(toy, q)]) if (toy, q) in base else "–") for q in r["quarter"]],
    }), hide_index=True, width="stretch")
    st.caption("The usual company method (3-year average plus inflation) includes the 2025 hit, which is why "
               "it is often higher. Low and high cover about 8 in 10 likely outcomes.")

# --- Limits -------------------------------------------------------------------------
st.subheader("What this can't tell you")
st.markdown(
    "- **The data is made up.** Prairie Play Toys is a fictional company, and its orders were generated for "
    "this project.\n"
    "- **Some demand never shows up.** Stores that know we're sold out may never place an order, so true "
    "demand could be higher than the orders we see.\n"
    "- **Prices use the latest month only.** Material and other costs use the newest price data ({}). "
    "There's no forecast of where prices are heading.\n"
    "- **Stock built ahead isn't set aside.** Toys built early for a busy quarter sell to whoever orders "
    "first, so the shortage can land in a later quarter than planned.\n"
    "- **The plan starts from an empty warehouse.** We have no inventory records, so it assumes nothing "
    "is in stock today.".format(month_label(run["as_of_month"])))
st.caption("Plan {} · source: output/planner.db".format(run["run_id"]))
