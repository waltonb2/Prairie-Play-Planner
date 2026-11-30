"""Append lines to a run log, e.g. the reviewer's verdict or a fix-round note.

  python3 scripts/log_step.py --run-id RUN_ID --step review < verdict.txt
  python3 scripts/log_step.py --run-id RUN_ID --step workflow "Awaiting user approval"
"""

import argparse
import re
import sys
from pathlib import Path

from pipeline_common import REPO_ROOT, RunLog


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--step", required=True, choices=["workflow", "review", "fix"])
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT)
    ap.add_argument("message", nargs="?", help="text to log (default: read from stdin)")
    args = ap.parse_args()
    if not re.fullmatch(r"\d{8}-\d{6}_asof-\d{4}-\d{2}", args.run_id):
        sys.exit("ERROR: {!r} is not a run id.".format(args.run_id))
    if not (args.out_dir / "work" / "runs" / "{}.log".format(args.run_id)).exists():
        sys.exit("ERROR: no run log for {}.".format(args.run_id))
    text = args.message if args.message is not None else sys.stdin.read()
    RunLog(args.out_dir, args.run_id, args.step)(text.rstrip("\n"))


if __name__ == "__main__":
    main()
