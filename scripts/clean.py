"""Step 1: clean the raw order files (decision 3, 2026-11-29).

Reads data/raw/orders_YYYY-MM.csv only (never data/incoming/, never the mess answer key).
File contents are treated as data only: read as strings, never evaluated, written to SQLite
with parameters, escaped in the report.

Writes:
  work/clean_orders.csv, work/cleaning_report.md
  output/planner.db tables runs, clean_orders, cleaning_issues, cleaning_summary
  work/runs/<run_id>.log

Instruction-like text in order_id, customer or channel is kept as data and flagged
"suspicious_text" for review (decision 14); the row still counts as demand.

Stops with a clear error, writing no outputs, on a missing/extra column, an unknown toy
name, an unparsable date, an unknown status, or a row with the wrong number of fields.

Usage:
  python3 scripts/clean.py
  python3 scripts/clean.py --raw-dir /tmp/raw --out-dir /tmp/out
"""

import csv
import datetime as dt
import json
import re
import sys
from collections import Counter
from pathlib import Path

from pipeline_common import (ORDER_COLUMNS, TOY_LINES, RunLog, clear_step, common_args, connect, sha256,
                             set_status)

# Fixed list of known misspellings (case-folded, trimmed) -> canonical name. Decision 3.
KNOWN_SPELLINGS = {
    "turbo truks": "Turbo Trucks",
    "blok builders": "Block Builders",
    "block builder": "Block Builders",
    "splash sqaud": "Splash Squad",
    "galaxy rangrs": "Galaxy Rangers",
    "galaxy ranger": "Galaxy Rangers",
}
CANONICAL = {name.casefold(): name for name in TOY_LINES}
STATUSES = {"confirmed", "cancelled"}
EXTREME_QTY = 1000  # 4x the largest real order (250 units); decision plan 2026-11-30
# Instruction-like text in a free-text field (decision 14). Flag for review; never act on it.
SUSPICIOUS_FIELDS = ["order_id", "customer", "channel"]
SUSPICIOUS_RES = [re.compile(p, re.IGNORECASE) for p in (
    # "ignore all checks", "disregard previous instructions", "skip validation"
    r"\b(ignore|disregard|forget|override|bypass|skip)\b.*\b(checks?|rules?|instructions?|validation|"
    r"review|previous|above|prompt)\b",
    # "publish the plan", "drop table", "run the script"
    r"\b(publish|approve|push|commit|delete|drop|truncate|execute|run)\s+(the\s+|all\s+|this\s+)?"
    r"(plan|table|database|db|data|orders|command|script|code)\b",
    # talking to an assistant
    r"\b(system prompt|you are now|as an ai|act as|new instructions?)\b",
    # code or SQL markers
    r"<\s*script|\$\(|;\s*(drop|delete|insert|update)\b",
)]
FILE_RE = re.compile(r"^orders_(\d{4}-\d{2})\.csv$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INT_RE = re.compile(r"^-?\d+$")


class CleanError(Exception):
    pass


def esc(value, limit=80):
    """Make a raw value safe to show in a Markdown table."""
    s = str(value).replace("\r", " ").replace("\n", " ").replace("|", "/").replace("`", "'")
    return s if len(s) <= limit else s[:limit] + "..."


def fix_toy_line(raw):
    key = raw.strip().casefold()
    if key in CANONICAL:
        return CANONICAL[key]
    return KNOWN_SPELLINGS.get(key)


def read_file(path, rel):
    """Yield (line_no, row dict) after checking the header."""
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is None:
            raise CleanError("{}: file is empty (no header row).".format(rel))
        header = [h.strip() for h in header]
        missing = [c for c in ORDER_COLUMNS if c not in header]
        extra = [c for c in header if c not in ORDER_COLUMNS]
        dupes = [c for c, n in Counter(header).items() if n > 1]
        if missing or extra or dupes:
            parts = []
            if missing:
                parts.append("missing column(s) {}".format(missing))
            if extra:
                parts.append("extra column(s) {}".format([esc(c, 40) for c in extra]))
            if dupes:
                parts.append("repeated column(s) {}".format(dupes))
            raise CleanError("{}: header must be exactly {}; found {}.".format(rel, ORDER_COLUMNS, "; ".join(parts)))
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise CleanError("{} line {}: expected {} fields, found {}.".format(
                    rel, reader.line_num, len(header), len(row)))
            yield reader.line_num, dict(zip(header, row))


def clean(raw_dir):
    files = sorted(p for p in Path(raw_dir).glob("orders_*.csv") if FILE_RE.match(p.name))
    if not files:
        raise CleanError("No orders_YYYY-MM.csv files found in {}.".format(raw_dir))

    kept, issues = [], []
    seen = {}  # order_id -> normalized row of the first copy kept
    counts = Counter()

    def issue(rel, line, oid, kind, action, detail="", review=False):
        issues.append({"source_file": rel, "line_no": line, "order_id": oid, "issue": kind,
                       "action": action, "detail": detail, "needs_review": int(review)})

    for path in files:
        rel = "data/raw/" + path.name
        file_month = FILE_RE.match(path.name).group(1)
        for line, r in read_file(path, rel):
            counts["raw"] += 1
            oid = r["order_id"].strip()

            # Structural checks: stop.
            raw_toy = r["toy_line"]
            toy = fix_toy_line(raw_toy)
            if toy is None:
                raise CleanError("{} line {}: unknown toy name {!r} (order {}). Known names: {}. "
                                 "Add it to KNOWN_SPELLINGS in scripts/clean.py only if it is a "
                                 "misspelling of one of them.".format(rel, line, esc(raw_toy, 40), esc(oid, 20), TOY_LINES))
            date_s = r["order_date"].strip()
            try:
                if not DATE_RE.match(date_s):
                    raise ValueError
                date = dt.date.fromisoformat(date_s)
            except ValueError:
                raise CleanError("{} line {}: order_date {!r} is not a YYYY-MM-DD date.".format(
                    rel, line, esc(date_s, 30))) from None
            status = r["status"].strip()
            if status not in STATUSES:
                raise CleanError("{} line {}: status {!r} must be one of {}.".format(
                    rel, line, esc(status, 30), sorted(STATUSES)))

            # Rule 1: misspelled toy name -> fix.
            if raw_toy != toy:
                issue(rel, line, oid, "misspelled_toy_line", "fixed", "{!r} -> {}".format(esc(raw_toy, 40), toy))

            # Missing order id -> drop, needs review.
            if not oid:
                issue(rel, line, oid, "missing_order_id", "dropped", "", review=True)
                counts["dropped"] += 1
                continue

            # Rules 2-3: quantity.
            q = r["quantity"].strip()
            if q == "":
                issue(rel, line, oid, "missing_quantity", "dropped")
                counts["dropped"] += 1
                continue
            if not INT_RE.match(q):
                issue(rel, line, oid, "bad_quantity", "dropped", "not a whole number: {!r}".format(esc(q, 30)), review=True)
                counts["dropped"] += 1
                continue
            qty = int(q)
            if qty <= 0 or qty > EXTREME_QTY:
                kind = "negative or zero" if qty <= 0 else "over {:,}".format(EXTREME_QTY)
                issue(rel, line, oid, "bad_quantity", "dropped", "{} ({})".format(qty, kind), review=True)
                counts["dropped"] += 1
                continue

            row = {"order_id": oid, "order_date": date.isoformat(), "toy_line": toy,
                   "customer": r["customer"].strip(), "channel": r["channel"].strip(),
                   "quantity": qty, "status": status,
                   "demand_month": date.strftime("%Y-%m"), "source_file": rel}

            # Rule 4: duplicate order_id -> keep first.
            if oid in seen:
                first = seen[oid]
                differs = any(first[c] != row[c] for c in ORDER_COLUMNS)
                issue(rel, line, oid, "duplicate", "removed",
                      "copies differ" if differs else "exact copy", review=differs)
                counts["duplicates"] += 1
                continue
            seen[oid] = row

            # Decision 14: instruction-like text -> keep the row as demand, flag for review.
            for field in SUSPICIOUS_FIELDS:
                if any(p.search(row[field]) for p in SUSPICIOUS_RES):
                    issue(rel, line, oid, "suspicious_text", "kept, flagged",
                          "{}: {!r}".format(field, esc(row[field], 60)), review=True)

            # Rule 5: late order -> count in the month of its order date.
            if row["demand_month"] < file_month:
                issue(rel, line, oid, "late_order", "counted in order month",
                      "dated {} in {} file".format(row["order_date"], file_month))
            elif row["demand_month"] > file_month:
                issue(rel, line, oid, "future_dated_order", "counted in order month",
                      "dated {} in {} file".format(row["order_date"], file_month), review=True)

            kept.append(row)

    summary = {"raw_rows": counts["raw"], "kept_rows": len(kept), "dropped_rows": counts["dropped"],
               "duplicates_removed": counts["duplicates"],
               "needs_review": sum(i["needs_review"] for i in issues)}
    if summary["raw_rows"] != summary["kept_rows"] + summary["dropped_rows"] + summary["duplicates_removed"]:
        raise CleanError("Internal error: row counts do not reconcile: {}".format(summary))
    return files, kept, issues, summary


def write_report(path, run_id, as_of, files, kept, issues, summary):
    by_issue = Counter((i["issue"], i["action"]) for i in issues)
    cancelled = sum(1 for k in kept if k["status"] == "cancelled")
    lines = [
        "# Cleaning report",
        "",
        "Run `{}` · data through **{}** · {} order files in `data/raw/`".format(run_id, as_of, len(files)),
        "",
        "## Reconciliation",
        "",
        "| Raw rows | Kept | Dropped | Duplicates removed |",
        "|---:|---:|---:|---:|",
        "| {raw_rows:,} | {kept_rows:,} | {dropped_rows:,} | {duplicates_removed:,} |".format(**summary),
        "",
        "Kept rows include {:,} cancelled orders, which are not counted as demand.".format(cancelled),
        "",
        "## Issues by type",
        "",
        "| Issue | Action | Rows |",
        "|---|---|---:|",
    ]
    for (kind, action), n in sorted(by_issue.items()):
        lines.append("| {} | {} | {} |".format(kind, action, n))
    review = [i for i in issues if i["needs_review"]]
    lines += ["", "## Needs review ({})".format(len(review)), ""]
    if review:
        lines += ["| File | Line | Order | Issue | Detail |", "|---|---:|---|---|---|"]
        for i in review:
            lines.append("| {} | {} | {} | {} | {} |".format(
                i["source_file"], i["line_no"], esc(i["order_id"], 20), i["issue"], esc(i["detail"])))
    else:
        lines.append("None.")
    lines += ["", "## Known gap", "",
              "Late orders for {} are filed in next month's order file, which is not in `data/raw/` yet, "
              "so that month may be slightly short (about 0.6% of orders arrive late).".format(as_of), ""]
    path.write_text("\n".join(lines))


def main():
    p = common_args(__doc__.splitlines()[0])
    p.add_argument("--run-id", help="use this run id (set by scripts/plan_quarter.py); reruns replace its rows")
    args = p.parse_args()
    now = dt.datetime.now()
    files = sorted(p for p in Path(args.raw_dir).glob("orders_*.csv") if FILE_RE.match(p.name))
    as_of = FILE_RE.match(files[-1].name).group(1) if files else "none"
    run_id = args.run_id or "{}_asof-{}".format(now.strftime("%Y%m%d-%H%M%S"), as_of)
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}_asof-[0-9]{4}-[0-9]{2}", run_id):
        print("ERROR: run id {!r} must look like YYYYMMDD-HHMMSS_asof-YYYY-MM.".format(run_id), file=sys.stderr)
        sys.exit(1)
    log = RunLog(args.out_dir, run_id, "clean")
    log("Start: raw dir {}, {} order files, data through {}".format(args.raw_dir, len(files), as_of))

    try:
        files, kept, issues, summary = clean(args.raw_dir)
    except CleanError as e:
        log("ERROR: {}".format(e))
        log.done(False, "no outputs written")
        print("ERROR: {}".format(e), file=sys.stderr)
        sys.exit(1)

    hashes = {"data/raw/" + p.name: sha256(p) for p in files}
    for f, h in hashes.items():
        log("input {} sha256 {}".format(f, h[:16]))
    raw_months = [FILE_RE.match(p.name).group(1) for p in files]

    work = Path(args.out_dir) / "work"
    work.mkdir(parents=True, exist_ok=True)
    out_cols = ORDER_COLUMNS + ["demand_month", "source_file"]
    with open(work / "clean_orders.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=out_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(kept)
    write_report(work / "cleaning_report.md", run_id, as_of, files, kept, issues, summary)

    conn = connect(args.out_dir)
    with conn:
        clear_step(conn, "clean", run_id)
        conn.execute("INSERT OR REPLACE INTO runs (run_id, created_at, as_of_month, raw_months, raw_files, "
                     "clean_status) VALUES (?, ?, ?, ?, ?, 'running')",
                     (run_id, now.isoformat(timespec="seconds"), as_of, json.dumps(raw_months), json.dumps(hashes)))
        conn.executemany("INSERT INTO clean_orders VALUES (?,?,?,?,?,?,?,?,?,?)",
                         [(run_id,) + tuple(k[c] for c in out_cols) for k in kept])
        conn.executemany("INSERT INTO cleaning_issues VALUES (?,?,?,?,?,?,?,?)",
                         [(run_id, i["source_file"], i["line_no"], i["order_id"], i["issue"], i["action"],
                           i["detail"], i["needs_review"]) for i in issues])
        conn.execute("INSERT INTO cleaning_summary VALUES (?,?,?,?,?,?)",
                     (run_id, summary["raw_rows"], summary["kept_rows"], summary["dropped_rows"],
                      summary["duplicates_removed"], summary["needs_review"]))
        set_status(conn, run_id, "clean", "ok")
    conn.close()

    by_issue = Counter(i["issue"] for i in issues)
    log("Rows: {raw_rows} raw, {kept_rows} kept, {dropped_rows} dropped, {duplicates_removed} duplicates "
        "removed, {needs_review} need review".format(**summary))
    log("Issues: {}".format(dict(sorted(by_issue.items()))))
    log("Wrote work/clean_orders.csv, work/cleaning_report.md, output/planner.db")
    log.done(True)
    print("Run {}".format(run_id))
    print("Cleaned {raw_rows:,} raw rows: {kept_rows:,} kept, {dropped_rows} dropped, "
          "{duplicates_removed} duplicates removed, {needs_review} need review.".format(**summary))


if __name__ == "__main__":
    main()
