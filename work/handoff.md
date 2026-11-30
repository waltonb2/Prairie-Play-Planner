# Handoff — 2026-11-18

Read `AGENTS.md`, `decisions.md` and `work/context-log.md` first. The user reviews a plan before
any code is written, wants their changes to a plan logged in `decisions.md` as overrides, and
expects to be asked before every push.

## Built so far
- **Synthetic data** (`scripts/generate_data.py`, seed 42; reproducible byte for byte):
  - Orders: Jan 2023 – Dec 2025 in `data/raw/`, Jan – Oct 2026 in `data/incoming/`. 7,246 rows,
    4.7% cancelled, 213 messy rows (3%). The answer key is `work/generated_mess_log.csv`; use it
    in checks only.
  - `data/raw/toy_lines.csv` (wholesale price, discount < unit cost, material kg, other cost, storage),
    `material_prices.csv` (Jan 2023 base $/kg), `factory.csv` (shared 21,600 units/quarter).
- **FRED indexes** (`scripts/download_fred.py`): WPU066 (resin), PCU322211322211 (cardboard),
  CPIAUCSL (CPI, seasonally adjusted), 46 months each through Oct 2026, in `data/raw/fred_*.csv`.
  The user hand-checked the resin and cardboard files against FRED; both matched.
- **Checks**: `python3 checks/check_generated_data.py` (30 checks, all pass).
- **Cost rule**: dollar cost = base price × (index at t ÷ index at Jan 2023). CPI scales other
  cost and storage.
- Both scripts are the only writers of `data/raw/` and refuse to overwrite without `--force`.

## Next
1. Design the `/plan-quarter` workflow: the steps from raw files to a recommendation, and what
   each step reads and writes. Build it on the 2026-11-29 design decisions in `decisions.md`.
2. Write the Milestone 2 rough design (a plan first, no code until approved).

## Resolved 2026-11-29 (see "Design decisions" in `decisions.md`)
- **Which quarter:** a rolling 4-quarter plan, re-planned each time a new month arrives.
- **Leftovers:** carry over with storage cost each quarter. Clear at the discount price in January.
- **Cleaning rules:** a fixed set of rules (dedupe, drop and log, fix from known spellings, review
  flags, stop on schema errors).
- **Demand vs sales:** confirmed orders = true demand. Hidden demand is noted as a limitation.
- **Forecast:** a regression per line (trend + quarter effect) against the 3-year average + inflation
  baseline. Galaxy Rangers' hit is kept, with a wide range.
- **Cost outlook:** latest FRED values, no projection.
- **`data/incoming/`:** copy one month at a time into `data/raw/`. The months not yet copied are the holdout.
- **Capacity priority:** profit per unit (BB, GR, TT, SS). Unfilled orders are listed for the manager to override.

## Open questions
- `fred_CPIAUCSL.csv` has not been hand-checked.
- `AGENTS.md` needs an exception allowing the incoming-to-raw copy step (decision 7).
