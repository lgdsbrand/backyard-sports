"""Canonical team name normalization across football-data.co.uk and ESPN."""

import re
import unicodedata
from difflib import get_close_matches

ALIASES = {
    # England
    "man united": "Manchester United",
    "man utd": "Manchester United",
    "manchester utd": "Manchester United",
    "man city": "Manchester City",
    "nott'm forest": "Nottingham Forest",
    "nottm forest": "Nottingham Forest",
    "nottingham": "Nottingham Forest",
    "wolves": "Wolverhampton Wanderers",
    "wolverhampton": "Wolverhampton Wanderers",
    "spurs": "Tottenham Hotspur",
    "tottenham": "Tottenham Hotspur",
    "newcastle": "Newcastle United",
    "west ham": "West Ham United",
    "brighton": "Brighton & Hove Albion",
    "brighton and hove albion": "Brighton & Hove Albion",
    "leicester": "Leicester City",
    "ipswich": "Ipswich Town",
    "leeds": "Leeds United",
    "luton": "Luton Town",
    "sheffield united": "Sheffield United",
    "sheffield utd": "Sheffield United",
    "afc bournemouth": "Bournemouth",
    "burnley fc": "Burnley",
    "sunderland afc": "Sunderland",
    # Spain
    "ath madrid": "Atletico Madrid",
    "atletico de madrid": "Atletico Madrid",
    "ath bilbao": "Athletic Club",
    "athletic bilbao": "Athletic Club",
    "betis": "Real Betis",
    "sociedad": "Real Sociedad",
    "espanol": "Espanyol",
    "rcd espanyol": "Espanyol",
    "celta": "Celta Vigo",
    "vallecano": "Rayo Vallecano",
    "alaves": "Alaves",
    "deportivo alaves": "Alaves",
    "cadiz": "Cadiz",
    "real valladolid": "Valladolid",
    "real oviedo": "Oviedo",
    "elche cf": "Elche",
    "levante ud": "Levante",
    # Italy
    "inter": "Inter Milan",
    "internazionale": "Inter Milan",
    "fc internazionale milano": "Inter Milan",
    "milan": "AC Milan",
    "roma": "AS Roma",
    "verona": "Hellas Verona",
    "parma calcio": "Parma",
    "como 1907": "Como",
    "pisa sc": "Pisa",
    "sassuolo": "Sassuolo",
    "cremonese": "Cremonese",
    # Germany
    "bayern munich": "Bayern Munich",
    "fc bayern munchen": "Bayern Munich",
    "bayern munchen": "Bayern Munich",
    "dortmund": "Borussia Dortmund",
    "m'gladbach": "Borussia Monchengladbach",
    "monchengladbach": "Borussia Monchengladbach",
    "borussia m'gladbach": "Borussia Monchengladbach",
    "leverkusen": "Bayer Leverkusen",
    "ein frankfurt": "Eintracht Frankfurt",
    "frankfurt": "Eintracht Frankfurt",
    "rb leipzig": "RB Leipzig",
    "leipzig": "RB Leipzig",
    "mainz": "Mainz 05",
    "fsv mainz 05": "Mainz 05",
    "stuttgart": "VfB Stuttgart",
    "wolfsburg": "VfL Wolfsburg",
    "bochum": "VfL Bochum",
    "freiburg": "SC Freiburg",
    "augsburg": "FC Augsburg",
    "heidenheim": "FC Heidenheim",
    "1. fc heidenheim": "FC Heidenheim",
    "1. fc heidenheim 1846": "FC Heidenheim",
    "fc cologne": "FC Koln",
    "cologne": "FC Koln",
    "fc koln": "FC Koln",
    "1. fc koln": "FC Koln",
    "st pauli": "St. Pauli",
    "fc st. pauli": "St. Pauli",
    "holstein kiel": "Holstein Kiel",
    "hamburg": "Hamburg SV",
    "hamburger sv": "Hamburg SV",
    "hamburg sv": "Hamburg SV",
    "schalke": "Schalke 04",
    "fc schalke 04": "Schalke 04",
    "union berlin": "Union Berlin",
    "1. fc union berlin": "Union Berlin",
    "werder bremen": "Werder Bremen",
    "hoffenheim": "TSG Hoffenheim",
    "tsg 1899 hoffenheim": "TSG Hoffenheim",
    "darmstadt": "Darmstadt 98",
    # France
    "paris sg": "Paris Saint-Germain",
    "psg": "Paris Saint-Germain",
    "paris saint germain": "Paris Saint-Germain",
    "marseille": "Marseille",
    "olympique marseille": "Marseille",
    "olympique de marseille": "Marseille",
    "lyon": "Lyon",
    "olympique lyonnais": "Lyon",
    "monaco": "AS Monaco",
    "lille": "Lille",
    "losc lille": "Lille",
    "nice": "OGC Nice",
    "rennes": "Stade Rennais",
    "stade rennais": "Stade Rennais",
    "lens": "RC Lens",
    "rc lens": "RC Lens",
    "strasbourg": "Strasbourg",
    "rc strasbourg": "Strasbourg",
    "reims": "Stade de Reims",
    "brest": "Stade Brestois",
    "stade brestois 29": "Stade Brestois",
    "auxerre": "AJ Auxerre",
    "aj auxerre": "AJ Auxerre",
    "le havre": "Le Havre",
    "le havre ac": "Le Havre",
    "st etienne": "Saint-Etienne",
    "as saint-etienne": "Saint-Etienne",
    "saint etienne": "Saint-Etienne",
    "angers": "Angers SCO",
    "angers sco": "Angers SCO",
    "nantes": "FC Nantes",
    "toulouse": "Toulouse",
    "toulouse fc": "Toulouse",
    "montpellier": "Montpellier",
    "lorient": "FC Lorient",
    "fc lorient": "FC Lorient",
    "metz": "FC Metz",
    "fc metz": "FC Metz",
    "clermont": "Clermont Foot",
    "paris fc": "Paris FC",
    # UCL notable clubs outside top 5
    "sporting": "Sporting CP",
    "sporting lisbon": "Sporting CP",
    "psv": "PSV Eindhoven",
    "feyenoord": "Feyenoord",
    "ajax": "Ajax Amsterdam",
    "benfica": "Benfica",
    "sl benfica": "Benfica",
    "porto": "FC Porto",
    "club brugge": "Club Brugge",
    "celtic": "Celtic",
    "rangers": "Rangers",
    "galatasaray": "Galatasaray",
    "fenerbahce": "Fenerbahce",
    "shakhtar": "Shakhtar Donetsk",
    "rb salzburg": "Red Bull Salzburg",
    "salzburg": "Red Bull Salzburg",
    "sparta prague": "Sparta Prague",
    "slavia prague": "Slavia Prague",
    "dinamo zagreb": "Dinamo Zagreb",
    "red star belgrade": "Red Star Belgrade",
    "crvena zvezda": "Red Star Belgrade",
    "young boys": "Young Boys",
    "sturm graz": "Sturm Graz",
    "slovan bratislava": "Slovan Bratislava",
    "olympiacos": "Olympiacos",
    "bodo/glimt": "Bodo/Glimt",
}


def strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )


def normalize_team_name(name: str) -> str:
    if not name or not isinstance(name, str):
        return ""
    cleaned = strip_accents(name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    key = cleaned.lower()
    if key in ALIASES:
        return ALIASES[key]
    stripped = re.sub(r"^(fc |cf |sc |ac |as |ss |ud |rcd |cd |ca |sv |vfl |vfb |tsg |1\. fc |rb |ogc |aj |rc |us |sd |afc )", "", key)
    stripped = re.sub(r"( fc| cf| sc| ac| bc| sv| 04| 05| 98| 1899| 1907| 1846)$", "", stripped).strip()
    if stripped in ALIASES:
        return ALIASES[stripped]
    return cleaned


def fuzzy_match_team(name: str, known_teams: list[str]) -> str:
    norm = normalize_team_name(name)
    if norm in known_teams:
        return norm
    lower_map = {t.lower(): t for t in known_teams}
    if norm.lower() in lower_map:
        return lower_map[norm.lower()]
    matches = get_close_matches(norm.lower(), list(lower_map.keys()), n=1, cutoff=0.78)
    if matches:
        return lower_map[matches[0]]
    return norm
