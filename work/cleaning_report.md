# Cleaning report

Run `20261130-105925_asof-2026-03` · data through **2026-03** · 39 order files in `data/raw/`

## Reconciliation

| Raw rows | Kept | Dropped | Duplicates removed |
|---:|---:|---:|---:|
| 6,008 | 5,902 | 68 | 38 |

Kept rows include 282 cancelled orders, which are not counted as demand.

## Issues by type

| Issue | Action | Rows |
|---|---|---:|
| bad_quantity | dropped | 35 |
| duplicate | removed | 38 |
| late_order | counted in order month | 31 |
| missing_quantity | dropped | 33 |
| misspelled_toy_line | fixed | 37 |

## Needs review (35)

| File | Line | Order | Issue | Detail |
|---|---:|---|---|---|
| data/raw/orders_2023-01.csv | 10 | ORD-000009 | bad_quantity | -32 (negative or zero) |
| data/raw/orders_2023-02.csv | 64 | ORD-000159 | bad_quantity | 57929 (over 1,000) |
| data/raw/orders_2023-04.csv | 4 | ORD-000344 | bad_quantity | -7 (negative or zero) |
| data/raw/orders_2023-05.csv | 23 | ORD-000489 | bad_quantity | -48 (negative or zero) |
| data/raw/orders_2023-06.csv | 93 | ORD-000708 | bad_quantity | -45 (negative or zero) |
| data/raw/orders_2023-07.csv | 33 | ORD-000794 | bad_quantity | -44 (negative or zero) |
| data/raw/orders_2023-07.csv | 83 | ORD-000845 | bad_quantity | -29 (negative or zero) |
| data/raw/orders_2023-09.csv | 8 | ORD-001033 | bad_quantity | -19 (negative or zero) |
| data/raw/orders_2023-09.csv | 95 | ORD-001119 | bad_quantity | -46 (negative or zero) |
| data/raw/orders_2023-10.csv | 71 | ORD-001233 | bad_quantity | 57535 (over 1,000) |
| data/raw/orders_2023-11.csv | 151 | ORD-001482 | bad_quantity | 80826 (over 1,000) |
| data/raw/orders_2023-12.csv | 10 | ORD-001520 | bad_quantity | -32 (negative or zero) |
| data/raw/orders_2024-01.csv | 14 | ORD-001694 | bad_quantity | 73665 (over 1,000) |
| data/raw/orders_2024-04.csv | 47 | ORD-002071 | bad_quantity | -48 (negative or zero) |
| data/raw/orders_2024-05.csv | 74 | ORD-002260 | bad_quantity | 75047 (over 1,000) |
| data/raw/orders_2024-05.csv | 133 | ORD-002321 | bad_quantity | -41 (negative or zero) |
| data/raw/orders_2024-09.csv | 17 | ORD-002802 | bad_quantity | 92955 (over 1,000) |
| data/raw/orders_2024-09.csv | 18 | ORD-002803 | bad_quantity | -47 (negative or zero) |
| data/raw/orders_2024-10.csv | 7 | ORD-002922 | bad_quantity | -24 (negative or zero) |
| data/raw/orders_2024-12.csv | 16 | ORD-003277 | bad_quantity | -32 (negative or zero) |
| data/raw/orders_2025-01.csv | 42 | ORD-003460 | bad_quantity | 54437 (over 1,000) |
| data/raw/orders_2025-03.csv | 42 | ORD-003723 | bad_quantity | 77930 (over 1,000) |
| data/raw/orders_2025-03.csv | 107 | ORD-003788 | bad_quantity | 58055 (over 1,000) |
| data/raw/orders_2025-05.csv | 12 | ORD-003960 | bad_quantity | 89761 (over 1,000) |
| data/raw/orders_2025-05.csv | 84 | ORD-004034 | bad_quantity | -36 (negative or zero) |
| data/raw/orders_2025-07.csv | 48 | ORD-004278 | bad_quantity | 70362 (over 1,000) |
| data/raw/orders_2025-08.csv | 18 | ORD-004390 | bad_quantity | -33 (negative or zero) |
| data/raw/orders_2025-08.csv | 84 | ORD-004455 | bad_quantity | -12 (negative or zero) |
| data/raw/orders_2025-08.csv | 185 | ORD-004555 | bad_quantity | 78958 (over 1,000) |
| data/raw/orders_2025-12.csv | 93 | ORD-005359 | bad_quantity | -7 (negative or zero) |
| data/raw/orders_2026-01.csv | 64 | ORD-005589 | bad_quantity | -50 (negative or zero) |
| data/raw/orders_2026-01.csv | 73 | ORD-005598 | bad_quantity | 71363 (over 1,000) |
| data/raw/orders_2026-02.csv | 114 | ORD-005779 | bad_quantity | -29 (negative or zero) |
| data/raw/orders_2026-03.csv | 118 | ORD-005921 | bad_quantity | -16 (negative or zero) |
| data/raw/orders_2026-03.csv | 143 | ORD-005946 | bad_quantity | 99480 (over 1,000) |

## Known gap

Late orders for 2026-03 are filed in next month's order file, which is not in `data/raw/` yet, so that month may be slightly short (about 0.6% of orders arrive late).
