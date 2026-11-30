"""Prairie Play Toys build-plan dashboard (for Dana, the operations manager).

Reads the latest run in output/planner.db (read-only) and shows the build decision in plain words.

    streamlit run app.py
"""

import datetime as dt
import html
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

# Plain tables that fit the page width (headings wrap instead of hiding columns at phone width),
# with no toolbar or hidden index column. Colors inherit from the Streamlit theme.
st.markdown("""<style>
.pp-table {width: 100%; border-collapse: collapse; font-size: 0.875rem; margin: 0 0 0.5rem 0;}
.pp-table th, .pp-table td {padding: 0.4rem 0.5rem; border-bottom: 1px solid rgba(128,128,128,0.3);
  text-align: left; vertical-align: bottom;}
.pp-table th {font-weight: 600; line-height: 1.2;}
.pp-table td.num, .pp-table th.num {text-align: right;}
.pp-table td.num {white-space: nowrap;}
.pp-table tr.total td {font-weight: 600;}
/* Less empty space above the title, so the build table and the shortages fit on a phone's first screen. */
.block-container, [data-testid="stMainBlockContainer"] {padding-top: 2.5rem;}
@media (max-width: 640px) {
  .pp-table {font-size: 0.8125rem;}
  .pp-table th, .pp-table td {padding: 0.35rem 0.3rem;}
  h1 {font-size: 2rem !important; padding-top: 0 !important;}
}
</style>""", unsafe_allow_html=True)


def html_table(df, num_cols=(), total_last=False):
    """Render a DataFrame (already formatted as text) as a plain table. A space in a heading
    becomes a line break so quarter headings ('Apr–Jun 2026') wrap on narrow screens."""
    def th(c):
        cls = ' class="num"' if c in num_cols else ""
        return "<th{}>{}</th>".format(cls, html.escape(str(c)).replace(" 20", "<br>20"))

    rows = []
    for i, (_, r) in enumerate(df.iterrows()):
        cls = ' class="total"' if total_last and i == len(df) - 1 else ""
        cells = "".join('<td{}>{}</td>'.format(' class="num"' if c in num_cols else "", html.escape(str(r[c])))
                        for c in df.columns)
        rows.append("<tr{}>{}</tr>".format(cls, cells))
    st.markdown('<table class="pp-table"><thead><tr>{}</tr></thead><tbody>{}</tbody></table>'.format(
        "".join(th(c) for c in df.columns), "".join(rows)), unsafe_allow_html=True)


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
data_month = month_label(run["as_of_month"])
made_on = dt.datetime.fromisoformat(run["created_at"]).strftime("%-d %B %Y")
st.title("Build plan")
st.caption("This plan uses orders through **{}**. It is the latest plan the system has run (made {}).".format(
    data_month, made_on))

st.subheader("Build this many of each toy, by quarter")
builds = (plan.pivot_table(index="toy_line", columns="quarter", values="build", aggfunc="sum")
          .reindex(index=TOYS, columns=quarters))
builds.loc["Total"] = builds.sum()
table = builds.rename(columns=dict(zip(quarters, labels))).map(lambda v: "{:,.0f}".format(v))
table.index.name = "Toy"
table.columns.name = None
html_table(table.reset_index(), num_cols=labels, total_last=True)
st.caption("The factory can make 21,600 toys a quarter in total.")

short = plan[(plan["unfilled"] >= SHORTAGE_MIN) | (plan["capacity_cut"] > 0)].copy()
short = short.sort_values("unfilled", ascending=False)
with st.container(border=True):
    st.markdown("**Where you'll run short**")
    if short.empty:
        st.markdown("No toy is expected to run short by {} or more in any quarter.".format(SHORTAGE_MIN))
    else:
        st.markdown("\n".join("- **{}**, {}: about {:,.0f} orders unfilled".format(
            r["toy_line"], quarter_label(r["quarter"]), r["unfilled"]) for _, r in short.head(3).iterrows()))
        st.caption("Biggest {} of {}. Full list below.".format(min(3, len(short)), len(short)))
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
csv = builds.rename(columns=dict(zip(quarters, labels))).round().astype(int)
csv.index.name = "Toy"
st.download_button("Download the build plan (CSV)", csv.to_csv().encode("utf-8"),
                   file_name="build_plan_orders_through_{}.csv".format(run["as_of_month"]), mime="text/csv")

