const {test,expect} = require('@playwright/test');

async function openHome(page) {
    await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.hostname !== '127.0.0.1') return route.abort();
        if (url.pathname.startsWith('/api/')) return route.fulfill({status:503,body:'{}'});
        return route.continue();
    });
    await page.addInitScript(() => localStorage.setItem('linelens.settings.v1', JSON.stringify({onboardingSeen:true,onboardingNever:true})));
    await page.goto('/');
    await expect(page.locator('#app-loading')).toBeHidden();
}

test('failed NFL data can recover without restarting the app', async ({page}) => {
    await openHome(page);
    let fail = true;
    const path = '**/data/predictions/nfl_current.json*';
    await page.route(path,route => fail ? route.fulfill({status:503,body:'{}'}) : route.continue());
    await page.locator('.nav__item[data-view="nfl"]').click();
    await expect(page.locator('#view-nfl [data-retry-view]')).toBeVisible();
    fail=false;
    await page.locator('#view-nfl [data-retry-view]').click();
    await expect(page.locator('#view-nfl .route-data-status')).toHaveCount(0);
    await expect(page.locator('.nfl-current-status')).toContainText('Source: nflverse');
});

test('slow route data never traps navigation behind the loading screen', async ({page}) => {
    await openHome(page);
    await page.route('**/data/predictions/nfl_current.json*', () => {});
    await page.locator('.nav__item[data-view="nfl"]').click();
    await expect(page.locator('#view-nfl .route-data-status')).toContainText('keep browsing');
    await expect(page.locator('#app-loading')).toBeHidden();
    await page.locator('.nav__item[data-view="home"]').click({timeout:1500});
    await expect(page.locator('#view-home')).toHaveClass(/is-active/);
    await expect(page.locator('#app-loading')).toBeHidden();
    await page.locator('.nav__item[data-view="nfl"]').click();
    await expect(page.locator('#view-nfl [data-retry-view]')).toBeVisible({timeout:12000});
});

test('malformed NFL payload exposes retry instead of marking the page loaded',async({page})=>{
    await openHome(page);
    await page.route('**/data/predictions/nfl_current.json*',route=>route.fulfill({status:200,contentType:'application/json',body:'{"games":[null]}' }));
    await page.locator('.nav__item[data-view="nfl"]').click();
    await expect(page.locator('#view-nfl [data-retry-view]')).toBeVisible();
    await expect(page.locator('#app-loading')).toBeHidden();
});

test('midnight updates Home once and offers a dismissible date reset', async ({page}) => {
    await page.clock.setFixedTime(new Date('2026-09-11T03:59:00Z'));
    await openHome(page);
    await expect(page.locator('.edition-dateline')).toContainText('September 10');
    await page.clock.setFixedTime(new Date('2026-09-11T04:01:00Z'));
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect(page.locator('.edition-dateline')).toContainText('September 11');
    await expect(page.locator('#day-rollover-notice')).toHaveCount(1);
    await page.locator('[data-day-dismiss]').click();
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect(page.locator('#day-rollover-notice')).toHaveCount(0);
});

test('midnight does not overwrite a manually selected historical date', async ({page}) => {
    await page.clock.setFixedTime(new Date('2026-09-11T03:59:00Z'));
    await openHome(page);
    await page.locator('.nav__item[data-view="mlb"]').click();
    const picker=page.locator('#mlb-date-picker');
    await picker.fill('2026-08-30');
    await picker.dispatchEvent('change');
    await page.clock.setFixedTime(new Date('2026-09-11T04:01:00Z'));
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect(picker).toHaveValue('2026-08-30');
    await expect(page.locator('#day-rollover-notice')).toBeVisible();
});

test('cached Home does not request NFL history or prop models at startup', async ({page}) => {
    const requests=[];
    page.on('request',request => requests.push(new URL(request.url()).pathname));
    const start=Date.now();
    await openHome(page);
    expect(Date.now()-start).toBeLessThan(10000);
    expect(requests.filter(url=>/nfl_predictions|prop_model|mlb_backtest/.test(url))).toEqual([]);
});

test('watchlist import merges safely and exports no secrets',async({page})=>{
    await openHome(page);
    await page.locator('.nav__item[data-view="watchlist"]').click();
    const file={name:'watchlist.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify({schema:'linelens.watchlist.v1',teams:['MLB:TOR'],games:[],api_key:'fixture-secret-must-not-export'}))};
    await page.locator('#watchlist-import-file').setInputFiles(file);
    await expect(page.locator('.watch-team-row')).toContainText('Toronto');
    await page.locator('#watchlist-import-file').setInputFiles(file);
    await expect(page.locator('.watch-team-row')).toHaveCount(1);
    const downloadPromise=page.waitForEvent('download');
    await page.locator('[data-watchlist-export]').click();
    const download=await downloadPromise;
    const stream=await download.createReadStream();
    let text=''; for await (const chunk of stream) text+=chunk;
    expect(text).not.toContain('fixture-secret');
    expect(JSON.parse(text).teams).toEqual(['MLB:TOR']);
    await page.locator('#watchlist-import-file').setInputFiles({name:'bad.json',mimeType:'application/json',buffer:Buffer.from('null')});
    await expect(page.locator('#toast')).toContainText('not a supported');
    await expect(page.locator('.watch-team-row')).toHaveCount(1);
});
