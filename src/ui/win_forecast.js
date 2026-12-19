/* A straight-up Log5 baseline. Keep this separate from the NFL spread model. */
(function (root) {
    const priors = { NBA: { games: 16, home: 0.56 }, NFL: { games: 10, home: 0.54 } };

    function recordOdds(summary, games) {
        if (typeof summary !== 'string' || !/^\d{1,2}-\d{1,2}(-\d{1,2})?$/.test(summary)) return null;
        const [wins, losses, ties = 0] = summary.split('-').map(Number);
        if (wins + losses + ties === 0) return null;
        const adjustment = (games + ties) / 2;
        return (wins + adjustment) / (losses + adjustment);
    }

    function estimate(game, now = Date.now()) {
        const { sport, home, away, pregame } = game;
        if (!['NBA', 'NFL'].includes(sport) || !pregame || !home || !away || home === away ||
            game.status !== 'Scheduled' || game.completed || !game.game_id) return null;
        const start = Date.parse(game.game_time);
        const fetched = Date.parse(game.fetched_at);
        if (!(fetched <= now && now - fetched <= 24 * 3600000 && now < start)) return null;
        const prior = priors[sport];
        const homeOdds = recordOdds(pregame.home, prior.games);
        const awayOdds = recordOdds(pregame.away, prior.games);
        if (!homeOdds || !awayOdds) return null;
        const base = pregame.neutral ? 0.5 : prior.home;
        const odds = homeOdds / awayOdds * base / (1 - base);
        const probability = odds / (1 + odds);
        return {
            home: probability,
            pick: Math.round(probability * 1000) === 500 ? null : probability > 0.5 ? home : away,
            confidence: Math.max(probability, 1 - probability),
            priorGames: prior.games, homeBase: base,
        };
    }

    root.LineLensForecast = { estimate };
})(typeof window === 'undefined' ? module.exports : window);
