const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('app.js','utf8');
const context={};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function csvCell('),source.indexOf('function exportHistoryCsv(')),context);
test('CSV export quotes text and neutralizes spreadsheet formulas',()=>{
    for (const value of ['=1+1','+SUM(A1:A2)','@SUM(A1)','-1+2','\t=HYPERLINK("url")']) {
        assert.ok(context.csvCell(value).startsWith('"\''));
    }
    assert.equal(context.csvCell(-110),'"-110"');
    assert.equal(context.csvCell('TOR @ NYY'),'"TOR @ NYY"');
    assert.equal(context.csvCell('a "quote"'),'"a ""quote"""');
});
test('malformed tracker storage does not crash the tracker page',()=>{
    for (const saved of ['{}','null','false','[null,42,"bad",{"id":"ok"}]','{bad']) {
        const context={state:{},TRACKER_KEY:'tracker',localStorage:{getItem:()=>saved}};
        vm.createContext(context);
        vm.runInContext(source.slice(source.indexOf('function loadTracker('),source.indexOf('function saveTracker(')),context);
        context.loadTracker();
        assert.ok(Array.isArray(context.state.tracker));
        assert.ok(context.state.tracker.every(row=>row.id==='ok'));
    }
});
