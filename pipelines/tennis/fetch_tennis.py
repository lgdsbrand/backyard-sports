"""Download TennisMyLife season CSVs (ATP tour, ATP Challenger, WTA) into pipelines/tennis/cache/.

Raw CSVs are NOT committed (TennisMyLife terms: no redistribution of raw files; non-commercial
use unless written permission is granted). GitHub Actions re-downloads them each run.

Usage: python fetch_tennis.py [--from-year 2010] [--refresh-current]
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

import requests

BASE = "https://stats.tennismylife.org/data"
CACHE = Path(__file__).parent / "cache"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def season_files(year: int) -> list[tuple[str, str]]:
    """(tour label, filename) pairs for a season."""
    out = [("atp", f"{year}.csv"), ("chall", f"{year}_challenger.csv")]
    if year >= 1990:
        out.append(("wta", f"{year}_wta.csv"))
    return out


def download(name: str, force: bool) -> Path | None:
    dest = CACHE / name
    if dest.exists() and not force:
        return dest
    url = f"{BASE}/{name}"
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            if r.status_code == 200 and len(r.content) > 1000:
                dest.write_bytes(r.content)
                return dest
            if r.status_code == 404:
                return None
        except requests.RequestException:
            pass
        time.sleep(2 * (attempt + 1))
    print(f"  ! failed {name}", file=sys.stderr)
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-year", type=int, default=2010)
    ap.add_argument("--refresh-current", action="store_true", help="re-download current + previous season")
    args = ap.parse_args()

    CACHE.mkdir(parents=True, exist_ok=True)
    this_year = dt.date.today().year
    n = 0
    for year in range(args.from_year, this_year + 1):
        force = args.refresh_current and year >= this_year - 1
        for _, fname in season_files(year):
            if download(fname, force):
                n += 1
            time.sleep(0.25)
    # ongoing-tournament files (today's in-progress draws) are always refreshed
    for fname in ("ongoing_tourneys.csv", "ch_ongoing_tourney.csv", "wta_ongoing_tourneys.csv"):
        download(fname, True)
    print(f"tennis cache ready: {n} season files in {CACHE}")


if __name__ == "__main__":
    main()
