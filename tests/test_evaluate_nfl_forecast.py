"""Check the pregame cutoff and scoring rules for the NFL historical replay."""
import unittest

from scripts.evaluate_nfl_forecast import examples, metrics


def game(date, home, away, location="Home"):
    return dict(game_id=date, gameday=date, game_type="REG", season=date[:4],
                home_team="A", away_team="B", location=location,
                home_score=str(home), away_score=str(away))


class ReplayTests(unittest.TestCase):
    def test_only_prior_results_from_same_season_count(self):
        games = [
            game("2025-09-01", 3, 7),
            game("2024-09-15", 3, 7, "Neutral"),
            game("2024-09-01", 21, 7),
            game("2024-09-08", 14, 14),
        ]
        self.assertEqual(list(examples(games)), [(2024, 1.5, 0.5, 0.5, 1.5, True, 0)])

    def test_even_games_score_probability_without_a_pick(self):
        games = [(2024, 1, 1, 1, 1, True, 1), (2024, 1, 1, 1, 1, False, 1)]
        _, brier, correct, picks = metrics(games, 10, 0.54)
        self.assertAlmostEqual(brier, (0.5**2 + 0.46**2) / 2)
        self.assertEqual((correct, picks), (1, 1))
