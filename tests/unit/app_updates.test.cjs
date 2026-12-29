const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

function desktop(result) {
    const timers = {}, listeners = {}, calls = [];
    let now = 0, busy = false;
    const window = { setInterval: (fn, ms) => { timers[ms] = fn; } };
    const document = {
        querySelector: () => null,
        addEventListener: (name, fn) => { listeners[name] = fn; },
    };
    vm.runInNewContext(fs.readFileSync('src/ui/app_updates.js', 'utf8'), {
        window, document, Date: class extends Date { static now() { return now; } },
    });
    window.LineLensUpdates.start(async name => {
        calls.push(name);
        if (result instanceof Error) throw result;
        return result;
    }, () => {}, () => busy);
    return { calls, listeners, document, timers, tick(time, blocked = false) {
        now = time;
        busy = blocked;
        return timers[5000]();
    } };
}

test('automatic updates wait for an idle app and leave active refreshes alone', async () => {
    const app = desktop('7.1.0');
    await new Promise(setImmediate);
    await app.tick(80000);
    app.listeners.keydown();
    await app.tick(100000);
    await app.tick(171000, true);
    app.document.activeElement = { matches: () => true };
    await app.tick(172000);
    assert.deepEqual(app.calls, ['check_app_update']);
    app.document.activeElement = null;
    await app.tick(175000);
    await app.tick(180000);
    assert.deepEqual(app.calls, ['check_app_update', 'install_app_update']);
});

test('missing or rejected updates never install and checks repeat after six hours', async () => {
    for (const result of [null, new Error('signature rejected')]) {
        const app = desktop(result);
        await new Promise(setImmediate);
        await app.tick(180000);
        await app.timers[21600000]();
        assert.deepEqual(app.calls, ['check_app_update', 'check_app_update']);
    }
});
