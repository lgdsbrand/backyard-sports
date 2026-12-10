"""CLI entrypoint for refreshing FootyApp's 4-season predictions, backtests, standings & lineups."""

import argparse
import warnings

warnings.filterwarnings("ignore", category=UserWarning)

from .pipeline import run_euro_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FootyApp ML pipeline and update data/snapshot.json")
    parser.add_argument("--force", action="store_true", help="Force fresh HTTP fetches bypassing local cache")
    args = parser.parse_args()
    run_euro_pipeline(force_refresh=args.force)


if __name__ == "__main__":
    main()
