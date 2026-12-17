const {test}=require('node:test');
const assert=require('node:assert/strict');
require('../../src/ui/watchlist_transfer.js');
const transfer=global.LineLensWatchlistTransfer;
test('watchlist export round trips favorites only',()=>{
    const favorites={teams:['MLB:TOR'],games:['NFL:2026_01_SF_LA'],api_key:'never-export-me',notes:'private notes'};
    const serialized=transfer.serialize(favorites,new Date('2026-09-11T16:00:00Z'));
    assert.equal(serialized.includes('never-export-me'),false);
    assert.equal(serialized.includes('private notes'),false);
    assert.deepEqual(transfer.parse(serialized),{teams:favorites.teams,games:favorites.games});
});
test('merge is nondestructive and repeat import is idempotent',()=>{
    const original={teams:['MLB:TOR'],games:['MLB:g1']};
    const incoming={teams:['MLB:TOR','NFL:SEA'],games:['NFL:g2']};
    const result=transfer.merge(original,incoming);
    assert.deepEqual(result,{teams:['MLB:TOR','NFL:SEA'],games:['MLB:g1','NFL:g2']});
    assert.deepEqual(transfer.merge(result,incoming),result);
    assert.equal(original.teams.length,1);
});
test('unsupported, malformed, oversized and unsafe imports are rejected',()=>{
    for (const text of ['not JSON','{}','null',JSON.stringify({schema:'linelens.watchlist.v2',teams:[],games:[]}),JSON.stringify({schema:transfer.SCHEMA,teams:['MLB:<script>'],games:[]}), 'x'.repeat(1024*1024+1)]) {
        assert.throws(()=>transfer.parse(text));
    }
    assert.throws(()=>transfer.merge({teams:[],games:[]},{teams:Array(2001).fill('MLB:TOR'),games:[]}));
});
