"""Live outdoor matchday weather fetcher (Open-Meteo) for European Soccer fixtures."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any
import requests

# Built-in coordinates for major European clubs across EPL, La Liga, Serie A, Bundesliga, Ligue 1, UCL & UEL
TEAM_COORDS: dict[str, tuple[float, float, str]] = {
    # England
    "Arsenal": (51.555, -0.108, "London"),
    "Aston Villa": (52.509, -1.885, "Birmingham"),
    "Bournemouth": (50.735, -1.838, "Bournemouth"),
    "Brentford": (51.491, -0.289, "London"),
    "Brighton & Hove Albion": (50.862, -0.084, "Brighton"),
    "Burnley": (53.789, -2.230, "Burnley"),
    "Chelsea": (51.482, -0.191, "London"),
    "Coventry City": (52.448, -1.496, "Coventry"),
    "Crystal Palace": (51.398, -0.085, "London"),
    "Everton": (53.439, -2.966, "Liverpool"),
    "Fulham": (51.475, -0.222, "London"),
    "Hull City": (53.746, -0.368, "Hull"),
    "Ipswich Town": (52.055, 1.145, "Ipswich"),
    "Leeds United": (53.778, -1.572, "Leeds"),
    "Leicester City": (52.620, -1.142, "Leicester"),
    "Liverpool": (53.431, -2.961, "Liverpool"),
    "Manchester City": (53.483, -2.200, "Manchester"),
    "Manchester United": (53.463, -2.291, "Manchester"),
    "Newcastle United": (54.976, -1.622, "Newcastle"),
    "Nottingham Forest": (52.940, -1.133, "Nottingham"),
    "Southampton": (50.906, -1.391, "Southampton"),
    "Sunderland": (54.914, -1.388, "Sunderland"),
    "Tottenham Hotspur": (51.604, -0.066, "London"),
    "West Ham United": (51.539, -0.017, "London"),
    "Wolverhampton Wanderers": (52.590, -2.130, "Wolverhampton"),
    # Spain
    "Alaves": (42.837, -2.688, "Vitoria-Gasteiz"),
    "Athletic Bilbao": (43.264, -2.949, "Bilbao"),
    "Atletico Madrid": (40.436, -3.599, "Madrid"),
    "Barcelona": (41.381, 2.123, "Barcelona"),
    "Celta Vigo": (42.212, -8.740, "Vigo"),
    "Deportivo": (43.369, -8.418, "A Coruna"),
    "Elche": (38.267, -0.663, "Elche"),
    "Espanyol": (41.348, 2.075, "Barcelona"),
    "Getafe": (40.326, -3.715, "Madrid"),
    "Girona": (41.961, 2.828, "Girona"),
    "Las Palmas": (28.100, -15.457, "Las Palmas"),
    "Leganes": (40.340, -3.760, "Madrid"),
    "Levante": (39.495, -0.364, "Valencia"),
    "Malaga": (36.734, -4.426, "Malaga"),
    "Mallorca": (39.590, 2.630, "Palma"),
    "Osasuna": (42.797, -1.637, "Pamplona"),
    "Rayo Vallecano": (40.392, -3.659, "Madrid"),
    "Real Betis": (37.357, -5.982, "Seville"),
    "Real Madrid": (40.453, -3.688, "Madrid"),
    "Real Sociedad": (43.301, -1.974, "San Sebastian"),
    "Real Valladolid": (41.644, -4.761, "Valladolid"),
    "Sevilla": (37.384, -5.971, "Seville"),
    "Valencia": (39.475, -0.358, "Valencia"),
    "Villarreal": (39.944, -0.104, "Villarreal"),
    # Germany
    "Bayer Leverkusen": (51.038, 7.002, "Leverkusen"),
    "Bayern Munich": (48.219, 11.625, "Munich"),
    "Borussia Dortmund": (51.493, 7.452, "Dortmund"),
    "Borussia Monchengladbach": (51.175, 6.386, "Monchengladbach"),
    "Eintracht Frankfurt": (50.069, 8.645, "Frankfurt"),
    "FC Augsburg": (48.323, 10.886, "Augsburg"),
    "FC Heidenheim": (48.669, 10.139, "Heidenheim"),
    "FC Koln": (50.934, 6.875, "Cologne"),
    "FC St. Pauli": (53.555, 9.968, "Hamburg"),
    "Hamburg SV": (53.587, 9.899, "Hamburg"),
    "Holstein Kiel": (54.349, 10.124, "Kiel"),
    "Mainz 05": (49.984, 8.224, "Mainz"),
    "RB Leipzig": (51.346, 12.348, "Leipzig"),
    "SC Freiburg": (48.021, 7.830, "Freiburg"),
    "SC Paderborn 07": (51.731, 8.711, "Paderborn"),
    "SV Elversberg": (49.317, 7.122, "Spiesen-Elversberg"),
    "Schalke 04": (51.555, 7.068, "Gelsenkirchen"),
    "TSG Hoffenheim": (49.238, 8.888, "Sinsheim"),
    "Union Berlin": (52.457, 13.568, "Berlin"),
    "VfB Stuttgart": (48.792, 9.232, "Stuttgart"),
    "VfL Bochum": (51.490, 7.237, "Bochum"),
    "VfL Wolfsburg": (52.432, 10.804, "Wolfsburg"),
    "Werder Bremen": (53.066, 8.838, "Bremen"),
    # Italy
    "AC Milan": (45.478, 9.124, "Milan"),
    "AS Roma": (41.934, 12.455, "Rome"),
    "Atalanta": (45.709, 9.681, "Bergamo"),
    "Bologna": (44.492, 11.310, "Bologna"),
    "Cagliari": (39.200, 9.137, "Cagliari"),
    "Como": (45.814, 9.072, "Como"),
    "Empoli": (43.727, 10.955, "Empoli"),
    "Fiorentina": (43.781, 11.282, "Florence"),
    "Genoa": (44.416, 8.953, "Genoa"),
    "Hellas Verona": (45.435, 10.969, "Verona"),
    "Inter Milan": (45.478, 9.124, "Milan"),
    "Juventus": (45.110, 7.641, "Turin"),
    "Lazio": (41.934, 12.455, "Rome"),
    "Lecce": (40.365, 18.209, "Lecce"),
    "Monza": (45.583, 9.308, "Monza"),
    "Napoli": (40.828, 14.193, "Naples"),
    "Parma": (44.795, 10.338, "Parma"),
    "Torino": (45.042, 7.650, "Turin"),
    "Udinese": (46.082, 13.200, "Udine"),
    "Venezia": (45.428, 12.364, "Venice"),
    # France
    "AJ Auxerre": (47.787, 3.589, "Auxerre"),
    "AS Monaco": (43.728, 7.416, "Monaco"),
    "Angers": (47.460, -0.531, "Angers"),
    "Brest": (48.403, -4.462, "Brest"),
    "Le Havre": (49.499, 0.169, "Le Havre"),
    "Lens": (50.433, 2.815, "Lens"),
    "Lille": (50.612, 3.130, "Lille"),
    "Lyon": (45.765, 4.982, "Lyon"),
    "Marseille": (43.270, 5.396, "Marseille"),
    "Montpellier": (43.622, 3.812, "Montpellier"),
    "Nantes": (47.256, -1.525, "Nantes"),
    "Nice": (43.705, 7.193, "Nice"),
    "Paris Saint-Germain": (48.841, 2.253, "Paris"),
    "Reims": (49.247, 4.025, "Reims"),
    "Rennes": (48.107, -1.713, "Rennes"),
    "Saint-Etienne": (45.461, 4.390, "Saint-Etienne"),
    "Strasbourg": (48.560, 7.755, "Strasbourg"),
    "Toulouse": (43.583, 1.434, "Toulouse"),
    # European UCL / UEL regulars
    "Ajax": (52.314, 4.942, "Amsterdam"),
    "Anderlecht": (50.834, 4.298, "Brussels"),
    "AZ Alkmaar": (52.613, 4.742, "Alkmaar"),
    "Benfica": (38.753, -9.185, "Lisbon"),
    "Bodo/Glimt": (67.276, 14.407, "Bodo"),
    "Celtic": (55.850, -4.206, "Glasgow"),
    "Club Brugge": (51.193, 3.181, "Bruges"),
    "Dinamo Zagreb": (45.819, 16.018, "Zagreb"),
    "FC Copenhagen": (55.703, 12.572, "Copenhagen"),
    "FC Porto": (41.162, -8.584, "Porto"),
    "Fenerbahce": (40.988, 29.037, "Istanbul"),
    "Feyenoord": (51.894, 4.523, "Rotterdam"),
    "Galatasaray": (41.103, 28.991, "Istanbul"),
    "Olympiacos": (37.946, 23.664, "Athens"),
    "PAOK": (40.614, 22.972, "Thessaloniki"),
    "PSV Eindhoven": (51.442, 5.467, "Eindhoven"),
    "Rangers": (55.853, -4.309, "Glasgow"),
    "Red Bull Salzburg": (47.816, 12.998, "Salzburg"),
    "Slavia Prague": (50.068, 14.472, "Prague"),
    "Sparta Prague": (50.100, 14.416, "Prague"),
    "Sporting CP": (38.761, -9.161, "Lisbon"),
    "Sporting Lisbon": (38.761, -9.161, "Lisbon"),
    "Sturm Graz": (47.046, 15.455, "Graz"),
    "Twente": (52.237, 6.837, "Enschede"),
    "Young Boys": (46.963, 7.465, "Bern"),
}

_GEO_CACHE: dict[str, tuple[float, float, str] | None] = {}


def _wmo_condition(code: int, wind_mph: float, precip_mm: float) -> str:
    if code in (95, 96, 99):
        return "Thunderstorm"
    if code in (71, 73, 75, 77, 85, 86):
        return "Snow"
    if code in (65, 82) or precip_mm >= 3.5:
        return "Heavy Rain"
    if code in (51, 53, 55, 61, 63, 80, 81) or precip_mm >= 0.4:
        return "Rain" if wind_mph < 16 else "Rain & Wind"
    if wind_mph >= 18:
        return "Windy"
    if code in (45, 48):
        return "Fog"
    if code in (1, 2, 3):
        return "Partly Cloudy" if code < 3 else "Overcast"
    return "Clear"


def _resolve_coords(
    home_team: str,
    venue: str,
    venue_city: str,
    session: requests.Session,
) -> tuple[float, float, str] | None:
    if home_team in TEAM_COORDS:
        return TEAM_COORDS[home_team]
    for key, coords in TEAM_COORDS.items():
        if key.lower() in home_team.lower() or home_team.lower() in key.lower():
            return coords

    query = (venue_city or home_team or venue or "").strip()
    if not query:
        return None
    if query in _GEO_CACHE:
        return _GEO_CACHE[query]

    try:
        r = session.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": query, "count": 1, "language": "en", "format": "json"},
            timeout=5,
        )
        if r.status_code == 200:
            results = r.json().get("results") or []
            if results:
                hit = results[0]
                out = (float(hit["latitude"]), float(hit["longitude"]), str(hit.get("name") or query))
                _GEO_CACHE[query] = out
                return out
    except Exception:
        pass
    _GEO_CACHE[query] = None
    return None


def fetch_weather_for_fixtures(fixtures: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """
    Fetch kickoff-hour outdoor weather via Open-Meteo for upcoming soccer fixtures
    within the next 14 days. Returns event_id -> weather dict.
    """
    now_utc = datetime.now(timezone.utc)
    max_utc = now_utc + timedelta(days=14)
    session = requests.Session()
    session.headers.update({"User-Agent": "BackyardSportsBot/1.0"})

    # Deduplicate by (lat_round, lon_round, date_str) to minimize API calls
    target_meta: list[tuple[str, float, float, str, str, int]] = []
    coord_jobs: dict[tuple[float, float, str], tuple[float, float, str]] = {}

    for fx in fixtures:
        ko_raw = fx.get("kickoff") or ""
        try:
            ko_dt = datetime.fromisoformat(ko_raw.replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:
            continue
        if ko_dt < now_utc - timedelta(hours=3) or ko_dt > max_utc:
            continue

        coords = _resolve_coords(
            fx.get("home_team", ""),
            fx.get("venue", ""),
            fx.get("venue_city", ""),
            session,
        )
        if not coords:
            continue
        lat, lon, city = coords
        dstr = ko_dt.strftime("%Y-%m-%d")
        key = (round(lat, 2), round(lon, 2), dstr)
        coord_jobs[key] = (lat, lon, dstr)
        target_meta.append((str(fx["event_id"]), key[0], key[1], city, dstr, ko_dt.hour))

    hourly_by_key: dict[tuple[float, float, str], dict[str, Any]] = {}

    def _fetch_one(item: tuple[tuple[float, float, str], tuple[float, float, str]]):
        key, (lat, lon, dstr) = item
        try:
            r = session.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "hourly": "temperature_2m,precipitation,precipitation_probability,weather_code,wind_speed_10m,wind_gusts_10m",
                    "temperature_unit": "fahrenheit",
                    "wind_speed_unit": "mph",
                    "timezone": "UTC",
                    "start_date": dstr,
                    "end_date": dstr,
                },
                timeout=8,
            )
            if r.status_code == 200:
                return key, r.json().get("hourly") or {}
        except Exception:
            pass
        return key, {}

    with ThreadPoolExecutor(max_workers=8) as pool:
        for key, hourly in pool.map(_fetch_one, list(coord_jobs.items())):
            if hourly:
                hourly_by_key[key] = hourly

    out: dict[str, dict[str, Any]] = {}
    for eid, lat_r, lon_r, city, dstr, hour_idx in target_meta:
        hourly = hourly_by_key.get((lat_r, lon_r, dstr))
        if not hourly:
            continue
        temps = hourly.get("temperature_2m") or []
        precips = hourly.get("precipitation") or []
        pprobs = hourly.get("precipitation_probability") or []
        codes = hourly.get("weather_code") or []
        winds = hourly.get("wind_speed_10m") or []
        gusts = hourly.get("wind_gusts_10m") or []
        if hour_idx >= len(temps):
            continue

        temp_f = round(float(temps[hour_idx]))
        precip_mm = round(float(precips[hour_idx] or 0.0), 1)
        precip_prob = int(round(float(pprobs[hour_idx] or 0)))
        code = int(codes[hour_idx] or 0)
        wind_mph = round(float(winds[hour_idx] or 0.0))
        gusts_mph = round(float(gusts[hour_idx] or wind_mph))
        cond = _wmo_condition(code, wind_mph, precip_mm)

        is_snow = code in (71, 73, 75, 77, 85, 86)
        is_storm = code in (95, 96, 99)

        if is_storm or is_snow or wind_mph >= 20 or gusts_mph >= 30 or precip_mm >= 3.0 or temp_f <= 28:
            impact_level = "high"
            reasons = []
            if is_storm:
                reasons.append("thunderstorm risk")
            if is_snow:
                reasons.append("snow on the pitch")
            if wind_mph >= 20 or gusts_mph >= 30:
                reasons.append(f"{wind_mph} mph wind (gusts {gusts_mph} mph)")
            if precip_mm >= 3.0:
                reasons.append(f"heavy rain ({precip_mm} mm/h)")
            if temp_f <= 28:
                reasons.append(f"freezing {temp_f}°F")
            betting_lean = (
                f"Weather Caution ({', '.join(reasons)}) — consider staying away or leaning Under / physical direct play."
            )
        elif wind_mph >= 14 or gusts_mph >= 22 or precip_mm >= 0.6 or precip_prob >= 65 or temp_f <= 36:
            impact_level = "moderate"
            reasons = []
            if precip_mm >= 0.6 or precip_prob >= 65:
                reasons.append(f"wet pitch ({precip_prob}% rain)")
            if wind_mph >= 14:
                reasons.append(f"breezy {wind_mph} mph wind")
            elif gusts_mph >= 22:
                reasons.append(f"{gusts_mph} mph wind gusts")
            if temp_f <= 36:
                reasons.append(f"cold {temp_f}°F")
            betting_lean = (
                f"Mild Weather Factor ({', '.join(reasons)}) — slight lean toward Under / set-piece & physical play."
            )
        else:
            impact_level = "none"
            betting_lean = f"Clean outdoor conditions ({temp_f}°F, {wind_mph} mph wind) — no weather downgrade."

        out[eid] = {
            "city": city,
            "temp_f": temp_f,
            "wind_mph": wind_mph,
            "gusts_mph": gusts_mph,
            "precip_mm": precip_mm,
            "precip_prob": precip_prob,
            "condition": cond,
            "impact_level": impact_level,
            "betting_lean": betting_lean,
        }

    return out
