const { test, expect } = require('@playwright/test');

test('desktop refreshes an old install across days without Python or a working GitHub channel', async ({ page }) => {
    await page.clock.setFixedTime(new Date('2026-12-29T15:00:00Z'));
    await page.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1'
        ? route.continue() : route.abort());
    await page.addInitScript(() => {
        localStorage.setItem('linelens.settings.v1', JSON.stringify({
            onboardingSeen: true, onboardingNever: true, liveHeartbeatEnabled: false,
        }));
        window.calls = [];
        window.__TAURI__ = { core: { invoke: async (command, args) => {
            window.calls.push([command, args?.forecastDate]);
            if (command === 'sync_shared_data') throw new Error('Channel offline');
            if (command === 'read_data_export' && args.path.includes('live_heartbeat')) {
                return { metadata: { generated_at: '2026-12-27T15:00:00Z' }, games: [] };
            }
            if (command !== 'fetch_live_scoreboards') return null;
            if (window.outage) throw new Error('Scoreboard offline');
            const games = [];
            const day = args.forecastDate;
            if (['20261229', '20261230', '20270103'].includes(day)) {
                const nfl = day === '20270103';
                games.push({
                    sport: nfl ? 'NFL' : 'NBA', source: 'ESPN Scoreboard API', game_id: day,
                    game_time: day.slice(0, 4) + '-' + day.slice(4, 6) + '-' + day.slice(6) + 'T20:00Z',
                    status: 'Scheduled', away: nfl ? 'NE' : 'NY', home: nfl ? 'SEA' : 'BOS',
                    pregame: { away: '4-10', home: window.changed ? '2-12' : '9-5', neutral: false },
                });
            }
            return { metadata: { generated_at: 'unix:' + Math.floor(Date.now() / 1000) }, games };
        } } };
    });
    await page.goto('/');
    const home = page.locator('#view-home');
    await expect(home.locator('.forecast-card')).toContainText('BOS to win');
    await expect(home.locator('#forecast-date option')).toHaveCount(3);
    const dates = () => page.evaluate(() => calls.filter(([c]) => c === 'fetch_live_scoreboards').map(([, day]) => day));
    expect(await dates()).toEqual(['20261229','20261230','20261231','20270101','20270102','20270103','20270104','20270105']);
    expect(await page.evaluate(() => liveGames().some(g => g.sport === 'NFL' && !!g.winForecast))).toBe(true);
    expect(await page.evaluate(() => calls.some(([c]) => c === 'run_refresh_command'))).toBe(false);
    await page.evaluate(() => { window.changed = true; document.dispatchEvent(new Event('visibilitychange')); });
    expect(await dates()).toHaveLength(8);
    await page.clock.setFixedTime(new Date('2026-12-29T16:01:00Z'));
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await expect(home.locator('.forecast-card')).toContainText('NY to win');
    await page.clock.setFixedTime(new Date('2026-12-30T15:00:00Z'));
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await expect(home.locator('#forecast-date')).toHaveValue('2026-12-30');
    expect(await dates()).toHaveLength(24);
    await page.evaluate(() => { window.outage = true; window.dispatchEvent(new Event('online')); });
    await expect(home.locator('.edition-dateline')).toContainText('offline');
    await expect(home.locator('.forecast-card')).toContainText('NY to win');
    await page.clock.setFixedTime(new Date('2026-12-30T15:02:00Z'));
    await page.evaluate(() => { window.outage = window.changed = false; window.dispatchEvent(new Event('online')); });
    await expect(home.locator('.forecast-card')).toContainText('BOS to win');
    const merged = await page.evaluate(() => {
        const current = liveGames().find(g => g.game_id === '20261230');
        const older = '2026-12-30T14:00:00Z';
        const scheduled = { ...current, game_id: 'additional', sport: 'NFL', fetched_at: older };
        delete scheduled.winForecast;
        applyDirectLivePayload({ metadata: { generated_at: new Date().toISOString() }, games: [
            { ...scheduled, game_id: 'started', status: 'In Progress', fetched_at: new Date().toISOString() },
        ] });
        applyDataPayload('live', { metadata: { generated_at: older }, games: [
            scheduled, { ...scheduled, game_id: 'started' },
        ] });
        return liveGames().filter(g => ['started', 'additional'].includes(g.game_id))
            .map(g => [g.game_id, g.status, !!g.winForecast]).sort();
    });
    expect(merged).toEqual([['additional', 'Scheduled', true], ['started', 'In Progress', false]]);
});

