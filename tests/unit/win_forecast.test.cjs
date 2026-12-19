const { test } = require('node:test');
const assert = require('node:assert/strict');
const { estimate } = require('../../src/ui/win_forecast.js').LineLensForecast;
const game = {
    game_id: '123', sport: 'NBA', status: 'Scheduled', home: 'BOS', away: 'NY',
    game_time: '2026-12-18T00:30:00Z', fetched_at: '2026-12-17T13:00:00Z',
    pregame: { away: '12-10', home: '12-10', neutral: false },
};
const now = Date.parse('2026-12-17T13:30:00Z');

test('season records and venue determine a straight-up estimate, ignoring spreads and scores', () => {
    assert.equal(estimate(game, now).home, 0.56);
    const nfl = { ...game, sport: 'NFL', home_score: 20, spread_line: -10, home_cover_probability: 1,
        pregame: { away: '6-6-1', home: '6-6-1', neutral: true } };
    assert.equal(estimate(nfl, now).home, 0.5);
    assert.equal(estimate(nfl, now).pick, null);
    nfl.pregame.away = '10-2-1';
    const result = estimate(nfl, now);
    assert.equal(result.pick, game.away);
    assert.ok(Math.abs(result.confidence - 15.5 / 23) < 1e-8);
});

test('no forecast after kickoff, outside the feed window or without valid pregame inputs', () => {
    for (const changes of [
        { status: 'Final' }, { status: 'In Progress' }, { status: 'Postponed' }, { completed: true },
        { sport: 'MLB' }, { game_time: 'invalid' }, { game_time: new Date(now).toISOString() },
        { fetched_at: '2026-12-16T12:00Z' }, { fetched_at: '2026-12-17T16:00Z' },
        { pregame: null }, { pregame: { home: '0-0', away: '5-5' } },
        { pregame: { home: '10-3', away: 'bad' } },
    ]) assert.equal(estimate({ ...game, ...changes }, now), null);
});
