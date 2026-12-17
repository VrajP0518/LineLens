const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const context = {window: {}, Date};
vm.runInNewContext(fs.readFileSync('src/ui/data_contracts.js','utf8'), context);
const c = context.window.LineLensContracts;
const now = Date.parse('2026-09-11T16:00:00Z');
const game = {sport:'MLB', id:'g1', home:'TOR', away:'NYY', model_pick:'NYY', home_win_probability:.4, game_time:'2026-09-11T20:00:00Z'};
const odds = {sport:'MLB', game_id:'g1', home:'TOR', away:'NYY', market_implied_home:.6, market_implied_away:.5, snapshot_at:'2026-09-11T15:55:00Z'};
test('away-side edge uses away price once and removes vig', () => {
    const result = c.edgeAssessment(game, odds, now);
    assert.equal(result.suppressed,false);
    assert.equal(result.market_probability,.5);
    assert.ok(Math.abs(result.edge - (.6-.5/1.1)) < 1e-12);
});
test('home-side edge uses the same no-vig pair', () => {
    assert.ok(Math.abs(c.edgeAssessment({...game,model_pick:'TOR'},odds,now).edge - (.4-.6/1.1)) < 1e-12);
});
test('missing, boolean, empty and out-of-range values stay unavailable', () => {
    for (const value of [null,undefined,'',false,true,[],{},'bad',-1,1.1]) {
        assert.equal(c.edgeAssessment({...game,home_win_probability:value},odds,now).edge,null);
        assert.equal(c.edgeAssessment(game,{...odds,market_implied_away:value},now).edge,null);
    }
});
test('zero and one are valid probabilities, not missing', () => {
    assert.equal(c.probability(0),0); assert.equal(c.probability(1),1);
});
test('missing, old and future timestamps cannot expose actionable edges', () => {
    for (const stamp of [null,'bad','2026-09-11T14:00:00Z','2026-09-11T17:00:00Z','2026-09-11T15:00:00Z']) {
        assert.equal(c.edgeAssessment(game,{...odds,snapshot_at:stamp},now).edge,null);
    }
});
test('different event, sport, team or market suppresses edges', () => {
    for (const change of [{game_id:'wrong'},{sport:'WNBA'},{home:'BOS'},{market:'spreads'}]) {
        assert.equal(c.edgeAssessment(game,{...odds,...change},now).edge,null);
    }
    assert.equal(c.edgeAssessment({...game,sport:'NFL'},{...odds,sport:'NFL'},now).edge,null);
});
test('doubleheaders and adjacent-day matchups never join by team/date alone', () => {
    const row = {...odds,game_id:'provider2',game_time:game.game_time};
    assert.equal(c.marketIdentityMatches(game,row),true);
    assert.equal(c.marketIdentityMatches(game,{...row,game_time:'2026-09-11T23:00:00Z'}),false);
    assert.equal(c.marketIdentityMatches(game,{...row,game_time:'2026-09-12T20:00:00Z'}),false);
    assert.equal(c.marketIdentityMatches({...game,game_time:'2026-09-11'},{...row,game_time:'2026-09-11'}),false);
});

test('fetching an old export again does not make the source fresh', () => {
    assert.equal(c.freshness({generated_at:'2026-09-10T12:00:00Z',fetched_at:'2026-09-11T16:00:00Z'},'live',now).state,'stale');
});
test('no-vig conversion rejects invalid American odds', () => {
    for (const value of [null,'',true,0,50,-50]) assert.equal(c.americanImplied(value),null);
    assert.equal(c.noVig(-110,-110).home,.5);
});
test('missing pick never defaults to a side', () => {
    assert.equal(c.edgeAssessment({...game,model_pick:'-'},odds,now).edge,null);
});
test('supplied no-vig probabilities must be a complementary pair', () => {
    const row = {...odds,no_vig_home:.8,no_vig_away:.8};
    assert.ok(Math.abs(c.edgeAssessment(game,row,now).no_vig_probability - .5/1.1) < 1e-12);
});
