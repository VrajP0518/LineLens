"""Replay NFL regular-season Log5 estimates using pregame records only.

Run with a local nflverse games.csv. Select by 2016-23 log loss before
evaluating the 2024 and 2025 holdout seasons. Games ending in a tie update
the records but are not scored, as the forecasts condition on a winner.
"""
import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path


def examples(rows):
    records = defaultdict(lambda: [0, 0])
    seen = set()
    for row in sorted(rows, key=lambda g: (g["gameday"], g["game_id"])):
        season = int(row["season"])
        if not 2016 <= season <= 2025 or row["game_type"] != "REG":
            continue
        if row["game_id"] in seen:
            raise ValueError("Duplicate game in schedule")
        seen.add(row["game_id"])
        if not row["home_score"] or not row["away_score"]:
            if row["game_id"] == "2022_17_BUF_CIN":  # Canceled
                continue
            raise ValueError(f"Missing score for {row['game_id']}")
        home = records[season, row["home_team"]]
        away = records[season, row["away_team"]]
        margin = float(row["home_score"]) - float(row["away_score"])
        if margin and sum(home) and sum(away):
            yield season, *home, *away, row["location"] == "Neutral", int(margin > 0)
        points = 1 if margin > 0 else 0 if margin < 0 else 0.5
        home[0] += points
        home[1] += 1 - points
        away[0] += 1 - points
        away[1] += points


def metrics(games, prior, base):
    loss = brier = correct = picks = 0
    half = prior / 2
    for _, hw, hl, aw, al, neutral, result in games:
        ratio = ((hw + half) / (hl + half)) / ((aw + half) / (al + half))
        if not neutral:
            ratio *= base / (1 - base)
        p = ratio / (1 + ratio)
        loss -= math.log(p if result else 1 - p)
        brier += (p - result) ** 2
        # Match the client: displayed 50.0% matchups have no winner pick.
        if math.floor(p * 1000 + 0.5) != 500:
            picks += 1
            correct += (p > 0.5) == result
    return loss / len(games), brier / len(games), correct, picks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    args = parser.parse_args()
    with args.schedule.open(encoding="utf-8-sig", newline="") as source:
        games = list(examples(csv.DictReader(source)))
    training = [game for game in games if game[0] < 2024]
    holdout = [game for game in games if game[0] >= 2024]
    if {g[0] for g in games} != set(range(2016, 2026)):
        parser.error("Expected 2016 through 2025 regular-season data")
    grid = [(prior, pct / 100) for prior in range(4, 41, 2) for pct in range(50, 61)]
    selected = min(grid, key=lambda pair: metrics(training, *pair)[0])
    for label, sample in [("2016-23", training), ("2024-25", holdout)]:
        for name, params in [("original", (10, 0.54)), ("selected", selected)]:
            loss, brier, correct, picks = metrics(sample, *params)
            print(f"{label} n={len(sample)} {name} {params} log loss={loss:.5f} Brier={brier:.5f} correct={correct}/{picks}")


if __name__ == "__main__":
    main()
