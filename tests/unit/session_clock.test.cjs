const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../../src/ui/session_clock.js');
const {createDayTracker, dateKey} = global.LineLensSessionClock;
test('a date change fires once across month and year boundaries', () => {
    for (const [from,to] of [[new Date(2026,7,31,23,59),new Date(2026,8,1)], [new Date(2026,11,31,23,59),new Date(2027,0,1)]]) {
        const changes=[];
        const check=createDayTracker(from,change=>changes.push(change));
        assert.equal(check(from),false);
        assert.equal(check(to),true);
        assert.equal(check(to),false);
        assert.deepEqual(changes,[{previous:dateKey(from),current:dateKey(to)}]);
    }
});
test('resuming after several sleeping days fires once without replaying dates', () => {
    const changes=[];
    const check=createDayTracker(new Date(2026,8,10),change=>changes.push(change));
    check(new Date(2026,8,14));
    assert.equal(changes.length,1);
    assert.equal(changes[0].current,'2026-09-14');
});
