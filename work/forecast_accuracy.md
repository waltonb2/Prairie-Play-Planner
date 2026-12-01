# Forecast accuracy on held-out 2026 orders

Both forecasts use order data through 2025-12 only. Actuals are 2026Q1–Q3 confirmed orders from `data/incoming/`, cleaned with the same `clean.py` rules (late orders through 2026-10 counted in their order month).
Built by `checks/check_forecast_accuracy.py` in temp folders; `data/raw/` and `output/` unchanged.

Data through 2025-12: recomputed forecasts match stored run 20261130-101315_asof-2025-12 (largest difference 0.00 units).
Data through 2026-03: recomputed forecasts match stored run 20261130-105925_asof-2026-03 (largest difference 0.00 units).

## Average error per toy line (3 quarters each) and overall (12 line-quarters)

MAPE = mean |forecast − actual| / actual. MAE in units. Bias = mean signed % error (+ = too high).

| Toy line | Ours MAPE | Company MAPE | Ours MAE | Company MAE | Ours bias | Company bias | Lower error |
|---|---:|---:|---:|---:|---:|---:|---:|
| Turbo Trucks | 6.7% | 8.6% | 382 | 472 | +0.3% | +5.1% | Our forecast |
| Block Builders | 6.6% | 9.9% | 375 | 564 | +6.6% | -9.9% | Our forecast |
| Splash Squad | 2.9% | 4.2% | 103 | 169 | +2.9% | +4.2% | Our forecast |
| Galaxy Rangers | 40.8% | 31.4% | 1,840 | 1,439 | -40.8% | -31.4% | Company method |
| **Overall** | 14.3% | 13.5% | 675 | 661 | -7.7% | -8.0% | Company method |

## Detail per quarter

| Toy line | Quarter | Actual | Ours | Ours error | Company | Company error |
|---|---:|---:|---:|---:|---:|---:|
| Turbo Trucks | 2026Q1 | 6,104 | 5,514 | -9.7% | 5,778 | -5.3% |
| Turbo Trucks | 2026Q2 | 5,438 | 5,745 | +5.6% | 6,016 | +10.6% |
| Turbo Trucks | 2026Q3 | 5,182 | 5,431 | +4.8% | 5,693 | +9.9% |
| Block Builders | 2026Q1 | 5,732 | 6,042 | +5.4% | 5,103 | -11.0% |
| Block Builders | 2026Q2 | 5,768 | 5,978 | +3.6% | 5,037 | -12.7% |
| Block Builders | 2026Q3 | 5,579 | 6,184 | +10.8% | 5,248 | -5.9% |
| Splash Squad | 2026Q1 | 2,173 | 2,293 | +5.5% | 2,297 | +5.7% |
| Splash Squad | 2026Q2 | 5,653 | 5,783 | +2.3% | 5,880 | +4.0% |
| Splash Squad | 2026Q3 | 5,746 | 5,804 | +1.0% | 5,902 | +2.7% |
| Galaxy Rangers | 2026Q1 | 4,809 | 2,481 | -48.4% | 2,639 | -45.1% |
| Galaxy Rangers | 2026Q2 | 4,431 | 2,644 | -40.3% | 2,806 | -36.7% |
| Galaxy Rangers | 2026Q3 | 4,172 | 2,768 | -33.6% | 3,652 | -12.5% |

## Does the monthly re-plan reduce the error? (2026Q2–Q3)

Our forecast made with data through 2025-12 vs. the same model re-run with data through 2026-03 (3 more months, including the Galaxy Rangers Q1 actuals). Same 2 quarters for both; overall = 8 line-quarters.

|  | MAPE, data to 2025-12 | MAPE, data to 2026-03 | MAE, data to 2025-12 | MAE, data to 2026-03 |
|---|---:|---:|---:|---:|
| Galaxy Rangers | 37.0% | 14.2% | 1,596 | 620 |
| Other 3 lines | 4.7% | 5.0% | 260 | 274 |
| **Overall** | 12.8% | 7.3% | 594 | 361 |

| Toy line | Quarter | Actual | Data to 2025-12 | Error | Data to 2026-03 | Error |
|---|---:|---:|---:|---:|---:|---:|
| Turbo Trucks | 2026Q2 | 5,438 | 5,745 | +5.6% | 5,906 | +8.6% |
| Turbo Trucks | 2026Q3 | 5,182 | 5,431 | +4.8% | 5,592 | +7.9% |
| Block Builders | 2026Q2 | 5,768 | 5,978 | +3.6% | 5,893 | +2.2% |
| Block Builders | 2026Q3 | 5,579 | 6,184 | +10.8% | 6,099 | +9.3% |
| Splash Squad | 2026Q2 | 5,653 | 5,783 | +2.3% | 5,750 | +1.7% |
| Splash Squad | 2026Q3 | 5,746 | 5,804 | +1.0% | 5,771 | +0.4% |
| Galaxy Rangers | 2026Q2 | 4,431 | 2,644 | -40.3% | 3,511 | -20.8% |
| Galaxy Rangers | 2026Q3 | 4,172 | 2,768 | -33.6% | 3,852 | -7.7% |
