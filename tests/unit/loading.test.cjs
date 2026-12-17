const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('app.js','utf8');
function harness(loadOptional) {
    const applied=[];
    const context={Map,Set,Promise,loadOptional,DATA_GLOBALS:{},dataLoadPromises:new Map(),loadedDataKinds:new Set(),dataLoadVersions:new Map(),buildTeamIndex:()=>({}),applyDataPayload:(...args)=>applied.push(args)};
    vm.createContext(context);
    vm.runInContext(source.slice(source.indexOf('function loadDataKinds('),source.indexOf('const DEFERRED_DATA_BY_VIEW')),context);
    return {...context,applied};
}
test('a missing export is retried instead of memoizing null forever',async()=>{
    let calls=0;
    const h=harness(async()=>++calls===1?null:{valid:true});
    await h.loadDataKinds(['nflCurrent']);
    await h.loadDataKinds(['nflCurrent']);
    assert.equal(calls,2); assert.equal(h.applied.length,1);
});
test('overlapping page requests share one in-flight request per dataset',async()=>{
    let resolve,calls=0;
    const h=harness(()=>{calls++;return new Promise(done=>resolve=done);});
    const a=h.loadDataKinds(['reports']), b=h.loadDataKinds(['reports']);
    assert.equal(calls,1);
    resolve({valid:true}); await Promise.all([a,b]);
    assert.equal(h.applied.length,1); assert.equal(h.dataLoadPromises.size,0);
});
test('an old response cannot overwrite a newer forced refresh',async()=>{
    const callbacks=[];
    const h=harness(()=>new Promise(done=>callbacks.push(done)));
    const old=h.loadDataKinds(['live']);
    const fresh=h.loadDataKinds(['live'],{force:true});
    callbacks[1]({version:2}); await fresh;
    callbacks[0]({version:1}); await old;
    assert.equal(h.applied.length,1); assert.equal(h.applied[0][1].version,2);
});
test('ordinary requests reuse an active forced refresh',async()=>{
    let resolve,calls=0;
    const h=harness(()=>{calls++;return new Promise(done=>resolve=done);});
    const fresh=h.loadDataKinds(['live'],{force:true});
    const normal=h.loadDataKinds(['live']);
    resolve({valid:true}); await Promise.all([fresh,normal]);
    assert.equal(calls,1);
});
test('rejected requests are removed from the in-flight cache',async()=>{
    let calls=0;
    const h=harness(async()=>{if(++calls===1) throw Error('offline'); return {valid:true};});
    await assert.rejects(h.loadDataKinds(['reports']));
    await h.loadDataKinds(['reports']);
    assert.equal(calls,2);
});

test('a stalled desktop resource read reaches a bounded deadline',async()=>{
    const context={setTimeout,clearTimeout,Promise,Error};
    vm.createContext(context);
    vm.runInContext(source.slice(source.indexOf('async function withReadDeadline('),source.indexOf('function validDataPayload(')),context);
    await assert.rejects(context.withReadDeadline(new Promise(()=>{}),10),/timed out/);
    assert.equal(await context.withReadDeadline(Promise.resolve('cached'),100),'cached');
});
