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
