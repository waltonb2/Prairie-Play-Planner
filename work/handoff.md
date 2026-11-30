# Handoff — 2026-11-30

Read `AGENTS.md`, `decisions.md` and `work/context-log.md` first.

**How the user works:**
- Show a plan before writing any code. The user often changes it, and wants each change logged in
  `decisions.md` as an override.
- Log every session in `work/context-log.md`.
- Commit only when asked, and ask before every push unless the request says to push.

## Where things stand
- **Data:** synthetic orders (seed 42) plus 3 FRED indexes, all hand-checked against FRED.
  - `data/raw/` now holds Jan 2023 – **Mar 2026**: the 36 original files plus 3 unchanged copies
    from `data/incoming/`.
  - **Next file to run:** `orders_2026-04.csv`. Apr – Oct 2026 is still the holdout.
  - The answer key `work/generated_mess_log.csv` is for checks only.
- **Pipeline:** `scripts/clean.py` → `forecast.py` → `plan.py`, writing to `output/planner.db`.
  `output/planner.db` is committed on purpose (2026-11-30 override).
  - Decisions 1–13 govern it, plus 11b.
  - **Forecast:** a regression per line (trend + quarter effect), with one flag per event quarter
    for the Galaxy Rangers 2025 hit.
  - **Builds:** the newsvendor rule. Leftover cost Co = storage until year-end + the January
    clearance loss.
  - **Capacity:** 21,600 a quarter, with building ahead and profit-priority cuts.
  - **Shortages:** shown where they actually land (decision 13).
- **`/plan-quarter orders_YYYY-MM.csv`** (`.claude/commands/plan-quarter.md`, runner `scripts/plan_quarter.py`):
  - copies the next month into `data/raw/`, unchanged and never overwriting
  - runs the pipeline plus `checks/check_plan.py` under one run id, and stops at the first failure
  - runs the reviewer, with at most 3 fix rounds
  - logs everything to `work/runs/<run_id>.log`
  - stops for approval before any commit or push
- **Reviewer** (`.claude/agents/reviewer.md`): read-only (Read, Grep and Glob only). It replies
  `VERDICT: PASS` or `FAIL` with evidence. Why it exists is explained in `AGENTS.md`.
  - The agent type only loads after Claude Code restarts. It was available for the Feb and Mar runs.
- **Checks:** `checks/check_plan.py` has 34 checks, including the cleaner error tests and the
  answer-key comparison. `checks/check_generated_data.py` has 31 checks and allows only
  identical copies from `data/incoming/` in `data/raw/`. All pass.
- **Runs so far** (each through `/plan-quarter`; reviewer PASS; committed and pushed):

  | Data through | Run | Plans | Expected profit | Unfilled units |
  |---|---|---|---:|---:|
  | Jan 2026 | `20261130-104256_asof-2026-01` | 2026Q2–2027Q1 | $634,166 | 1,046 |
  | Feb 2026 | `20261130-105540_asof-2026-02` | 2026Q2–2027Q1 | $631,509 | 1,058 |
  | Mar 2026 | `20261130-105925_asof-2026-03` | 2026Q2–2027Q1 | $641,887 | 4,560 |

  The Dec 2025 runs (v1, the intermediate run and v2 final `20261130-101315`) are also in the database.
- **Dashboard** (`app.py`, Streamlit 1.50): for Dana, the operations manager.
  - Plain words, a single column, read-only on the newest data month's run.
  - Run it with `python3 -m streamlit run app.py`. Setup is in the README and `requirements.txt`.
  - The `streamlit` command itself isn't on PATH, so use `python3 -m`.

## Known issues to keep in mind
- **The Galaxy Rangers hit may not be over.** Jan–Mar 2026 came in at 4,793 against the
  December forecast of 2,481 (high end 2,988). The forecast may run low for 2026 (risk accepted
  in decision 11b). The dashboard warns about this.
- **Built-ahead stock isn't reserved** for the quarter it was built for (known limitation,
  decision 13). In the Mar run, Splash Squad is about 99.8% short in Oct–Dec 2026.
- **Every run assumes zero starting inventory** (decision 9).

## Next
1. **HW4 evals.** Details to confirm with the user.
2. **Chrome DevTools MCP.** Set up, presumably to look at the dashboard in a real browser. The
   built-in browser can't open a localhost server started from the shell. Confirm the goal with the user.
3. **Broken-file test.** Run `/plan-quarter` on a malformed order file and show it stops cleanly
   with a clear error and nothing written. Never put a broken file in the real `data/raw/` or
   `data/incoming/`; use a temp folder, through the runner's `--raw-dir`, `--incoming-dir` and
   `--out-dir` options. Confirm the exact scenario with the user.

## Open questions
None outstanding. The HW4, Chrome DevTools MCP and broken-file test details are to be confirmed
with the user at the start of the next session.
