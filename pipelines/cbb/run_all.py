#!/usr/bin/env python3
"""Run the complete Backyard Sports CBB pipeline (fetch -> features -> backtest/train -> predict)."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_step(script: str, extra: list[str] | None = None) -> None:
    cmd = [sys.executable, "-u", str(HERE / script)] + (extra or [])
    print(f"\n>>> Running {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run full or daily CBB analytics pipeline.")
    parser.add_argument("--daily", action="store_true", help="Refresh 2027 current season & predictions only (reuses trained models if present).")
    parser.add_argument("--skip-fetch", action="store_true", help="Skip API fetching and use cached JSON.")
    args = parser.parse_args()

    if not args.skip_fetch:
        run_step("fetch_cbb_data.py", ["--daily"] if args.daily else [])

    models_pkl = HERE / "artifacts" / "cbb_models.pkl"
    if not args.daily or not models_pkl.exists():
        run_step("features_cbb.py")
        run_step("backtest_and_train_cbb.py")

    run_step("predict_cbb.py")


if __name__ == "__main__":
    main()