test('NBA and NFL records flow from the scoreboard into Picks and GameCast until start', async ({ page }) => {
    const time = '2027-01-10T16:00:00Z';
    await page.clock.setFixedTime(new Date(time));
    await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.hostname !== '127.0.0.1' || url.pathname.startsWith('/api/')) return route.abort();
        return route.continue();
    });
    await page.addInitScript(() => localStorage.setItem('linelens.settings.v1', JSON.stringify({ onboardingSeen: true, onboardingNever: true })));
    await page.goto('/');
    await expect(page.locator('#app-loading')).toBeHidden();
    await page.evaluate(time => {
        clearInterval(state.liveRefresh.intervalId);
        const games = ['NBA', 'NFL'].flatMap(sport => LineLensLive.parse(sport, { events: [{
            id: 'sample-' + sport, season: { type: 2 }, date: '2027-01-10T19:00:00Z',
            competitions: [{ status: { type: { state: 'pre', name: 'STATUS_SCHEDULED' } },
                competitors: ['away','home'].map((side,i) => ({
                    homeAway: side, team: { abbreviation: i ? 'BOS' : 'NY' },
                    records: [{ type: 'total', summary: i ? '9-3' : '4-8' }],
                })) }],
        }] }, time));
        games.push({ ...games[0], game_id: "next-day", game_time: "2027-01-11T19:00:00Z" });
        applyDirectLivePayload({ games, metadata: { generated_at: time } });
        renderHome();
    }, time);
    await expect(page.locator('#view-home .forecast-card')).toHaveCount(2);
    const home = page.locator('#view-home');
    await home.getByRole('button', { name: 'Next forecast date' }).click();
    await expect(home.locator('#forecast-date')).toHaveValue('2027-01-11');
    await expect(home.locator('.forecast-card')).toHaveCount(1);
    await home.locator('#forecast-date').selectOption('2027-01-10');
    await home.locator('[data-forecast-league="NFL"]').click();
    await expect(home.locator('.forecast-card')).toHaveCount(1);
    await home.locator('.save-match').click();
    await expect(home.locator('.save-match')).toHaveAttribute('aria-pressed', 'true');
    await expect(home.locator('.desk-watching')).toContainText('NY @ BOS');
    await home.locator('.save-match').click();
    await expect(home.locator('.save-match')).toHaveAttribute('aria-pressed', 'false');
    await page.getByRole('button', { name: 'Explore picks' }).click();
    await expect(page.locator('#view-picks .forecast-card')).toHaveCount(1);
    await page.locator('[data-picks-advanced]').click();
    await expect(page.locator('#picks-extra')).toBeVisible();
    await page.locator('[data-picks-advanced]').click();
    await expect(page.locator('#picks-extra')).toBeHidden();
    for (const league of ['NBA', 'NFL']) {
        await page.locator('#view-picks .picks-filters [data-picks-sport="' + league + '"]').click();
        const card = page.locator('#view-picks .forecast-card');
        await expect(card).toHaveCount(1);
        await expect(card).toContainText('BOS to win');
        await card.locator('[data-picks-open]').click();
        await expect(page.locator('.gamecast-drawer')).toContainText('Log5');
        await expect(page.locator('.gamecast-drawer')).toContainText(league === 'NBA' ? 'Tipoff' : 'Kickoff');
        if (league === 'NFL') {
            await page.locator('.forecast-replay summary').click();
            await expect(page.locator('.forecast-replay')).toContainText('331 of 504');
            await expect(page.locator('.forecast-replay p')).toBeVisible();
        } else {
            await expect(page.locator('.forecast-replay')).toHaveCount(0);
        }
        await page.keyboard.press('Escape');
    }
    await page.clock.setFixedTime(new Date('2027-01-10T19:00:00Z'));
    expect(await page.evaluate(() => universalPickRows().filter(g => g.winForecast && g.game_date === "2027-01-10").length)).toBe(0);
});