# --- Builds vs demand -----------------------------------------------------------
st.subheader("What we'll build vs. what customers are expected to order")
st.caption("Number of toys per quarter, for each toy.")
theme = "dark" if getattr(getattr(st.context, "theme", None), "type", None) == "dark" else "light"
c_build, c_demand = COLORS[theme]
order = ["We'll build", "Expected orders"]
for toy in TOYS:
    p = plan[plan["toy_line"] == toy]
    # Only the three columns Dana needs, so the chart's "Show data" view has no database columns.
    d = pd.concat([
        pd.DataFrame({"Quarter": p["quarter"].map(quarter_label), "Series": order[0], "Toys": p["build"]}),
        pd.DataFrame({"Quarter": p["quarter"].map(quarter_label), "Series": order[1], "Toys": p["demand_expected"]}),
    ], ignore_index=True)
    d["Toys"] = d["Toys"].round().astype(int)
    chart = (
        alt.Chart(d, title=alt.TitleParams(toy, anchor="start", fontSize=15, offset=8))
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, stroke=None)
        .encode(
            x=alt.X("Quarter:N", sort=labels, title=None,
                    axis=alt.Axis(labelAngle=0, ticks=False, domain=False, labelOverlap=False,
                                  labelExpr="split(datum.label, ' ')", labelFontSize=12)),
            xOffset=alt.XOffset("Series:N", sort=order, scale=alt.Scale(paddingInner=0.12)),
            y=alt.Y("Toys:Q", title=None, axis=alt.Axis(grid=True, gridOpacity=0.25, domain=False, ticks=False,
                                                       tickCount=4, format=",.0f", labelFontSize=12)),
            color=alt.Color("Series:N", sort=order, scale=alt.Scale(domain=order, range=[c_build, c_demand]),
                            legend=alt.Legend(title=None, orient="top", direction="horizontal", labelFontSize=12)),
            tooltip=[alt.Tooltip("Quarter:N"), alt.Tooltip("Series:N", title=" "),
                     alt.Tooltip("Toys:Q", format=",.0f")],
        )
        .properties(height=260, width="container",
                    autosize=alt.AutoSizeParams(type="fit", contains="padding"),
                    usermeta={"embedOptions": {"actions": False}})  # no View Source / Vega Editor menu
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
    html_table(t.sort_values(["Toy", "quarter"])[["Toy", "Quarter", "We'll build", "Expected orders"]],
               num_cols=("We'll build", "Expected orders"))

# --- Where you'll run short ---------------------------------------------------------
st.subheader("Where you'll run short")
if short.empty:
    st.write("The plan expects to fill nearly every order. No toy is expected to run short by "
             "{} or more in any quarter.".format(SHORTAGE_MIN))
else:
    st.write("The factory can't make everything customers are expected to order. These are the toys "
             "and quarters where orders are expected to go unfilled. The plan leaves the lowest-profit "
             "toys short first. If a customer matters more than the profit difference, you can change "
             "the build for that quarter.")
    view = pd.DataFrame({
        "Toy": short["toy_line"],
        "Quarter": short["quarter"].map(quarter_label),
        "Orders expected to go unfilled": ["{:,.0f} ({:.0%} of orders)".format(u, u / e) if e else "{:,.0f}".format(u)
                                           for u, e in zip(short["unfilled"], short["demand_expected"])],
    })
    html_table(view, num_cols=("Orders expected to go unfilled",))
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
    rng = ["Could be as low as", "Most likely", "Could be as high as", "Usual company method"]
    html_table(pd.DataFrame({
        "Quarter": r["quarter"].map(quarter_label),
        rng[0]: r["low"].map("{:,.0f}".format),
        rng[1]: r["expected"].map("{:,.0f}".format),
        rng[2]: r["high"].map("{:,.0f}".format),
        rng[3]: [("{:,.0f}".format(base[(toy, q)]) if (toy, q) in base else "–") for q in r["quarter"]],
    }), num_cols=rng)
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
st.caption("This plan was made on {} from orders through {}.".format(made_on, data_month))
