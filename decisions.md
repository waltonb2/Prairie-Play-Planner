# Decisions

## 2026-11-18
Project set up; chose toy company problem.

## 2026-11-18 — Order file format
Order data arrives as one CSV per month in `data/raw/`, named `orders_YYYY-MM.csv`
(e.g. `orders_2026-10.csv`).

| Column | Format / allowed values |
|--------|-------------------------|
| `order_id` | Unique order identifier |
| `order_date` | Date, `YYYY-MM-DD` |
| `toy_line` | One of: `Turbo Trucks`, `Block Builders`, `Splash Squad`, `Galaxy Rangers` |
| `customer` | Customer name |
| `channel` | `retail` or `online` |
| `quantity` | Units ordered |
| `status` | `confirmed` or `cancelled` |

Prices and costs are not in the order files. They live separately in `toy_lines.csv`.

Example rows:

```csv
order_id,order_date,toy_line,customer,channel,quantity,status
ORD-1001,2026-10-03,Turbo Trucks,Maple Street Toys,retail,120,confirmed
ORD-1002,2026-10-07,Galaxy Rangers,Online Direct,online,35,confirmed
ORD-1003,2026-10-15,Splash Squad,Lakeside Kids Co,retail,80,cancelled
```

## 2026-11-18 — Synthetic data generator
Data is synthetic, made by `scripts/generate_data.py` with fixed seed 42 (byte-identical on
every run). It is the only writer of `data/raw/` and refuses to overwrite existing files
without `--force`. `checks/check_generated_data.py` verifies the output.

- Orders: Jan 2023 – Dec 2025 in `data/raw/`; Jan – Oct 2026 in a new `data/incoming/`
  folder (data that "arrives later", kept apart from the history).
- About 5% of orders cancelled. About 3% of rows have one problem: a duplicate row, a missing
  quantity, a misspelled toy line, a negative or extreme quantity, or a late order filed in the
  next month's file. The answer key is `work/generated_mess_log.csv`; cleaning code must not
  read it.
- Patterns: Turbo Trucks steady with a ~15% Q4 bump; Block Builders +10% a year with an Oct–Dec
  peak; Splash Squad peaks Apr–Sep; Galaxy Rangers has a big Q4 peak plus a surprise hit that
  ramps up from Jul 2025 (×2.5 by Q4 2025) and fades through 2026.
- Order files keep the column format above. Per-line economics are in `data/raw/toy_lines.csv`,
  material base prices in `data/raw/material_prices.csv`, and factory capacity in
  `data/raw/factory.csv`.

## 2026-11-18 — Cost rule: indexes to dollars
FRED gives price indexes, not dollars. `data/raw/material_prices.csv` holds a base price per kg
for resin ($1.50) and cardboard ($0.90) as of Jan 2023. The rule:

**dollar cost in month t = base price per kg × (index at t ÷ index at Jan 2023)**

CPI scales `other_unit_cost` and storage cost the same way. FRED series IDs (resin WPU0661,
cardboard PCU322211322211, CPI CPIAUCSL) are tentative until the data is downloaded.

## 2026-11-18 — Overrides of the first generator plan
After reviewing the first plan, we changed five things:
1. **Discount price is below each toy's total unit cost**, so leftover toys lose money. `price`
   is the average wholesale selling price (not retail). Prices were lowered to wholesale levels.
2. **Base prices per kg for resin and cardboard added** (Jan 2023), with the index-scaling cost
   rule above. The first plan had physical amounts only.
3. **One shared factory capacity per quarter** (21,600 units across all 4 lines) replaces
   per-line capacity. It covers an average quarter (2023–25 mean is about 20,200 confirmed
   units) but falls short in every Q4 (about 22,300–33,900).
4. **Galaxy Rangers hit ramps up from Jul 2025** (Jul ×1.3, Aug ×1.7, Sep ×2.2, Oct–Dec ×2.5)
   instead of lasting all of 2025.
5. **Verification is a saved script**, `checks/check_generated_data.py`, instead of a one-off
   command.

