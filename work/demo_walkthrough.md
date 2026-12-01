# Demo walkthrough: the March 2026 run (`20261130-105925_asof-2026-03`)

Open these in order. Paths are from the repo root.

1. **Raw file:** `data/raw/orders_2026-03.csv`
   - **Point at:** line 143, ORD-005946, quantity `99480`. Also line 71, ORD-005874, which has a blank quantity.
   - **Say:** "This is the month of orders exactly as it arrived, mistakes included, and we never edit it."
2. **Run log:** `work/runs/20261130-105925_asof-2026-03.log`
   - **Point at:** line 2, the copy with its sha256. Then the `[workflow] Step …: OK` lines (48, 76, 107, 145) and line 144, `34 of 34 checks passed`.
   - **Say:** "Every step of the run writes here, so we can see what happened and in what order."
3. **Cleaning report:** `work/cleaning_report.md`
   - **Point at:** line 3, the run id. Then Reconciliation (6,008 raw = 5,902 kept + 68 dropped + 38 duplicates), and line 61, where `99480` is dropped and marked for review.
   - **Say:** "The cleaner fixes only what it safely can and lists everything else for a person to look at."
4. **Forecast:** the same run log, lines 50–73
   - **Point at:** Galaxy Rangers 2026Q2–Q4 (expected 3,511 / 3,852 / 6,744) next to the company method (2,823 / 3,674 / 9,344), marked `HIGH UNCERTAINTY`.
   - **Say:** "For each toy we forecast a low, expected and high figure, and flag the toy we're least sure about."
5. **Plan file:** `output/plan_20261130-105925_asof-2026-03.md`
   - **Point at:** "Build quantities": the Total row 21,600 / 21,600 / 21,600 / 19,241, then expected profit **$641,887**, then "Where shortages land".
   - **Say:** "This is how many of each toy to build each quarter, within the factory's limit, and what we expect to earn."
6. **Reviewer verdict:** the same run log, line 481 onward
   - **Point at:** the final `[review] VERDICT: PASS`, `Problems: none`, and the two fix rounds before it (lines 159 and 325).
   - **Say:** "A separate, read-only reviewer checks the figures, and only a PASS goes forward."
7. **planner.db tables:** `output/planner.db`
   - **Point at:** `sqlite3 output/planner.db ".tables"`, then
     `sqlite3 -header -column output/planner.db "SELECT quarter, toy_line, build, round(demand_expected) AS forecast, round(unfilled) AS unfilled FROM plan WHERE run_id='20261130-105925_asof-2026-03' AND toy_line='Galaxy Rangers'"`
   - **Say:** "Every run is saved in one database, so any past plan can be pulled up and compared."
8. **Dashboard:** `python3 -m streamlit run app.py`, then open http://localhost:8501
   - **Point at:** the caption "uses orders through March 2026", the build table, and the "Where you'll run short" box.
   - **Say:** "This is what Dana, the operations manager, sees: the same plan in plain words, readable on a phone."

The cleaning report always holds the latest real run. If line 3 shows a different run id, it was overwritten by a newer real run.
