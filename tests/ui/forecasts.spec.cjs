const { test, expect } = require('@playwright/test');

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
