"""Configuration for FootyApp (Champions League + Top 5 Leagues) Prediction & Trend Engine."""

import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT_DIR / "data" / "soccer"
CACHE_DIR = DATA_DIR / "cache"
SNAPSHOT_PATH = DATA_DIR / "snapshot.json"
WEB_SNAPSHOT_PATH = ROOT_DIR / "web" / "public" / "data" / "soccer" / "snapshot.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)
WEB_SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT_DIR / ".env")

SEASONS = ["2324", "2425", "2526", "2627"]
CURRENT_SEASON = "2627"

LEAGUES = {
    "UCL": {
        "name": "Champions League",
        "short": "UCL",
        "country": "Europe",
        "fd_code": None,
        "espn_code": "uefa.champions",
        "odds_sport": "soccer_uefa_champs_league",
        "total_games": 8,
        "ucl_spots": 8,
        "uel_spots": 24,
        "rel_start": 25,
        "accent": "#4da6ff",
    },
    "UEL": {
        "name": "Europa League",
        "short": "UEL",
        "country": "Europe",
        "fd_code": None,
        "espn_code": "uefa.europa",
        "odds_sport": "soccer_uefa_europa_league",
        "total_games": 8,
        "ucl_spots": 8,
        "uel_spots": 24,
        "rel_start": 25,
        "accent": "#fb923c",
    },
    "EPL": {
        "name": "Premier League",
        "short": "EPL",
        "country": "England",
        "fd_code": "E0",
        "espn_code": "eng.1",
        "odds_sport": "soccer_epl",
        "total_games": 38,
        "ucl_spots": 4,
        "uel_spots": 5,
        "rel_start": 18,
        "accent": "#00d084",
    },
    "LALIGA": {
        "name": "La Liga",
        "short": "La Liga",
        "country": "Spain",
        "fd_code": "SP1",
        "espn_code": "esp.1",
        "odds_sport": "soccer_spain_la_liga",
        "total_games": 38,
        "ucl_spots": 4,
        "uel_spots": 6,
        "rel_start": 18,
        "accent": "#f5a623",
    },
    "SERIEA": {
        "name": "Serie A",
        "short": "Serie A",
        "country": "Italy",
        "fd_code": "I1",
        "espn_code": "ita.1",
        "odds_sport": "soccer_italy_serie_a",
        "total_games": 38,
        "ucl_spots": 4,
        "uel_spots": 6,
        "rel_start": 18,
        "accent": "#38bdf8",
    },
    "BUNDESLIGA": {
        "name": "Bundesliga",
        "short": "Bundesliga",
        "country": "Germany",
        "fd_code": "D1",
        "espn_code": "ger.1",
        "odds_sport": "soccer_germany_bundesliga",
        "total_games": 34,
        "ucl_spots": 4,
        "uel_spots": 6,
        "rel_start": 16,
        "accent": "#ff4757",
    },
    "LIGUE1": {
        "name": "Ligue 1",
        "short": "Ligue 1",
        "country": "France",
        "fd_code": "F1",
        "espn_code": "fra.1",
        "odds_sport": "soccer_france_ligue_one",
        "total_games": 34,
        "ucl_spots": 3,
        "uel_spots": 5,
        "rel_start": 16,
        "accent": "#a78bfa",
    },
}


def get_optional_odds_api_key() -> str:
    return os.getenv("THE_ODDS_API_KEY", "").strip()
