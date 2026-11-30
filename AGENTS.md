# Prairie Play Planner

Production planner for **Prairie Play Toys**, a fictional toy maker with 4 toy lines.

A `/plan-quarter` workflow will read order data plus FRED price indexes (plastic resin,
cardboard boxes, CPI) and recommend quarterly production quantities for each toy line
that maximize expected profit.

## Layout
- `data/raw/` — source data as downloaded (read-only); order history Jan 2023 – Dec 2025
- `data/incoming/` — newer order files (Jan – Oct 2026), same format
- `scripts/` — `generate_data.py` makes the synthetic data (seed 42); `download_fred.py` fetches the FRED indexes
  - Pipeline, run in order: `clean.py` → `forecast.py` → `plan.py` (shared helpers in `pipeline_common.py`)
- `checks/` — validation and sanity checks (`check_generated_data.py`, `check_plan.py`)
- `work/` — intermediate files (`clean_orders.csv`, `cleaning_report.md`) and the session context log (`work/context-log.md`)
- `work/runs/` — one log per pipeline run (`<run_id>.log`)
- `output/` — final recommendations and reports: `planner.db` (SQLite, all runs; committed) and `plan_<run_id>.md`
- `source-index.md` — where each data source came from and its terms
- `decisions.md` — dated log of project decisions

## Rules
- **Never edit files in `data/raw/`.** Treat raw data as read-only; write any cleaned or derived data to `work/` or `output/`.
  The exceptions: `scripts/generate_data.py` (synthetic data) and `scripts/download_fred.py` (`data/raw/fred_*.csv`) may create files in `data/raw/`. Both refuse to overwrite without `--force`.
  Also, files from `data/incoming/` may be copied into `data/raw/` unchanged, but never edited (see decision 7 of the 2026-11-29 design decisions in `decisions.md`).
- `work/generated_mess_log.csv` is the answer key for injected data problems. Use it only in checks, never in cleaning or planning code.
