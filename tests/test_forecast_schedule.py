import unittest
from datetime import date
from unittest.mock import patch

from scripts import live_scores


class ForecastScheduleTests(unittest.TestCase):
    def test_nfl_and_nba_share_dated_requests_across_new_year(self):
        first, last = date(2026, 12, 31), date(2027, 1, 1)
        event = {
            "id": "nfl-1", "date": "2027-01-01T01:15Z", "season": {"type": 2},
            "competitions": [{
                "status": {"type": {"name": "STATUS_SCHEDULED", "state": "pre"}},
                "competitors": [
                    {"homeAway": side, "team": {"abbreviation": team},
                     "records": [{"type": "total", "summary": record}]}
                    for side, team, record in [("home", "SEA", "5-9-1"), ("away", "NE", "10-5")]
                ],
            }],
        }

        def scoreboard(sport, day):
            return {"events": [event] if (sport, day) == ("NFL", first) else []}

        with patch.object(live_scores, "requests", object()), \
                patch.object(live_scores, "espn_scoreboard", side_effect=scoreboard) as fetch:
            games, warnings = live_scores.fetch_espn_games(first, last, {}, {}, {})
        self.assertEqual(warnings, [])
        for sport in ("NBA", "NFL"):
            for day in (first, last):
                fetch.assert_any_call(sport, day)
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]["game_date"], "2026-12-31")
        self.assertEqual(games[0]["pregame"], {"away": "10-5", "home": "5-9-1", "neutral": False})
        self.assertTrue(games[0]["fetched_at"])