## 2026-11-18 — FRED series checked
On 2026-11-18 the user checked all 3 FRED series pages: WPU066 (resin), PCU322211322211
(cardboard) and CPIAUCSL (CPI). For each one, the source is the U.S. Bureau of Labor Statistics.
The series notes have no copyright notice. FRED shows only its generic banner ("Data in this
graph are copyrighted. Please review the copyright information in the series notes before
sharing.") and tags each series "Public Domain: Citation Requested". We will cite each series
using FRED's suggested citation (see `source-index.md`).

**Resin series corrected: WPU066, not WPU0661.** WPU0661 does not exist on FRED (404). This
replaces the tentative ID in the cost-rule entry above. `data/raw/material_prices.csv` still says
WPU0661, so it needs fixing in `scripts/generate_data.py` and a regeneration.
(Done the same day; only that line changed.)

## 2026-11-18 — FRED downloads hand-checked
On 2026-11-18 the user hand-checked two downloaded files against the FRED website, and both matched:
- `data/raw/fred_WPU066.csv`: 2023-01 = 275.754
- `data/raw/fred_PCU322211322211.csv`: 2023-01 = 449.400

`fred_CPIAUCSL.csv` was not hand-checked.

## 2026-11-18 — Keep CPIAUCSL (seasonally adjusted)
We keep CPIAUCSL, the seasonally adjusted CPI. CPI only scales `other_unit_cost` and storage
cost, where a smooth series is fine. Seasonal swings matter for demand, not for these costs.

## 2026-11-29 — Design decisions
Decisions for the `/plan-quarter` workflow. These answer the open questions in `work/handoff.md`.

1. **Plan coverage: a rolling 4-quarter plan, re-planned each time a new month's orders arrive.**
   *Why:* Q4 demand exceeds the shared capacity of 21,600 units. Looking 4 quarters ahead shows
   the Q4 crunch early enough to build stock ahead in Q2–Q3.
2. **Leftovers: carry them into the next quarter and pay storage each quarter. Anything still
   left after the holidays is cleared at the discount price in January.**
   *Why:* building ahead only works if stock can carry over. The January clearance stops stock
   from building up forever, and it charges the real loss, since the discount price is below unit cost.
3. **Cleaning rules:**
   - Duplicate `order_id`: keep one row.
   - Missing quantity: drop the row and log it.
   - Misspelled toy name: fix it from a fixed list of known spellings. An unknown name stops the run
     with a clear error.
   - Negative or extreme quantity: drop the row and show it as "needs review".
   - Late order (filed in the next month's file): count it in the month of its `order_date`.
   - Cancelled: not counted as demand.
   - Missing or extra column: stop the run with a clear error.

   *Why:* each fix is predictable and can be audited. Anything we can't fix safely either stops the
   run or is shown for review, so nothing is guessed silently. The rules come from the data
   itself, never from `work/generated_mess_log.csv`.
4. **Demand: confirmed orders count as true demand, even above capacity.**
   *Why:* orders are placed before production, so they aren't cut off by what we could make.
   *Limitation (show on the dashboard):* stores that know we're sold out may never order, so some
   demand never appears in the data.
5. **Forecast: one regression per toy line (trend plus a quarter-of-year effect). Baseline to beat:
   the company's current method (3-year average + inflation).** Galaxy Rangers' 2025 hit stays in
   the data. Its forecast is shown with a wide low/expected/high range and flagged as high uncertainty.
   *Why:* a simple model that can be explained covers the trend and seasonal patterns. Comparing
   it to the current method shows whether it is actually better. Dropping the hit would hide real
   risk, so we show it as uncertainty instead.
6. **Costs: use the latest FRED values only, with no price forecast.**
   *Why:* keeps the plan simple and easy to check. Forecasting index prices would add error
   without a clear gain. Re-planning each month picks up new values.
7. **New data: copy one file from `data/incoming/` into `data/raw/`, then run `/plan-quarter` with that
   file.** Holding out 2026 also lets us test forecast accuracy against the baseline.
   *Why:* this acts out month-by-month arrival of new data. The 2026 months not yet copied work as
   a true out-of-sample test.
   *Follow-up (done 2026-11-29):* `AGENTS.md` now allows files from `data/incoming/` to be copied
   into `data/raw/` unchanged, never edited.
8. **Capacity priority: highest profit per unit first. The order is Block Builders, Galaxy
   Rangers, Turbo Trucks, Splash Squad. The dashboard lists unfilled orders so the manager can
   override.**
   *Why:* when capacity is short, this order maximizes profit. At base costs the margins are about
   $10.9, $9.3, $7.3 and $5.9 per unit. Listing unfilled orders keeps customer and relationship
   calls in the manager's hands.

## 2026-11-29 — CPI download hand-checked
On 2026-11-29 the user hand-checked `data/raw/fred_CPIAUCSL.csv` against the FRED website, and
it matched: 2023-01 = 300.420. All 3 FRED files have now been hand-checked.
