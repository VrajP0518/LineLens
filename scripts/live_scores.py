"""Export compact live score data for the LineLens desktop widget.

This script uses real public/free data only. ESPN's public scoreboard endpoints
provide fast score/status rows for MLB/NFL. MLB Stats API remains the baseball
fallback and richer pitch-by-pitch source. Predictions are joined from existing
LineLens exports, so model data can stay daily/stable while scores refresh often.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:  # pragma: no cover - validation environments may vary.
    requests = None  # type: ignore[assignment]


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.shared.mlb_teams import mlb_team_abbreviation
from src.shared.timezones import safe_zone
from src.shared.version import APP_VERSION

LIVE_DIR = ROOT / "data" / "live"
LIVE_JSON = LIVE_DIR / "live_scores.json"
LIVE_JS = LIVE_DIR / "live_scores.js"
WIDGET_JSON = LIVE_DIR / "live_widget.json"
WIDGET_JS = LIVE_DIR / "live_widget.js"
PREDICTIONS_DIR = ROOT / "data" / "predictions"
RAW_MLB_DIR = ROOT / "data" / "raw" / "mlb"
RAW_SUMMARY_DIR = ROOT / "data" / "raw" / "live_summaries"
MLB_PREDICTIONS = PREDICTIONS_DIR / "mlb_predictions.json"
MLB_BACKTEST = PREDICTIONS_DIR / "mlb_backtest_predictions.json"
NFL_PREDICTIONS = PREDICTIONS_DIR / "nfl_predictions.json"
WNBA_PREDICTIONS = PREDICTIONS_DIR / "wnba_predictions.json"
MLB_SCHEDULE_URL = "https://statsapi.mlb.com/api/v1/schedule"
MLB_LIVE_URL = "https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live"
ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard"
FRESH_LOOKBACK_DAYS = 3
CACHE_LOOKBACK_DAYS = 120
ESPN_SUMMARY_URL = "https://site.web.api.espn.com/apis/site/v2/sports/{sport}/{league}/summary"
LOCAL_TZ = safe_zone("America/Toronto")

ESPN_SPORTS = {
    "MLB": {"sport": "baseball", "league": "mlb"},
    "NFL": {"sport": "football", "league": "nfl"},
    "SOCCER": {"sport": "soccer", "league": "fifa.world"},
    "NBA": {"sport": "basketball", "league": "nba"},
    "NHL": {"sport": "hockey", "league": "nhl"},
    "WNBA": {"sport": "basketball", "league": "wnba"},
}

RETRY_DELAYS_SECONDS = (0, 1, 3)


def request_json_with_retry(
    url: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: int,
    attempts: int = len(RETRY_DELAYS_SECONDS),
) -> dict[str, Any]:
    """Fetch a provider response with bounded retry and useful final errors."""
    if requests is None:
        raise RuntimeError("requests package missing")
    last_error: Exception | None = None
    for attempt in range(max(1, min(attempts, len(RETRY_DELAYS_SECONDS)))):
        if attempt:
            time.sleep(RETRY_DELAYS_SECONDS[attempt])
        try:
            response = requests.get(url, params=params or {}, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except Exception as error:  # noqa: BLE001 - provider failures are handled by callers.
            last_error = error
    raise RuntimeError(f"provider request failed after {attempt + 1} attempts: {last_error}") from last_error


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def today_iso() -> str:
    # Scoreboard dates must follow the app's display timezone. Using UTC here
    # moves the live window to tomorrow during the evening in North America.
    return datetime.now(LOCAL_TZ).date().isoformat()


def parse_iso_date(value: str | None) -> date:
    if not value:
        return datetime.now(LOCAL_TZ).date()
    return datetime.strptime(value[:10], "%Y-%m-%d").date()


def local_schedule_date(value: str | None) -> str | None:
    """Convert a timestamp to the Toronto calendar date; preserve date-only values."""
    if not value:
        return None
    raw = str(value).strip()
    if len(raw) == 10 and raw[4] == "-":
        return raw[:10]
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw[:10] if len(raw) >= 10 else None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(LOCAL_TZ).date().isoformat()


def date_range(start: date, end: date) -> list[date]:
    days = (end - start).days
    return [start + timedelta(days=offset) for offset in range(days + 1)]


def clean(value: Any) -> Any:
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


def write_json_and_js(payload: dict[str, Any], json_path: Path = LIVE_JSON, js_path: Path = LIVE_JS, variable: str = "__LIVE_SCORES__") -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    cleaned = clean(payload)
    json_path.write_text(json.dumps(cleaned, indent=2, allow_nan=False), encoding="utf-8")
    js_path.write_text(
        f"window.{variable} = "
        + json.dumps(cleaned, separators=(",", ":"), allow_nan=False)
        + ";\n",
        encoding="utf-8",
    )


def write_widget_payload(payload: dict[str, Any], json_path: Path = WIDGET_JSON, js_path: Path = WIDGET_JS, variable: str = "__LIVE_SCORES__") -> None:
    """Write a small near-term snapshot for instant PiP startup."""
    metadata = payload.get("metadata") or {}
    center = parse_iso_date(str(metadata.get("data_window", {}).get("center_date") or today_iso()))
    allowed_dates = {(center + timedelta(days=offset)).isoformat() for offset in (-1, 0, 1)}
    games = [
        game for game in payload.get("games", [])
        if not game.get("game_date") or str(game.get("game_date"))[:10] in allowed_dates
    ]
    widget_payload = {
        "metadata": {
            **metadata,
            "source": "LineLens live widget snapshot",
            "widget_snapshot": True,
            "row_count": len(games),
            "full_cache_path": "data/live/live_scores.json",
        },
        "games": games,
    }
    cleaned = clean(widget_payload)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(cleaned, indent=2, allow_nan=False), encoding="utf-8")
    js_path.write_text(
        f"window.{variable} = "
        + json.dumps(cleaned, separators=(",", ":"), allow_nan=False)
        + ";\n",
        encoding="utf-8",
    )


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def normalize_team(value: Any) -> str:
    return str(value or "UNK").strip().upper()


def team_code(team: dict[str, Any]) -> str:
    return mlb_team_abbreviation(team)


def pitcher_name(entry: dict[str, Any]) -> str | None:
    pitcher = entry.get("probablePitcher") or {}
    return pitcher.get("fullName") or pitcher.get("name")


def model_tier(probability: float | None, edge: float | None) -> str:
    score = probability if probability is not None else 0.5
    confidence = max(score, 1 - score)
    if confidence >= 0.65 or (edge is not None and abs(edge) >= 0.15):
        return "Hot Pick"
    if confidence >= 0.60 or (edge is not None and abs(edge) >= 0.10):
        return "Strong Edge"
    if confidence >= 0.55 or (edge is not None and abs(edge) >= 0.05):
        return "Model Lean"
    return "Normal"


def row_game_id(game: dict[str, Any]) -> str:
    return str(game.get("game_id") or game.get("gamePk") or game.get("id") or "")


def prediction_key(game: dict[str, Any]) -> str:
    game_id = row_game_id(game)
    if game_id:
        return f"id:{game_id}"
    return (
        f"fallback:{game.get('game_date')}:"
        f"{normalize_team(game.get('away'))}:{normalize_team(game.get('home'))}"
    )


def prediction_indexes() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    mlb_payload = load_json(MLB_PREDICTIONS)
    nfl_payload = load_json(NFL_PREDICTIONS)
    wnba_payload = load_json(WNBA_PREDICTIONS)
    mlb: dict[str, dict[str, Any]] = {}
    nfl: dict[str, dict[str, Any]] = {}
    wnba: dict[str, dict[str, Any]] = {}
    for game in mlb_payload.get("games", []):
        mlb[prediction_key(game)] = game
        mlb[
            f"fallback:{game.get('game_date')}:"
            f"{normalize_team(game.get('away'))}:{normalize_team(game.get('home'))}"
        ] = game
    for game in nfl_payload.get("games", []):
        nfl[prediction_key(game)] = game
        nfl[
            f"fallback:{game.get('season')}:{game.get('week')}:"
            f"{normalize_team(game.get('away'))}:{normalize_team(game.get('home'))}"
        ] = game
        nfl[
            f"fallback:{game.get('game_date')}:"
            f"{normalize_team(game.get('away'))}:{normalize_team(game.get('home'))}"
        ] = game
    for game in wnba_payload.get("games", []):
        wnba[prediction_key(game)] = game
        wnba[f"fallback:{game.get('game_date')}:{normalize_team(game.get('away'))}:{normalize_team(game.get('home'))}"] = game
    return mlb, nfl, wnba


def find_mlb_prediction(
    game_id: str,
    game_date: str | None,
    away: str,
    home: str,
    index: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    return index.get(f"id:{game_id}") or index.get(
        f"fallback:{game_date}:{normalize_team(away)}:{normalize_team(home)}"
    )


def no_model_payload(reason: str = "No LineLens prediction matched this game") -> dict[str, Any]:
    return {
        "prediction_available": False,
        "label": "No model pick",
        "prediction_status": "no_prediction",
        "source": reason,
    }


def model_payload(prediction: dict[str, Any] | None) -> dict[str, Any]:
    if not prediction or not prediction.get("model_pick"):
        return no_model_payload("Schedule-only row or no exported model prediction")
    home_probability = safe_float(prediction.get("home_win_probability") or prediction.get("model_home_win"))
    away_probability = safe_float(prediction.get("away_win_probability"))
    if away_probability is None and home_probability is not None:
        away_probability = 1 - home_probability
    edge = safe_float(prediction.get("edge"))
    if edge is None and home_probability is not None:
        edge = abs(home_probability - 0.5)
    confidence_score = safe_float(prediction.get("confidence_score"))
    if confidence_score is None:
        values = [value for value in [home_probability, away_probability] if value is not None]
        confidence_score = max(values) if values else None
    return clean(
        {
            "prediction_available": True,
            "pick": prediction.get("model_pick"),
            "home_win_probability": home_probability,
            "away_win_probability": away_probability,
            "edge": edge,
            "confidence": prediction.get("confidence"),
            "confidence_score": confidence_score,
            "confidence_label": model_tier(confidence_score, edge),
            "top_factor": prediction.get("top_factor_label")
            or (prediction.get("explanation") or {}).get("top_factors", [{}])[0].get("label"),
            "source": "LineLens prediction export",
            "prediction_status": "prediction_joined",
        }
    )


def nfl_model_payload(prediction: dict[str, Any] | None) -> dict[str, Any]:
    if not prediction or not prediction.get("model_pick"):
        return no_model_payload("No exported NFL model prediction matched this live row")
    probability = safe_float(prediction.get("home_cover_probability") or prediction.get("cover_probability"))
    edge = safe_float(prediction.get("edge"))
    pick = prediction.get("model_pick")
    return clean(
        {
            "prediction_available": bool(pick),
            "pick": pick,
            "home_win_probability": probability,
            "edge": edge,
            "confidence": prediction.get("confidence"),
            "confidence_label": model_tier(probability, edge),
            "source": "LineLens NFL prediction export",
            "prediction_status": "prediction_joined" if pick else "no_prediction",
            "label": None if pick else "No model pick",
        }
    )


def find_nfl_prediction(
    game_id: str,
    game_date: str | None,
    away: str,
    home: str,
    index: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    return index.get(f"id:{game_id}") or index.get(
        f"fallback:{game_date}:{normalize_team(away)}:{normalize_team(home)}"
    )


def find_wnba_prediction(
    game_id: str,
    game_date: str | None,
    away: str,
    home: str,
    index: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    return index.get(f"id:{game_id}") or index.get(
        f"fallback:{game_date}:{normalize_team(away)}:{normalize_team(home)}"
    )


def status_bucket(status: str) -> str:
    normalized = status.lower()
    if "final" in normalized or "completed" in normalized:
        return "Final"
    if (
        "progress" in normalized
        or "live" in normalized
        or "warmup" in normalized
        or "halftime" in normalized
        or re.search(r"\b\d{1,3}(?:\+\d{1,2})?\s*['′]", normalized)
    ):
        return "In Progress"
    if "postponed" in normalized or "delayed" in normalized:
        return status
    return "Scheduled"


def espn_request(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    return request_json_with_retry(url, params, timeout=12)


def espn_scoreboard(sport: str, target_date: date | None = None) -> dict[str, Any]:
    config = ESPN_SPORTS[sport]
    url = ESPN_SCOREBOARD_URL.format(**config)
    params: dict[str, Any] = {"limit": 1000}
    if target_date:
        params["dates"] = target_date.strftime("%Y%m%d")
    return espn_request(url, params)


def espn_summary(sport: str, event_id: str) -> dict[str, Any]:
    config = ESPN_SPORTS[sport]
    return espn_request(ESPN_SUMMARY_URL.format(**config), {"event": event_id, "region": "us", "lang": "en"})


def espn_team_code(team: dict[str, Any], sport: str) -> str:
    abbreviation = normalize_team(team.get("abbreviation"))
    if sport == "MLB":
        return mlb_team_abbreviation({"abbreviation": abbreviation, "name": team.get("displayName") or team.get("name")})
    return abbreviation


def espn_competitor_map(competition: dict[str, Any], sport: str) -> dict[str, dict[str, Any]]:
    mapped: dict[str, dict[str, Any]] = {}
    for competitor in competition.get("competitors", []):
        side = competitor.get("homeAway")
        if side in {"home", "away"}:
            mapped[side] = competitor
    return mapped


def espn_competitor_score(competitor: dict[str, Any] | None) -> int | None:
    if not competitor:
        return None
    value = competitor.get("score")
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def score_value(value: Any) -> int | float | None:
    number = safe_float(value)
    if number is None:
        return None
    return int(number) if number.is_integer() else number


def espn_box_score(
    sport: str,
    away_competitor: dict[str, Any],
    home_competitor: dict[str, Any],
) -> dict[str, Any]:
    away_lines = away_competitor.get("linescores") or []
    home_lines = home_competitor.get("linescores") or []
    period_count = max(len(away_lines), len(home_lines))
    prefix = {"NFL": "Q", "NBA": "Q", "WNBA": "Q", "NHL": "P"}.get(sport, "")
    periods = []
    for index in range(period_count):
        away_line = away_lines[index] if index < len(away_lines) else {}
        home_line = home_lines[index] if index < len(home_lines) else {}
        label = away_line.get("displayValue") if isinstance(away_line, dict) else None
        label = None if label and str(label).replace(".", "", 1).isdigit() else label
        periods.append(
            {
                "label": label or f"{prefix}{index + 1}",
                "away": score_value(away_line.get("value") if isinstance(away_line, dict) else away_line),
                "home": score_value(home_line.get("value") if isinstance(home_line, dict) else home_line),
            }
        )
    return clean(
        {
            "period_label": "Inning" if sport == "MLB" else "Period",
            "periods": periods,
            "totals": {
                "away": {"score": espn_competitor_score(away_competitor)},
                "home": {"score": espn_competitor_score(home_competitor)},
            },
            "source": "ESPN scoreboard linescore",
        }
    )


def mlb_box_score(linescore: dict[str, Any], away_score: Any, home_score: Any) -> dict[str, Any]:
    periods = []
    for index, inning in enumerate(linescore.get("innings") or []):
        periods.append(
            {
                "label": str(inning.get("num") or index + 1),
                "away": score_value((inning.get("away") or {}).get("runs")),
                "home": score_value((inning.get("home") or {}).get("runs")),
            }
        )
    teams = linescore.get("teams") or {}
    away_totals = teams.get("away") or {}
    home_totals = teams.get("home") or {}
    return clean(
        {
            "period_label": "Inning",
            "periods": periods,
            "totals": {
                "away": {
                    "score": score_value(away_totals.get("runs")) if away_totals else score_value(away_score),
                    "hits": score_value(away_totals.get("hits")),
                    "errors": score_value(away_totals.get("errors")),
                },
                "home": {
                    "score": score_value(home_totals.get("runs")) if home_totals else score_value(home_score),
                    "hits": score_value(home_totals.get("hits")),
                    "errors": score_value(home_totals.get("errors")),
                },
            },
            "source": "MLB Stats API linescore",
        }
    )


def espn_probable_pitcher(competitor: dict[str, Any] | None) -> str | None:
    if not competitor:
        return None
    for probable in competitor.get("probables") or []:
        athlete = probable.get("athlete") or {}
        name = athlete.get("displayName") or athlete.get("fullName")
        if name:
            return name
    return None


def espn_team_logo(team: dict[str, Any]) -> str | None:
    logos = team.get("logos") or []
    if not logos:
        return None
    first = logos[0] if isinstance(logos[0], dict) else {}
    return first.get("href") or first.get("url")


def espn_situation(competition: dict[str, Any], sport: str) -> dict[str, Any]:
    situation = competition.get("situation") or {}
    if sport == "MLB":
        return clean(
            {
                "balls": situation.get("balls"),
                "strikes": situation.get("strikes"),
                "outs": situation.get("outs"),
                "bases": {
                    "first": bool(situation.get("onFirst") or situation.get("runnerOnFirst")),
                    "second": bool(situation.get("onSecond") or situation.get("runnerOnSecond")),
                    "third": bool(situation.get("onThird") or situation.get("runnerOnThird")),
                },
            }
        )
    return clean(
        {
            "down_distance": situation.get("downDistanceText") or situation.get("shortDownDistanceText"),
            "possession": ((situation.get("possession") or {}).get("displayName") if isinstance(situation.get("possession"), dict) else situation.get("possession")),
            "yard_line": situation.get("yardLine"),
            "last_play": (situation.get("lastPlay") or {}).get("text") if isinstance(situation.get("lastPlay"), dict) else None,
        }
    )


def espn_play_row(play: dict[str, Any], sport: str) -> dict[str, Any]:
    period = play.get("period") or {}
    if sport == "MLB":
        period_number = period.get("number")
        return clean(
            {
                "inning": period_number,
                "half": play.get("type", {}).get("abbreviation") or period.get("displayValue"),
                "description": play.get("text") or play.get("headline"),
                "event": (play.get("type") or {}).get("text"),
                "count": play.get("count"),
                "outs": play.get("outs"),
                "timestamp": play.get("wallclock") or play.get("modified"),
                "source": "ESPN summary",
            }
        )
    return clean(
        {
            "quarter": period.get("number"),
            "clock": play.get("clock", {}).get("displayValue") if isinstance(play.get("clock"), dict) else play.get("clock"),
            "description": play.get("text") or play.get("headline"),
            "event": (play.get("type") or {}).get("text"),
            "timestamp": play.get("wallclock") or play.get("modified"),
            "source": "ESPN summary",
        }
    )


def espn_player_box_score(payload: dict[str, Any]) -> dict[str, Any]:
    teams: list[dict[str, Any]] = []
    for team_entry in (payload.get("boxscore") or {}).get("players") or []:
        team = team_entry.get("team") or {}
        groups = []
        for section in team_entry.get("statistics") or []:
            labels = [str(label) for label in section.get("labels") or []]
            players = []
            for entry in section.get("athletes") or []:
                athlete = entry.get("athlete") or {}
                raw_stats = entry.get("stats") or []
                stats = {
                    label: raw_stats[index] if index < len(raw_stats) else "—"
                    for index, label in enumerate(labels)
                }
                players.append(
                    clean(
                        {
                            "id": athlete.get("id"),
                            "name": athlete.get("displayName") or athlete.get("fullName") or athlete.get("shortName"),
                            "short_name": athlete.get("shortName"),
                            "position": (athlete.get("position") or {}).get("abbreviation"),
                            "starter": entry.get("starter"),
                            "headshot": (athlete.get("headshot") or {}).get("href"),
                            "stats": stats,
                        }
                    )
                )
            if players:
                groups.append(
                    {
                        "name": section.get("name"),
                        "label": section.get("displayName") or section.get("name") or "Player statistics",
                        "labels": labels,
                        "players": players,
                    }
                )
        if groups:
            teams.append(
                clean(
                    {
                        "team": team.get("abbreviation") or team.get("shortDisplayName"),
                        "team_display": team.get("displayName") or team.get("name"),
                        "groups": groups,
                    }
                )
            )
    return {"teams": teams, "source": "ESPN summary box score"}


def espn_leaders(payload: dict[str, Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for team_entry in payload.get("leaders") or []:
        team = team_entry.get("team") or {}
        for category in team_entry.get("leaders") or []:
            entries = category.get("leaders") or []
            if not entries:
                continue
            leader = entries[0]
            athlete = leader.get("athlete") or {}
            normalized.append(
                clean(
                    {
                        "team": team.get("abbreviation") or team.get("shortDisplayName"),
                        "category": category.get("displayName") or category.get("name"),
                        "name": athlete.get("displayName") or athlete.get("fullName") or athlete.get("shortName"),
                        "value": leader.get("displayValue") or leader.get("value"),
                        "headshot": (athlete.get("headshot") or {}).get("href"),
                    }
                )
            )
    return normalized


def espn_summary_bits(sport: str, event_id: str, use_cache: bool = False) -> dict[str, Any]:
    cache_path = RAW_SUMMARY_DIR / f"{sport.lower()}_{event_id}.json"
    try:
        if use_cache and cache_path.exists():
            payload = load_json(cache_path)
        else:
            payload = espn_summary(sport, event_id)
            if use_cache:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
    except Exception as error:  # noqa: BLE001 - live summaries are best effort.
        return {"plays": [], "espn_summary_error": str(error)}
    plays = payload.get("plays") or []
    normalized = [espn_play_row(play, sport) for play in plays[-20:]][::-1]
    latest = next((play.get("description") for play in normalized if play.get("description")), None)
    player_box_score = espn_player_box_score(payload)
    leaders = espn_leaders(payload)
    return clean(
        {
            "latest_play": latest,
            "plays": normalized,
            "player_box_score": player_box_score,
            "leaders": leaders,
            "espn_summary_available": bool(normalized or player_box_score.get("teams")),
        }
    )


def game_from_espn_event(
    event: dict[str, Any],
    sport: str,
    mlb_predictions: dict[str, dict[str, Any]],
    nfl_predictions: dict[str, dict[str, Any]],
    wnba_predictions: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    competition = (event.get("competitions") or [{}])[0]
    competitors = espn_competitor_map(competition, sport)
    home_competitor = competitors.get("home")
    away_competitor = competitors.get("away")
    if not home_competitor or not away_competitor:
        return None
    home_team = home_competitor.get("team") or {}
    away_team = away_competitor.get("team") or {}
    home = espn_team_code(home_team, sport)
    away = espn_team_code(away_team, sport)
    event_id = str(event.get("id") or competition.get("id") or "")
    event_timestamp = event.get("date") or competition.get("date")
    game_date = local_schedule_date(event_timestamp)
    status_type = (competition.get("status") or {}).get("type") or {}
    status_detail = (
        status_type.get("shortDetail")
        or status_type.get("detail")
        or status_type.get("description")
        or event.get("status", {}).get("type", {}).get("description")
        or "Scheduled"
    )
    status_state = str(status_type.get("state") or "").lower()
    # ESPN's detail for a game that has started can still say "1st Pitch".
    # The machine-readable state is authoritative; otherwise the UI shows a
    # started game as a future first-pitch time.
    if status_type.get("completed") is True or status_state == "post":
        status = "Final"
    elif status_state == "in":
        status = "In Progress"
    elif status_state == "pre":
        status = "Scheduled"
    else:
        status = status_bucket(str(status_detail))
    if status_state == "pre":
        status_detail = "Scheduled"
    if status_type.get("completed") is True:
        status = "Final"

    if sport == "MLB":
        prediction = find_mlb_prediction(event_id, game_date, away, home, mlb_predictions)
        model = model_payload(prediction)
    elif sport in {"NFL", "NBA"}:
        model = no_model_payload("Win estimates are computed from pregame records in the client")
    elif sport == "WNBA":
        prediction = find_wnba_prediction(event_id, game_date, away, home, wnba_predictions)
        model = model_payload(prediction)
    else:
        model = no_model_payload("Scoreboard-only ESPN row; LineLens does not model this sport")

    situation = espn_situation(competition, sport)
    row: dict[str, Any] = {
        "sport": sport,
        "game_id": event_id,
        "espn_event_id": event_id,
        "game_date": game_date,
        "status": status,
        "status_detail": status_detail,
        "source": "ESPN Scoreboard API",
        "source_status": "espn_live_fresh",
        "data_mode": "prediction_joined" if model.get("prediction_available") else "schedule_only",
        "away": away,
        "home": home,
        "away_display": away_team.get("displayName") or away_team.get("name") or away,
        "home_display": home_team.get("displayName") or home_team.get("name") or home,
        "away_logo": espn_team_logo(away_team),
        "home_logo": espn_team_logo(home_team),
        "away_score": espn_competitor_score(away_competitor),
        "home_score": espn_competitor_score(home_competitor),
        "game_time": event.get("date") or competition.get("date"),
        "box_score": espn_box_score(sport, away_competitor, home_competitor),
        "model": model,
        "plays": [],
        "latest_play": situation.get("last_play"),
        "espn_links": [link.get("href") for link in event.get("links", []) if link.get("href")],
    }

    if sport == "MLB":
        row.update(
            {
                "inning": (competition.get("status") or {}).get("period") if status in {"In Progress", "Final"} else None,
                "inning_state": status_detail.split(" ", 1)[0] if status == "In Progress" else None,
                "balls": situation.get("balls"),
                "strikes": situation.get("strikes"),
                "outs": situation.get("outs"),
                "bases": situation.get("bases"),
                "probable_pitchers": {
                    "away": espn_probable_pitcher(away_competitor),
                    "home": espn_probable_pitcher(home_competitor),
                },
            }
        )
    elif sport == "NFL":
        row.update(
            {
                "period": (competition.get("status") or {}).get("period"),
                "clock": ((competition.get("status") or {}).get("displayClock")),
                "down_distance": situation.get("down_distance"),
                "possession": situation.get("possession"),
                "yard_line": situation.get("yard_line"),
                "live_note": None if status == "In Progress" else "ESPN scoreboard row; detailed NFL play feed is best-effort.",
            }
        )
    else:
        row.update(
            {
                "period": (competition.get("status") or {}).get("period"),
                "clock": ((competition.get("status") or {}).get("displayClock")),
                "competition": "FIFA World Cup" if sport == "SOCCER" else ESPN_SPORTS[sport]["league"].upper(),
                "live_note": None if status == "In Progress" else ("ESPN scoreboard row; WNBA model joined when available." if sport == "WNBA" else "ESPN scoreboard row; no LineLens prediction model is applied."),
            }
        )

    if sport in {"NBA", "NFL"}:
        if status == "Scheduled":
            row.update(away_score=None, home_score=None)
        row["live_note"] = None
        if (status_type.get("name") == "STATUS_SCHEDULED" and status_state == "pre"
                and status == "Scheduled" and (event.get("season") or {}).get("type") in (2, 3)):
            def overall(team):
                return next((r.get("summary") for r in team.get("records") or []
                             if r.get("type") == "total"), None)
            row["pregame"] = {"away": overall(away_competitor), "home": overall(home_competitor),
                              "neutral": competition.get("neutralSite") is True}
            row["fetched_at"] = utc_now()

    recent_summary_date = datetime.now(LOCAL_TZ).date() - timedelta(days=1)
    if status in {"In Progress", "Final"} and parse_iso_date(game_date) >= recent_summary_date:
        row.update(espn_summary_bits(sport, event_id, use_cache=status == "Final"))
    return clean(row)


def fetch_espn_games(
    start_date: date,
    end_date: date,
    mlb_predictions: dict[str, dict[str, Any]],
    nfl_predictions: dict[str, dict[str, Any]],
    wnba_predictions: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    games: list[dict[str, Any]] = []

    if requests is None:
        return [], ["requests package is missing; ESPN live feed unavailable"]

    requests_to_make = [
        (day, sport)
        for day in date_range(start_date, end_date)
        for sport in ("MLB", "SOCCER", "NBA", "NHL", "WNBA")
    ]

    # These feeds are independent. Serial requests made an unavailable
    # provider block the whole refresh for several minutes (especially during
    # startup), even though one live scoreboard is enough to keep the UI
    # useful. Keep the worker count modest for the public endpoints.
    def fetch_one(item: tuple[date, str]) -> tuple[date, str, dict[str, Any] | None, str | None]:
        day, sport = item
        try:
            return day, sport, espn_scoreboard(sport, day), None
        except Exception as error:  # noqa: BLE001 - every scoreboard feed is optional.
            return day, sport, None, str(error)

    with ThreadPoolExecutor(max_workers=min(10, max(1, len(requests_to_make)))) as executor:
        futures = [executor.submit(fetch_one, item) for item in requests_to_make]
        results = sorted((future.result() for future in as_completed(futures)), key=lambda item: (item[0], item[1]))

    for day, sport, payload, error in results:
        if error:
            warnings.append(f"ESPN {sport} scoreboard failed for {day.isoformat()}: {error}")
            continue
        for event in (payload or {}).get("events", []):
            row = game_from_espn_event(event, sport, mlb_predictions, nfl_predictions, wnba_predictions)
            if row:
                games.append(row)

    try:
        payload = espn_scoreboard("NFL")
        for event in payload.get("events", []):
            row = game_from_espn_event(event, "NFL", mlb_predictions, nfl_predictions, wnba_predictions)
            row_date = parse_iso_date(str(row.get("game_date") or "")) if row and row.get("game_date") else None
            if row and row_date and start_date <= row_date <= end_date:
                games.append(row)
    except Exception as error:  # noqa: BLE001 - NFL can fall back to exports.
        warnings.append(f"ESPN NFL scoreboard failed: {error}")

    return games, warnings


def format_count(count: dict[str, Any] | None) -> str | None:
    if not count:
        return None
    balls = count.get("balls")
    strikes = count.get("strikes")
    if balls is None or strikes is None:
        return None
    return f"{balls}-{strikes}"


def play_from_mlb(play: dict[str, Any]) -> dict[str, Any]:
    about = play.get("about", {})
    result = play.get("result", {})
    count = play.get("count", {})
    return clean(
        {
            "inning": about.get("inning"),
            "half": about.get("halfInning"),
            "description": result.get("description"),
            "event": result.get("event"),
            "count": format_count(count),
            "outs": count.get("outs"),
            "timestamp": about.get("endTime") or about.get("startTime"),
        }
    )


def mlb_player_box_score(boxscore: dict[str, Any]) -> dict[str, Any]:
    teams = []
    leaders = []
    stat_fields = {
        "Batting": ["atBats", "runs", "hits", "rbi", "baseOnBalls", "strikeOuts", "homeRuns", "avg", "ops"],
        "Pitching": ["inningsPitched", "hits", "runs", "earnedRuns", "baseOnBalls", "strikeOuts", "homeRuns", "era"],
    }
    for side in ("away", "home"):
        team_entry = (boxscore.get("teams") or {}).get(side) or {}
        team = team_entry.get("team") or {}
        player_map = team_entry.get("players") or {}
        groups = []
        for label, stat_names in stat_fields.items():
            stat_key = label.lower()
            players = []
            for entry in player_map.values():
                stats = (entry.get("stats") or {}).get(stat_key) or {}
                if not stats:
                    continue
                person = entry.get("person") or {}
                position = entry.get("position") or {}
                players.append(
                    clean(
                        {
                            "id": person.get("id"),
                            "name": person.get("fullName") or person.get("nameFirstLast"),
                            "position": position.get("abbreviation"),
                            "starter": bool(entry.get("battingOrder")) if label == "Batting" else None,
                            "stats": {name: stats.get(name) for name in stat_names},
                        }
                    )
                )
            if players:
                groups.append({"name": stat_key, "label": label, "labels": stat_names, "players": players})
                ranked_field = "hits" if label == "Batting" else "strikeOuts"
                ranked = sorted(players, key=lambda player: safe_float((player.get("stats") or {}).get(ranked_field)) or 0, reverse=True)
                if ranked and (safe_float((ranked[0].get("stats") or {}).get(ranked_field)) or 0) > 0:
                    leaders.append(
                        {
                            "team": team.get("abbreviation"),
                            "category": "Hits" if label == "Batting" else "Strikeouts",
                            "name": ranked[0].get("name"),
                            "value": (ranked[0].get("stats") or {}).get(ranked_field),
                        }
                    )
        if groups:
            teams.append(
                {
                    "team": team.get("abbreviation") or side.upper(),
                    "team_display": team.get("name"),
                    "groups": groups,
                }
            )
    return {"teams": teams, "source": "MLB Stats API live box score", "leaders": leaders}


def extract_live_bits(game_pk: str) -> dict[str, Any]:
    if requests is None:
        return {"plays": [], "latest_play": None, "live_error": "requests package missing"}
    response = requests.get(MLB_LIVE_URL.format(game_pk=game_pk), timeout=20)
    response.raise_for_status()
    payload = response.json()
    live = payload.get("liveData", {})
    plays = live.get("plays", {})
    all_plays = plays.get("allPlays", [])
    current = plays.get("currentPlay") or (all_plays[-1] if all_plays else {})
    linescore = live.get("linescore", {})
    player_box_score = mlb_player_box_score(live.get("boxscore") or {})
    offense = linescore.get("offense", {})
    return clean(
        {
            "balls": (current.get("count") or {}).get("balls"),
            "strikes": (current.get("count") or {}).get("strikes"),
            "outs": linescore.get("outs")
            if linescore.get("outs") is not None
            else (current.get("count") or {}).get("outs"),
            "bases": {
                "first": bool(offense.get("first")),
                "second": bool(offense.get("second")),
                "third": bool(offense.get("third")),
            },
            "latest_play": (current.get("result") or {}).get("description"),
            "plays": [play_from_mlb(play) for play in all_plays[-20:]][::-1],
            "box_score": mlb_box_score(linescore, None, None),
            "player_box_score": player_box_score,
            "leaders": player_box_score.get("leaders") or [],
        }
    )


def mlb_game_from_schedule(
    game: dict[str, Any],
    predictions: dict[str, dict[str, Any]],
    source_status: str = "live_fresh",
) -> dict[str, Any]:
    teams = game.get("teams", {})
    home_entry = teams.get("home", {})
    away_entry = teams.get("away", {})
    home_team = home_entry.get("team", {})
    away_team = away_entry.get("team", {})
    home = team_code(home_team)
    away = team_code(away_team)
    game_id = str(game.get("gamePk"))
    game_date = str(game.get("officialDate") or game.get("gameDate", ""))[:10] or None
    status = (game.get("status") or {}).get("detailedState") or (game.get("status") or {}).get(
        "abstractGameState"
    ) or "Scheduled"
    linescore = game.get("linescore") or {}
    prediction = find_mlb_prediction(game_id, game_date, away, home, predictions)
    model = model_payload(prediction)
    row: dict[str, Any] = {
        "sport": "MLB",
        "game_id": game_id,
        "game_date": game_date,
        "status": status_bucket(status),
        "status_detail": status,
        "source": "MLB Stats API",
        "source_status": source_status,
        "data_mode": "prediction_joined" if model.get("prediction_available") else "schedule_only",
        "away": away,
        "home": home,
        "away_display": away_team.get("name") or away,
        "home_display": home_team.get("name") or home,
        "away_score": away_entry.get("score"),
        "home_score": home_entry.get("score"),
        "inning": linescore.get("currentInning"),
        "inning_state": linescore.get("inningState"),
        "outs": linescore.get("outs"),
        "balls": None,
        "strikes": None,
        "bases": None,
        "game_time": game.get("gameDate"),
        "box_score": mlb_box_score(linescore, away_entry.get("score"), home_entry.get("score")),
        "probable_pitchers": {
            "away": pitcher_name(away_entry),
            "home": pitcher_name(home_entry),
        },
        "latest_play": None,
        "model": model,
        "plays": [],
    }
    if row["status"] == "In Progress":
        try:
            row.update(extract_live_bits(game_id))
        except Exception as error:  # noqa: BLE001 - expose clean degraded state.
            row["live_error"] = f"Pitch-by-pitch unavailable: {error}"
    return clean(row)


def games_from_schedule_payload(
    payload: dict[str, Any],
    predictions: dict[str, dict[str, Any]],
    source_status: str,
) -> list[dict[str, Any]]:
    games: list[dict[str, Any]] = []
    for day in payload.get("dates", []):
        for game in day.get("games", []):
            games.append(mlb_game_from_schedule(game, predictions, source_status))
    return games


def cache_schedule_payload(payload: dict[str, Any]) -> None:
    RAW_MLB_DIR.mkdir(parents=True, exist_ok=True)
    for day in payload.get("dates", []):
        date_value = day.get("date")
        if not date_value:
            continue
        daily_payload = {
            "copyright": payload.get("copyright"),
            "totalItems": day.get("totalItems"),
            "totalEvents": day.get("totalEvents"),
            "totalGames": day.get("totalGames"),
            "totalGamesInProgress": day.get("totalGamesInProgress"),
            "dates": [day],
        }
        (RAW_MLB_DIR / f"schedule_{date_value}.json").write_text(
            json.dumps(clean(daily_payload), indent=2, allow_nan=False),
            encoding="utf-8",
        )


def fetch_mlb_games(
    start_date: date,
    end_date: date,
    predictions: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    if requests is None:
        return [], ["requests package is missing; MLB live feed unavailable"]
    payload = request_json_with_retry(
        MLB_SCHEDULE_URL,
        {
            "sportId": 1,
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "hydrate": "probablePitcher,linescore",
        },
        timeout=25,
    )
    cache_schedule_payload(payload)
    return games_from_schedule_payload(payload, predictions, "live_fresh"), []


def cached_mlb_games(
    start_date: date,
    end_date: date,
    predictions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    games: list[dict[str, Any]] = []
    for day in date_range(start_date, end_date):
        path = RAW_MLB_DIR / f"schedule_{day.isoformat()}.json"
        if not path.exists():
            continue
        games.extend(games_from_schedule_payload(load_json(path), predictions, "live_cached"))
    return games


def unique_prediction_rows(index: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for game in index.values():
        key = prediction_key(game)
        if key in seen:
            continue
        seen.add(key)
        rows.append(game)
    return rows


def fallback_mlb_from_predictions(
    predictions: dict[str, dict[str, Any]],
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    games = []
    for game in unique_prediction_rows(predictions):
        raw_date = game.get("game_date")
        if raw_date:
            try:
                game_day = parse_iso_date(str(raw_date))
            except ValueError:
                game_day = None
            if game_day and not (start_date <= game_day <= end_date):
                continue
        model = model_payload(game)
        games.append(
            clean(
                {
                    "sport": "MLB",
                    "game_id": row_game_id(game),
                    "game_date": game.get("game_date"),
                    "status": game.get("status") or "Scheduled",
                    "status_detail": game.get("status") or "Scheduled",
                    "source": "LineLens prediction export",
                    "source_status": "prediction_export_fallback",
                    "data_mode": "prediction_joined" if model.get("prediction_available") else "schedule_only",
                    "away": normalize_team(game.get("away")),
                    "home": normalize_team(game.get("home")),
                    "away_display": game.get("away_display") or game.get("away"),
                    "home_display": game.get("home_display") or game.get("home"),
                    "away_score": game.get("away_score"),
                    "home_score": game.get("home_score"),
                    "game_time": game.get("game_time") or game.get("game_date"),
                    "probable_pitchers": {
                        "away": game.get("away_probable_pitcher"),
                        "home": game.get("home_probable_pitcher"),
                    },
                    "latest_play": None,
                    "plays": [],
                    "model": model,
                    "live_note": "Showing exported LineLens MLB row because live schedule refresh was unavailable.",
                }
            )
        )
    return sorted(games, key=lambda row: (row.get("game_date") or "", row.get("game_time") or ""))[:80]


def fallback_recent_backtest(limit: int = 20) -> list[dict[str, Any]]:
    payload = load_json(MLB_BACKTEST)
    rows = payload.get("games", [])
    if not rows:
        return []
    completed = [row for row in rows if row.get("game_date") and row.get("model_pick")]
    completed = sorted(completed, key=lambda row: str(row.get("game_date")), reverse=True)[:limit]
    games = []
    for game in completed:
        model = model_payload(game)
        games.append(
            clean(
                {
                    "sport": "MLB",
                    "game_id": row_game_id(game),
                    "game_date": game.get("game_date"),
                    "status": game.get("status") or "Final",
                    "status_detail": f"{game.get('status') or 'Final'} - historical backtest",
                    "source": "LineLens MLB backtest export",
                    "source_status": "historical_backtest_fallback",
                    "data_mode": "backtest",
                    "away": normalize_team(game.get("away")),
                    "home": normalize_team(game.get("home")),
                    "away_display": game.get("away_display") or game.get("away"),
                    "home_display": game.get("home_display") or game.get("home"),
                    "away_score": game.get("away_score"),
                    "home_score": game.get("home_score"),
                    "game_time": game.get("game_date"),
                    "probable_pitchers": {
                        "away": game.get("away_probable_pitcher"),
                        "home": game.get("home_probable_pitcher"),
                    },
                    "latest_play": None,
                    "plays": [],
                    "model": model,
                    "model_result": game.get("model_result"),
                    "live_note": "Historical MLB backtest row; not counted as live model record.",
                }
            )
        )
    return games


def fallback_nfl_from_predictions(predictions: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = unique_prediction_rows(predictions)
    if not rows:
        return []
    rows = sorted(rows, key=lambda game: (game.get("season") or 0, game.get("week") or 0), reverse=True)[:24]
    games = []
    for game in rows:
        probability = safe_float(game.get("home_cover_probability") or game.get("cover_probability"))
        edge = safe_float(game.get("edge"))
        pick = game.get("model_pick")
        games.append(
            clean(
                {
                    "sport": "NFL",
                    "game_id": row_game_id(game),
                    "game_date": game.get("game_date"),
                    "season": game.get("season"),
                    "week": game.get("week"),
                    "status": game.get("status") or game.get("result") or "Exported Prediction",
                    "status_detail": "NFL live feed unavailable. Showing exported prediction data.",
                    "source": "LineLens NFL prediction export",
                    "source_status": "nfl_live_unavailable",
                    "data_mode": "historical_prediction" if pick else "no_prediction",
                    "away": normalize_team(game.get("away")),
                    "home": normalize_team(game.get("home")),
                    "away_score": game.get("away_score"),
                    "home_score": game.get("home_score"),
                    "model": {
                        "prediction_available": bool(pick),
                        "pick": pick,
                        "home_win_probability": probability,
                        "edge": edge,
                        "confidence": game.get("confidence"),
                        "confidence_label": model_tier(probability, edge),
                        "source": "LineLens NFL prediction export",
                        "prediction_status": "prediction_joined" if pick else "no_prediction",
                        "label": None if pick else "No model pick",
                    },
                    "model_result": game.get("model_result"),
                    "plays": [],
                    "live_note": "NFL live feed unavailable; showing exported prediction data.",
                }
            )
        )
    return games


def _start_times_are_same_game(first: Any, second: Any) -> bool:
    if not first or not second:
        return True
    try:
        first_time = datetime.fromisoformat(str(first).replace("Z", "+00:00"))
        second_time = datetime.fromisoformat(str(second).replace("Z", "+00:00"))
        if first_time.tzinfo is None:
            first_time = first_time.replace(tzinfo=timezone.utc)
        if second_time.tzinfo is None:
            second_time = second_time.replace(tzinfo=timezone.utc)
        return abs((first_time - second_time).total_seconds()) <= 30 * 60
    except ValueError:
        return str(first)[:16] == str(second)[:16]


def _has_game_clock(value: Any) -> bool:
    if value in (None, ""):
        return False
    text = str(value).strip()
    return bool(
        re.match(r"^\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?(?:\s*[A-Z]{2,4})?$", text, re.I)
        or re.search(r"(?:T|\s)\d{1,2}:\d{2}(?::\d{2})?", text, re.I)
    )


def dedupe_games(games: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    for game in games:
        duplicate_index = None
        for index, existing in enumerate(deduped):
            same_id = bool(game.get("game_id") and existing.get("game_id") and str(game.get("game_id")) == str(existing.get("game_id")))
            same_matchup = (
                str(game.get("sport") or "") == str(existing.get("sport") or "")
                and str(game.get("game_date") or "") == str(existing.get("game_date") or "")
                and normalize_team(game.get("away")) == normalize_team(existing.get("away"))
                and normalize_team(game.get("home")) == normalize_team(existing.get("home"))
            )
            if same_id or (same_matchup and _start_times_are_same_game(existing.get("game_time"), game.get("game_time"))):
                duplicate_index = index
                break
        if duplicate_index is None:
            deduped.append(game)
            continue
        primary = deduped[duplicate_index]
        merged = dict(primary)
        for key, value in game.items():
            if value not in (None, "", [], {}):
                if key in {"game_time", "start_time", "commence_time", "kickoff", "first_pitch", "game_datetime", "scheduled_date"}:
                    if _has_game_clock(value) or not _has_game_clock(merged.get(key)):
                        merged[key] = value
                    continue
                merged[key] = value
        if (primary.get("model") or {}).get("prediction_available") and not (game.get("model") or {}).get("prediction_available"):
            merged["model"] = primary["model"]
        deduped[duplicate_index] = merged
    return deduped


def build_payload(center_date: str, days_back: int, days_forward: int) -> dict[str, Any]:
    selected = parse_iso_date(center_date)
    start_date = selected - timedelta(days=days_back)
    end_date = selected + timedelta(days=days_forward)
    fresh_start = max(start_date, selected - timedelta(days=FRESH_LOOKBACK_DAYS))
    mlb_predictions, nfl_predictions, wnba_predictions = prediction_indexes()
    warnings: list[str] = []
    source_status = "live_fresh"
    provider_health = {"espn": "unavailable", "mlb_stats_api": "unavailable"}
    provider_attempts: list[dict[str, Any]] = []
    last_error: str | None = None
    espn_games: list[dict[str, Any]] = []
    mlb_games: list[dict[str, Any]] = []
    espn_started = time.perf_counter()
    try:
        espn_games, espn_warnings = fetch_espn_games(fresh_start, end_date, mlb_predictions, nfl_predictions, wnba_predictions)
        warnings.extend(espn_warnings)
        if espn_games:
            source_status = "espn_live_fresh"
            provider_health["espn"] = "fresh"
        else:
            provider_health["espn"] = "empty"
        provider_attempts.append({"provider": "ESPN", "status": provider_health["espn"], "rows": len(espn_games), "duration_ms": round((time.perf_counter() - espn_started) * 1000), "warnings": len(espn_warnings)})
    except Exception as error:  # noqa: BLE001 - ESPN is a fast overlay, not the only source.
        provider_health["espn"] = "failed"
        last_error = str(error)
        warnings.append(f"ESPN live scoreboard refresh failed: {error}")
        provider_attempts.append({"provider": "ESPN", "status": "failed", "rows": 0, "duration_ms": round((time.perf_counter() - espn_started) * 1000), "error": str(error)})
    mlb_started = time.perf_counter()
    try:
        mlb_games, feed_warnings = fetch_mlb_games(fresh_start, end_date, mlb_predictions)
        warnings.extend(feed_warnings)
        provider_health["mlb_stats_api"] = "fresh"
        provider_attempts.append({"provider": "MLB Stats API", "status": "fresh", "rows": len(mlb_games), "duration_ms": round((time.perf_counter() - mlb_started) * 1000), "fallback_for": "ESPN" if provider_health["espn"] != "fresh" else None})
    except Exception as error:  # noqa: BLE001 - clean fallback is required.
        provider_health["mlb_stats_api"] = "failed"
        if not espn_games:
            source_status = "source_failed"
        last_error = str(error)
        warnings.append(f"MLB Stats API refresh failed: {error}")
        mlb_games = cached_mlb_games(fresh_start, end_date, mlb_predictions)
        if mlb_games:
            source_status = "espn_live_fresh" if espn_games else "live_cached"
            warnings.append("Using cached MLB schedule files from data/raw/mlb.")
        provider_attempts.append({"provider": "MLB Stats API", "status": "failed", "rows": len(mlb_games), "duration_ms": round((time.perf_counter() - mlb_started) * 1000), "error": str(error), "fallback_used": bool(mlb_games)})
    prediction_fallback = fallback_mlb_from_predictions(mlb_predictions, start_date, end_date)
    historical_cache = cached_mlb_games(start_date, fresh_start - timedelta(days=1), mlb_predictions)
    historical_backtest = [
        game
        for game in fallback_recent_backtest(limit=240)
        if start_date.isoformat() <= str(game.get("game_date") or "")[:10] < fresh_start.isoformat()
    ]
    espn_mlb_games = [game for game in espn_games if game.get("sport") == "MLB"]
    mlb_source_games = dedupe_games(espn_mlb_games + mlb_games + historical_cache + historical_backtest)
    if not mlb_source_games:
        mlb_games = prediction_fallback
        if mlb_games and source_status == "source_failed":
            warnings.append("Using current LineLens MLB prediction export as schedule fallback.")
    else:
        mlb_games = dedupe_games(mlb_source_games + prediction_fallback)
    if not mlb_games:
        backtest = fallback_recent_backtest()
        if backtest:
            mlb_games = backtest
            warnings.append("Using recent MLB backtest finals as last-resort display fallback.")
    espn_nfl_games = [game for game in espn_games if game.get("sport") == "NFL"]
    # Never turn a stale prediction export into a current scoreboard row. In
    # particular, NFL is out of season here; an empty ESPN feed should remain
    # empty instead of surfacing irrelevant historical games in the ticker.
    nfl_games = dedupe_games(espn_nfl_games)
    soccer_games = dedupe_games([game for game in espn_games if game.get("sport") == "SOCCER"])
    scoreboard_games = dedupe_games([game for game in espn_games if game.get("sport") in {"NBA", "NHL", "WNBA"}])
    games = dedupe_games(mlb_games + nfl_games + soccer_games + scoreboard_games)
    # Rescheduled MLB events can remain inside an old daily response while
    # carrying a later official date. Keep the bundled snapshot honest to its
    # declared window; the event will re-enter when that future date becomes
    # part of a fresh/cache window.
    games = [
        game
        for game in games
        if not game.get("game_date")
        or start_date <= parse_iso_date(str(game.get("game_date"))[:10]) <= end_date
    ]
    if not games and source_status == "live_fresh":
        source_status = "missing"
    return {
        "metadata": {
            "app": "LineLens Sports",
            "version": APP_VERSION,
            "schema_version": "linelens.data.v1",
            "generated_at": utc_now(),
            "fetched_at": utc_now(),
            "real_data": True,
            "source": "ESPN Scoreboard API + MLB Stats API + LineLens prediction exports; optional World Cup, NBA, NHL, and WNBA scoreboards",
            "sports": sorted({game.get("sport") for game in games if game.get("sport")}),
            "refresh_mode": "live",
            "source_status": source_status,
            "live_poll_seconds_recommended": 15,
            "freshness_sla_seconds": 180,
            "data_window": {
                "center_date": selected.isoformat(),
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "days_back": days_back,
                "days_forward": days_forward,
                "fresh_start_date": fresh_start.isoformat(),
                "cache_lookback_days": CACHE_LOOKBACK_DAYS,
            },
            "row_count": len(games),
            "warnings": warnings,
            "provider_health": provider_health,
            "provider_attempts": provider_attempts,
            "last_error": last_error,
            "fallback_source": "MLB Stats API" if provider_health["mlb_stats_api"] == "fresh" and provider_health["espn"] != "fresh" else "cached MLB schedule" if mlb_games and provider_health["mlb_stats_api"] == "failed" else "LineLens prediction export" if source_status == "prediction_export_fallback" else None,
            "retry_policy": {"attempts": len(RETRY_DELAYS_SECONDS), "delays_seconds": list(RETRY_DELAYS_SECONDS)},
        },
        "games": games,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh LineLens live widget scores.")
    parser.add_argument("--date", default=today_iso(), help="Center schedule date in YYYY-MM-DD format.")
    parser.add_argument("--days-back", type=int, default=CACHE_LOOKBACK_DAYS, help="Days before the center date to include from local cache.")
    parser.add_argument("--days-forward", type=int, default=7, help="Days after the center date to include so upcoming slates remain visible before predictions are ready.")
    parser.add_argument("--output-stem", default="live_scores", choices=("live_scores", "live_heartbeat"), help="Write the full cache or an isolated fast heartbeat export.")
    args = parser.parse_args()
    payload = build_payload(args.date, max(args.days_back, 0), max(args.days_forward, 0))
    if args.output_stem == "live_heartbeat":
        write_json_and_js(payload, LIVE_DIR / "live_heartbeat.json", LIVE_DIR / "live_heartbeat.js", "__LIVE_HEARTBEAT__")
        write_widget_payload(payload, LIVE_DIR / "live_widget_heartbeat.json", LIVE_DIR / "live_widget_heartbeat.js", "__LIVE_HEARTBEAT__")
    else:
        write_json_and_js(payload)
        write_widget_payload(payload)
    print(json.dumps(payload["metadata"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
