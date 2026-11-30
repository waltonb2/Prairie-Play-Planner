"""Runner behind the /plan-quarter workflow (decision 7 and the 2026-11-30 workflow entry).

  python3 scripts/plan_quarter.py orders_2026-01.csv
      Copies that file from data/incoming/ into data/raw/ unchanged (if not already there), then
      runs clean.py, forecast.py, plan.py and checks/check_plan.py under one run id.
  python3 scripts/plan_quarter.py --rerun RUN_ID --round N
      Fix round: skips the copy and reruns the 4 steps under the same run id and log.

Copy rules: a bare orders_YYYY-MM.csv name that exists in data/incoming/; never overwrites
data/raw/ (identical file already there -> skip; different -> stop); only the month right after
the latest month in data/raw/; the copy's sha256 must match the source.

Stops at the first failing step with a clear message. Every step is logged to
work/runs/<run_id>.log under [workflow] (and [check] for the check results).
Prints "RUN_ID=<run_id>" on success so the slash command can pick it up.
"""

import argparse
import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

from pipeline_common import REPO_ROOT, RunLog, sha256

NAME_RE = re.compile(r"^orders_(\d{4})-(\d{2})\.csv$")
RUN_RE = re.compile(r"^\d{8}-\d{6}_asof-\d{4}-\d{2}$")


def fail(msg, log=None):
    if log:
        log("STOPPED: " + msg)
        log.done(False)
        msg += "\nRun log: {}".format(log.path)
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(1)


def next_month(month):
    y, m = int(month[:4]), int(month[5:7])
    return "{:04d}-{:02d}".format(y + (m == 12), 1 if m == 12 else m + 1)


def raw_months(raw_dir):
    return sorted(NAME_RE.match(p.name).group(1) + "-" + NAME_RE.match(p.name).group(2)
                  for p in raw_dir.glob("orders_*.csv") if NAME_RE.match(p.name))


def new_run_id(as_of, out_dir):
    """A run id whose log doesn't exist yet (two runs in the same second get different ids)."""
    t = dt.datetime.now()
    while True:
        run_id = "{}_asof-{}".format(t.strftime("%Y%m%d-%H%M%S"), as_of)
        if not (Path(out_dir) / "work" / "runs" / "{}.log".format(run_id)).exists():
            return run_id
        t += dt.timedelta(seconds=1)


def copy_step(name, raw_dir, incoming_dir, out_dir):
    """Returns (run_id, log) after a successful copy or skip."""
    m = NAME_RE.match(name)
    if not m:
        fail("{!r} is not a bare file name like orders_2026-01.csv.".format(name))
    src, dst = incoming_dir / name, raw_dir / name
    if not src.is_file():
        fail("{} not found in {}.".format(name, incoming_dir))
    month = "{}-{}".format(m.group(1), m.group(2))
    have = raw_months(raw_dir)
    if not have:
        fail("no order files in {}.".format(raw_dir))

    if dst.exists():
        as_of = have[-1]
        run_id = new_run_id(as_of, out_dir)
        log = RunLog(out_dir, run_id, "workflow")
        log("Start /plan-quarter {}".format(name))
        if sha256(dst) != sha256(src):
            fail("data/raw/{} already exists and differs from data/incoming/{}. data/raw/ is never "
                 "overwritten; resolve this by hand.".format(name, name), log)
        log("Copy: data/raw/{} already present and identical (sha256 {}), skipped".format(name, sha256(dst)[:16]))
        return run_id, log

    expected = next_month(have[-1])
    if month != expected:
        fail("copy months in order; the latest file in data/raw/ is orders_{}.csv, so the next expected "
             "is orders_{}.csv, not {}.".format(have[-1], expected, name))
    run_id = new_run_id(month, out_dir)
    log = RunLog(out_dir, run_id, "workflow")
    log("Start /plan-quarter {}".format(name))
    shutil.copyfile(src, dst)
    if sha256(dst) != sha256(src):
        dst.unlink()
        fail("copy of {} does not match its source; copy removed.".format(name), log)
    log("Copy: data/incoming/{} -> data/raw/{} unchanged (sha256 {})".format(name, name, sha256(dst)[:16]))
    return run_id, log


def run_steps(run_id, log, raw_dir, out_dir):
    py = sys.executable
    db = Path(out_dir) / "output" / "planner.db"
    steps = [
        ("clean", [py, str(REPO_ROOT / "scripts/clean.py"), "--raw-dir", str(raw_dir), "--out-dir", str(out_dir),
                   "--run-id", run_id]),
        ("forecast", [py, str(REPO_ROOT / "scripts/forecast.py"), "--raw-dir", str(raw_dir), "--out-dir",
                      str(out_dir), "--run-id", run_id]),
        ("plan", [py, str(REPO_ROOT / "scripts/plan.py"), "--raw-dir", str(raw_dir), "--out-dir", str(out_dir),
                  "--run-id", run_id]),
        ("check", [py, str(REPO_ROOT / "checks/check_plan.py"), "--db", str(db), "--run-id", run_id]),
    ]
    for name, cmd in steps:
        log("Step {}: start".format(name))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if name == "check":
            clog = RunLog(out_dir, run_id, "check")
            for line in r.stdout.splitlines():
                if line.strip():
                    clog(line)
        if r.returncode != 0:
            err = (r.stderr.strip() or r.stdout.strip()).splitlines()[-5:]
            fail("step '{}' failed (exit {}):\n  {}".format(name, r.returncode, "\n  ".join(err)), log)
        log("Step {}: OK".format(name))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file", nargs="?", help="order file name in data/incoming/, e.g. orders_2026-01.csv")
    ap.add_argument("--rerun", metavar="RUN_ID", help="rerun the steps for an existing run (fix round)")
    ap.add_argument("--round", type=int, default=0, help="fix round number, for the log")
    ap.add_argument("--raw-dir", type=Path, default=REPO_ROOT / "data" / "raw")
    ap.add_argument("--incoming-dir", type=Path, default=REPO_ROOT / "data" / "incoming")
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT)
    args = ap.parse_args()

    if bool(args.file) == bool(args.rerun):
        fail("give either an order file name or --rerun RUN_ID.")
    if args.rerun:
        if not RUN_RE.match(args.rerun):
            fail("{!r} is not a run id like 20261130-101315_asof-2026-01.".format(args.rerun))
        run_id = args.rerun
        if not (Path(args.out_dir) / "work" / "runs" / "{}.log".format(run_id)).exists():
            fail("no run log for {}.".format(run_id))
        log = RunLog(args.out_dir, run_id, "workflow")
        log("Fix round {}: rerunning all steps under the same run id".format(args.round))
    else:
        run_id, log = copy_step(args.file, args.raw_dir, args.incoming_dir, args.out_dir)

    run_steps(run_id, log, args.raw_dir, args.out_dir)
    log("Pipeline finished; all checks passed. Next: reviewer")
    print("Pipeline OK. Run log: {}".format(log.path))
    print("RUN_ID={}".format(run_id))


if __name__ == "__main__":
    main()
