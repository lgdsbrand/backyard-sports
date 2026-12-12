"""Orchestrate TennisMyLife cache refresh + production tennis predictions.

Usage:
  python run_all_tennis.py [--skip-fetch] [--from-year 2010] [--refresh-current]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import fetch_tennis  # noqa: E402
import predict_tennis  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-fetch", action="store_true", help="skip downloading TennisMyLife CSVs")
    ap.add_argument("--from-year", type=int, default=2010)
    ap.add_argument("--refresh-current", action="store_true", help="re-download current + previous season")
    args = ap.parse_args()

    t0 = time.time()
    if not args.skip_fetch:
        fetch_args = ["--from-year", str(args.from_year)]
        if args.refresh_current:
            fetch_args.append("--refresh-current")
        sys.argv = ["fetch_tennis.py"] + fetch_args
        fetch_tennis.main()

    sys.argv = ["predict_tennis.py"]
    predict_tennis.main()
    print(f"All tennis pipeline steps complete in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
