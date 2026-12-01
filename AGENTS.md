# Prairie Play Planner

Production planner for **Prairie Play Toys**, a fictional toy maker with 4 toy lines.

The `/plan-quarter` workflow reads order data plus FRED price indexes (plastic resin,
cardboard boxes, CPI) and recommends quarterly production quantities for each toy line
that maximize expected profit.

## Layout
- `data/raw/` — source data as downloaded (read-only); order history Jan 2023 – Dec 2025
- `data/incoming/` — newer order files (Jan – Oct 2026), same format
- `scripts/` — `generate_data.py` makes the synthetic data (seed 42); `download_fred.py` fetches the FRED indexes
  - Pipeline, run in order: `clean.py` → `forecast.py` → `plan.py` (shared helpers in `pipeline_common.py`)
  - `plan_quarter.py` runs the whole pipeline for `/plan-quarter`; `log_step.py` appends to a run log
- `.claude/commands/plan-quarter.md` — the `/plan-quarter` slash command
- `.claude/agents/reviewer.md` — the read-only reviewer subagent
- `checks/` — validation and sanity checks (`check_generated_data.py`, `check_plan.py`), and
  `check_forecast_accuracy.py` (2026 holdout: our forecast vs. the company method, and the March re-plan; writes `work/forecast_accuracy.md`)
- `evals/` — HW4 evals for the cleaning step: `cases.md` (cases, metrics, how to run), `inputs/` (test files), `checks/` (code checks; run the cleaner in a temp folder, never touch `data/raw/`)
- `work/` — intermediate files (`clean_orders.csv`, `cleaning_report.md`) and the session context log (`work/context-log.md`)
- `work/runs/` — one log per pipeline run (`<run_id>.log`)
- `output/` — final recommendations and reports: `planner.db` (SQLite, all runs; committed) and `plan_<run_id>.md`
- `app.py` — Streamlit dashboard for Dana (operations manager); reads the latest run in `output/planner.db` read-only
- `requirements.txt` — Python packages (pandas, numpy, streamlit)
- `source-index.md` — where each data source came from and its terms
- `decisions.md` — dated log of project decisions

## Rules
- **Never edit files in `data/raw/`.** Treat raw data as read-only; write any cleaned or derived data to `work/` or `output/`.
  The exceptions: `scripts/generate_data.py` (synthetic data) and `scripts/download_fred.py` (`data/raw/fred_*.csv`) may create files in `data/raw/`. Both refuse to overwrite without `--force`.
  Also, files from `data/incoming/` may be copied into `data/raw/` unchanged, but never edited (see decision 7 of the 2026-11-29 design decisions in `decisions.md`). Only `scripts/plan_quarter.py` does this copy.
- `work/generated_mess_log.csv` is the answer key for injected data problems. Use it only in checks, never in cleaning or planning code.
- Nothing is committed or pushed without the user's approval.

## Workflow: `/plan-quarter orders_YYYY-MM.csv`
1. `scripts/plan_quarter.py` copies the file from `data/incoming/` into `data/raw/`:
   - unchanged, with matching sha256
   - only the month right after the latest one
   - never overwriting

   It then runs `clean.py`, `forecast.py`, `plan.py` and `checks/check_plan.py` under one run id.
   It stops with a clear message at the first step that fails.
2. The `reviewer` subagent checks the run and replies `VERDICT: PASS` or `VERDICT: FAIL`.
   - On FAIL, the main session fixes the cause and reruns the same run id
     (`plan_quarter.py --rerun <run_id> --round N`), then the reviewer checks again.
   - At most 3 rounds, then it stops and reports.
   - A fix that would change a decision in `decisions.md` goes to the user instead.
3. Every step goes into `work/runs/<run_id>.log`:
   - the copy, each pipeline step and the check results
   - the reviewer's verdicts and each fix
   - the final "awaiting approval"
4. The workflow then stops. Commits and pushes happen only after the user approves them.

## Why the reviewer exists
- **The checks only catch problems someone thought of in advance.** Pipeline v1 passed all 33
  checks while its Galaxy Rangers forecast was about double the baseline, because the trend
  treated the 2025 hit as growth. A person spotted that by looking at the figures, not a check.
- **The reviewer is that second look, made routine.** It's an independent reader with a fresh
  context, so it doesn't share the assumptions of the session that wrote the code. It compares
  each run's figures with the run log, the plan file and `decisions.md`, and it flags figures
  that are internally consistent but implausible.
- **It's read-only (Read, Grep and Glob only),** so it can't make a problem pass by changing
  data, code or outputs. Fixes are made in the open by the main session and logged.
- **Fixes stop after 3 rounds,** so a problem that won't go away is handed to a person
  instead of looping.
