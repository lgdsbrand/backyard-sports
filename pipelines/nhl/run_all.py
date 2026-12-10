"""
End-to-end NHLML orchestrator:
  1. Fetch fresh MoneyPuck & NHL API datasets
  2. Build 56-feature matchup matrix including 2-season individual starting goalies
  3. Run 5-year strict walk-forward backtest, stat rankings, category ablation & selection
  4. Train final production ensemble and export live predictions + power rankings JSONs
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Ensure pipeline directory is on sys.path
PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from backtest_and_select import run_feature_selection_and_analysis
from features import build_matchup_dataset
from fetch_data import fetch_all
from player_props import generate_player_props
from predict_today import generate_live_predictions_and_rankings


def main() -> None:
    parser = argparse.ArgumentParser(description="Run full NHLML pipeline.")
    parser.add_argument("--force-fetch", action="store_true", help="Force re-download of all cached raw data.")
    parser.add_argument("--skip-fetch", action="store_true", help="Skip network fetch and use cached data/raw files.")
    args = parser.parse_args()

    t0 = time.time()
    if not args.skip_fetch:
        fetch_all(force=args.force_fetch)

    df, live_context = build_matchup_dataset()
    analysis_out = run_feature_selection_and_analysis(df)
    generate_live_predictions_and_rankings(df, live_context, analysis_out)
    generate_player_props(force_fetch=args.force_fetch)

    elapsed = time.time() - t0
    print(f"\n=== NHLML full pipeline completed cleanly in {elapsed:.1f}s ===")


if __name__ == "__main__":
    main()
