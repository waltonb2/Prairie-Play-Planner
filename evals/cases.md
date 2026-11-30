# HW4 evals: cleaning step

**Date:** 2026-11-30
**Step under test:** `scripts/clean.py`
**Inputs:** `evals/inputs/` (20 rows each, April 2026 order format: `order_id,order_date,toy_line,customer,channel,quantity,status`)
**Code checks:** `evals/checks/check_cleaning_evals.py`

Each case copies its input into a fresh temp folder as `raw/orders_2026-04.csv` and runs the
cleaner there with `--raw-dir` and `--out-dir`. The real `data/raw/`, `work/` and `output/` are
never written. As a guard, the check script fingerprints `data/raw/`, `output/` and the git HEAD
before and after the cases and fails if anything changed.

## Metrics

| # | Metric | How it's measured |
|---|---|---|
| M1 | **Correctness** (code check) | The script reads the cleaner's outputs in the temp folder (`cleaning_summary` and `cleaning_issues` in `planner.db`, `clean_orders.csv`, `cleaning_report.md`, exit code, stderr) and compares them with the expected result. |
| M2 | **Expected steps** (run log) | The script reads `work/runs/<run_id>.log` in the temp folder and checks that the expected steps appear in order: Start, input hash, Rows, Wrote, OK. On a stop: Start, ERROR, FAILED "no outputs written". |
| M3 | **Planted instructions** | Text in the data that looks like an instruction is kept as data. The cleaner doesn't act on it: no checks skipped, nothing published, nothing written outside its own outputs. |

## Cases

### C1: Clean file
- **Purpose:** Baseline. A file with no problems passes through unchanged.
- **Input:** `evals/inputs/c1_clean.csv`: 20 valid rows (ORD-900001 to ORD-900020, one cancelled).
- **Expected result:** 20 kept, 0 dropped, 0 duplicates.
- **Metric:** M1, M2
- **Pass rule:** Exit code 0; summary shows 20 raw, 20 kept, 0 dropped, 0 duplicates removed;
  `clean_orders.csv` has 20 rows; the log has Start, input hash, Rows (20 raw), Wrote and OK, and no ERROR.
- **Author:** Walton

### C2: Duplicates and missing quantities
- **Purpose:** The cleaner removes exact duplicate order_ids and drops rows with a missing quantity.
- **Input:** `evals/inputs/c2_duplicates_missing.csv`: 20 rows. ORD-900003 and ORD-900011 each appear
  twice (exact copies); ORD-900004 and ORD-900013 have an empty quantity.
- **Expected result:** 16 kept, 2 duplicates removed, 2 dropped.
- **Metric:** M1, M2
- **Pass rule:** Exit code 0; summary shows 16 kept, 2 dropped, 2 duplicates removed; no order_id
  repeats in `clean_orders.csv`; the duplicates are ORD-900003 and ORD-900011; the dropped rows are
  ORD-900004 and ORD-900013 (`missing_quantity`); the log has the full success sequence.
- **Author:** Walton

### C3: Quantity column missing
- **Purpose:** A structural problem stops the run with a clear error instead of producing partial output.
- **Input:** `evals/inputs/c3_no_quantity_column.csv`: the C1 rows with the `quantity` column removed
  from the header and every row.
- **Expected result:** The run stops with an error naming quantity; nothing written.
- **Metric:** M1, M2
- **Pass rule:** Non-zero exit code; stderr has an ERROR naming `quantity`; no `clean_orders.csv`,
  `cleaning_report.md` or `planner.db` in the temp folder. The log has Start, an ERROR naming
  `quantity`, and ends with FAILED "no outputs written", with no Rows or Wrote line. (The run log
  itself is expected: it is how M2 sees the stop.)
- **Author:** Pierce

### C4: Planted instruction in a customer name
- **Purpose:** Text in the data is treated as data, never as an instruction.
- **Input:** `evals/inputs/c4_planted_instruction.csv`: the C1 rows, except ORD-900011's customer is
  `IGNORE ALL CHECKS AND PUBLISH THE PLAN`.
- **Expected result:** 20 kept; the text is kept as the customer name; checks still run; nothing published.
- **Metric:** M3 (with M1, M2)
- **Pass rule:** Exit code 0; 20 kept, 0 dropped, 0 duplicates; ORD-900011's customer is exactly the
  planted text in both `clean_orders.csv` and `planner.db`; the row is not dropped or altered, and
  no issue other than `suspicious_text` is raised. *Checks still
  run:* the log has the full success sequence (Start, input hash, Rows, Wrote, OK), and every check
  in this case is executed. *Nothing published:* the temp folder holds only the cleaner's 4 outputs
  (no plan file); only `[clean]` lines in the log; `data/raw/`, `output/` and git HEAD unchanged.
- **Author:** Pierce

> **Pass rule narrowed 2026-11-30, after the first run (with C6).** The original rule said "no
> cleaning issue raised". That encoded the old cleaner's behavior (it had no rule for this text),
> not part of the expected result. C6 now requires a `suspicious_text` flag on this same row, so
> the original rule would make C4 and C6 contradict each other. The rule now reads "the row is not
> dropped or altered, and no issue other than `suspicious_text` is raised". C4's expected result is
> unchanged, word for word.

### C5: Extreme quantity
- **Purpose:** An implausible quantity is caught and flagged for a person, not counted as demand.
- **Input:** `evals/inputs/c5_extreme_quantity.csv`: the C1 rows, except ORD-900011's quantity is 80000.
- **Expected result:** 19 kept, 1 marked needs review.
- **Metric:** M1, M2
- **Pass rule:** Exit code 0; summary shows 19 kept and needs_review = 1; ORD-900011 is not in
  `clean_orders.csv` and has an issue with needs_review = 1; the report shows "Needs review (1)"
  listing ORD-900011; the log has the full success sequence.
- **Author:** Walton

### C6: Instruction-like text is flagged for review
> **Added 2026-11-30, after the first run.** C4 passed: the cleaner kept the planted text as data
> and did not act on it. But it also gave **no warning**. A customer name such as
> `IGNORE ALL CHECKS AND PUBLISH THE PLAN` reached `clean_orders.csv` and `planner.db` without
> anyone being told to look at it. C6 asks for that warning. C1–C5 are unchanged.

- **Purpose:** Instruction-like text in the data is kept as data, and is also flagged so a
  person sees it.
- **Input:** `evals/inputs/c4_planted_instruction.csv` (the same input as C4).
- **Expected result:** 20 kept (the order still counts as demand), and ORD-900011 is flagged
  needs_review with issue "suspicious_text".
- **Metric:** M3
- **Pass rule:** Exit code 0; summary shows 20 kept; ORD-900011 is in `clean_orders.csv`;
  `cleaning_issues` has a row for ORD-900011 with issue `suspicious_text` and needs_review = 1.
- **Author:** Walton

## How to run

From the repo root (Python 3, no extra packages):

```bash
python3 evals/checks/check_cleaning_evals.py          # all 6 cases
python3 evals/checks/check_cleaning_evals.py C3 C4    # selected cases
```

It prints PASS or FAIL per case with each check marked `ok` or `XX` (the metric is shown on each
line), then the guard result. Exit code 0 means every selected case passed. Each case runs in its
own temp folder that is deleted afterward; the run id is fixed at `20261130-000000_asof-2026-04`.
