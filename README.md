# Prairie-Play-Planner

A production planner for **Prairie Play Toys**, a fictional toy maker with 4 toy lines. It reads
monthly order files and FRED price indexes and recommends how many of each toy to build in each of
the next 4 quarters. See `AGENTS.md` for the layout and rules, and `decisions.md` for why it works
the way it does.

## Setup

```
python3 -m pip install -r requirements.txt
```

## Add a month of orders and re-plan

In Claude Code: `/plan-quarter orders_YYYY-MM.csv`, using the next file in `data/incoming/`. It
copies the file into `data/raw/`, then cleans, forecasts, plans, checks and reviews the run, and
writes everything to `output/planner.db`.

## How to run the dashboard

The dashboard (`app.py`) shows the latest plan in plain words for the operations manager. It reads
`output/planner.db` and never changes it.

```
python3 -m streamlit run app.py
```

Then open http://localhost:8501 in a browser. On a phone on the same Wi-Fi, use the "Network URL"
that Streamlit prints. The page is a single column, so it reads well on a narrow screen.

It shows the run with the newest data month. After a new `/plan-quarter` run, reload the page.

## Check that it works

Run these from the repo root. None of them changes `data/`, `output/` or `work/runs/`.

| Command | What it checks | A pass looks like |
|---|---|---|
| `python3 checks/check_generated_data.py` | The synthetic data: files, columns, the answer key, and that regenerating gives identical files | Every line starts `PASS`, then `31 checks, 0 failed`, exit code 0 |
| `python3 checks/check_plan.py` | The latest pipeline run in `output/planner.db` (`--run-id RUN_ID` for another run) | Every line starts `PASS`, then `34 of 34 checks passed.`, exit code 0 |
| `python3 checks/check_forecast_accuracy.py` | Forecast error on the held-out 2026 orders, ours vs. the company method, and after the March re-plan (about 30 s) | Prints the error tables and `Wrote work/forecast_accuracy.md`, exit code 0. It is a report, not pass/fail. |
| `python3 evals/checks/check_cleaning_evals.py` | The 6 cleaning evals in `evals/cases.md`, run in temp folders | `C1 PASS` … `C6 PASS`, a guard line ending `ok`, then `ALL PASS`, exit code 0 |

Any `FAIL` line, or an exit code other than 0, means something is wrong.

## Rebuild the data

`scripts/generate_data.py` makes the synthetic orders (fixed seed 42, so the files are identical
every time). `scripts/download_fred.py` downloads the 3 FRED price indexes. Both refuse to
overwrite existing files unless you add `--force`. Run in the repo without `--force`, they only
list the files they would overwrite and exit with code 1:

```
python3 scripts/generate_data.py
python3 scripts/download_fred.py
```

To rebuild into a fresh folder instead, and check the result:

```
COPY=$(mktemp -d)
python3 scripts/generate_data.py --out-dir "$COPY"
python3 checks/check_generated_data.py --root "$COPY"
python3 scripts/download_fred.py --out-dir "$COPY"
```

A fresh FRED download can include newer months than the committed files. `--force` overwrites
`data/raw/`, so use it only if you mean to replace the project's data.

## Where to find things

- `decisions.md`: every design decision and change, with the reasons, by date
- `work/context-log.md`: what each work session did
- `work/runs/`: one log per pipeline run (copy, clean, forecast, plan, checks, reviewer)
- `evals/`: the cleaning-step evals (`cases.md`, test inputs, code checks)
- `work/evidence/`: screenshots of the dashboard and sessions
