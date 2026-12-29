# LineLens Sports v7

LineLens is a desktop sports dashboard with live scores, pregame forecasts, market comparisons and model history.

## Game day

Home opens with upcoming games. Choose a date, narrow the board by league, and star a matchup to save it. Open **GameCast** for the records, assumptions and data timestamp behind a win forecast. **Explore picks** carries the selected league and date into **Picks**, where **Filters & sort** offers more controls.

### NBA and NFL win forecasts

The desktop app fetches the NBA and NFL schedules for today and the next seven days on launch, hourly while open, and when the Eastern calendar day changes. It calculates win estimates locally from public ESPN records. No Python setup, API keys or daily installer downloads are needed. Reopening the app after it was closed catches up automatically. **Refresh forecasts** checks immediately. If a request fails, LineLens keeps eligible picks and retries after five minutes or when the connection returns.

The desktop app also checks the shared data channel on startup and every 15 minutes for new model exports, including MLB and WNBA. Those depend on the scheduled publisher. To develop locally, run `npm run app` and open [LineLens](http://127.0.0.1:4173). Run `npm run refresh:forecasts` to rebuild the upcoming scoreboard and nflverse schedule snapshots before a web or desktop build.

The NBA and NFL boards use an experimental Log5 estimate of the outright winner. For each team we add the same number of wins and losses to its season record (8 each for basketball, 5 each for football). A tie counts as half a win and half a loss. Divide the home team's adjusted win/loss ratio by the away team's, then multiply by the home advantage odds. Equal teams start at 56% for the NBA and 54% for the NFL, or 50% on neutral courts and fields. These are heuristic assumptions. The NFL estimate assumes a decisive result.

Only scheduled regular season and playoff games with both records updated within 24 hours qualify. The forecast disappears at tipoff or kickoff. No injuries, lineups, prices or same-game statistics enter the calculation. These estimates stay out of the production performance log and betting edge filters. Even matchups (50.0% on screen) have no pick.

**NFL historical replay.** The current Log5 settings picked 331 of 504 winners (65.7%) in the 2024 and 2025 regular seasons. The replay excludes ties and games where either team had no previous game that season. Seven additional even matchups contribute to probability scoring only. Brier score was 0.22014 across 511 games. The replay uses each team’s record entering each game. It is separate from live performance, and it does not evaluate NBA forecasts or point spreads.

To reproduce the comparison, run `python scripts/evaluate_nfl_forecast.py path/to/games.csv` with the [nflverse schedule](https://github.com/nflverse/nfldata/blob/master/data/games.csv). The script selects the smoothing and home advantage settings by log loss on 2016–2023 and compares them with the original settings on 2024–2025. The original settings performed better on both holdout probability metrics.

The older NFL spread model used same-game player totals. Its results remain in **Historical predictions**. The separate nflverse **Refresh schedule** action updates fixtures without retraining or publishing spread picks.

### Home

<p align="center">
  <img src="docs/images/editorial-home-1440.png" alt="LineLens forecast board with team records, win estimates, latest scores and saved games" width="100%" />
</p>

### Picks and matchup details

<p align="center">
  <img src="docs/images/editorial-picks-1440.png" alt="LineLens Picks board with date filters and win probabilities" width="100%" />
  <img src="docs/images/editorial-gamecast-1440.png" alt="LineLens matchup drawer with the pregame records and calculation" width="100%" />
</p>

### NBA, NFL and mobile layouts

<p align="center">
  <img src="docs/images/editorial-nba-1440.png" alt="NBA schedule and win forecasts" width="100%" />
  <img src="docs/images/editorial-nfl-1440.png" alt="Current NFL schedule with kickoff times, results, and pregame prediction readiness" width="100%" />
  <img src="docs/images/editorial-home-390.png" alt="LineLens Home at a 390-pixel viewport with pregame forecasts and league navigation" width="320" />
</p>

Screenshots show the bundled client at capture time. The layout takes cues from [Real’s date-based schedule](https://www.realapp.com/nba) and [Kalshi’s team and probability rows](https://kalshi.com/markets/kxnbagame/trail-blazers-vs-pacers/kxnbagame-26dec17porind). The percentages come from LineLens.

The interface bundles [Inter](https://github.com/rsms/inter) under the [SIL Open Font License](assets/fonts/Inter-OFL.txt). NBA and NFL team marks in `assets/teams` are 96-pixel thumbnails from ESPN’s [NBA](https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams) and [NFL](https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams) team directories. The marks belong to their respective owners.

### UI checks

Run `npm run test:ui` for Chromium checks at 390, 768, and 1440 pixels, including navigation, overflow, date boundaries, reduced motion, and matchup details. Chrome or Edge is detected on Windows; elsewhere install a Playwright Chromium browser or set `LINELENS_BROWSER` to an executable path. Solid-color contrast reports and screenshots are written to `artifacts/editorial-tests/`.

To update this tour from real client captures in PowerShell, run `$env:CAPTURE_README='1'; npm run test:ui`.

### Move your watchlist between computers

Open **Watchlist → Export watchlist** to save a JSON file. On the other computer, choose **Import watchlist**. Imports merge saved teams and games without removing existing items or duplicating repeat imports. API-key storage, settings, pinned models, alerts, and tracker notes are not transferred.

Run `npm run test:unit` and `npm run test:python` for decision-math, loading, transfer, NFL, timezone, and local-server safety tests. CI also runs the browser checks and retains failure evidence.

### Check a Windows build

Run `npm run tauri:build` followed by `npm run check:tauri:resources -- --require-msi`. The check extracts each MSI into a temporary folder, locates the app and validates its bundled refresh files. It does not install LineLens. For custom Cargo output paths pass `--release-dir path/to/release`. The Windows workflow requires an MSI. The local check without `--require-msi` can also check a release executable when no installer has been built.

## Download LineLens

For Windows, open the repository’s [Releases](https://github.com/VrajP0518/LineLens/releases) page and choose the newest stable release.

Most users should choose the `LineLens-Sports_*_x64-setup.exe` installer. It installs the desktop app and creates the normal Windows shortcuts.

Use the `.msi` when LineLens is being installed through a managed or enterprise Windows deployment. The source tree and release notes may be newer than a published installer while a release is being prepared.

### Automatic Windows updates

Install v7 once using the same installer type you used previously. LineLens checks the latest stable GitHub release on startup and every six hours while open. It verifies the installer and version against its embedded public key, then restarts after 90 seconds without input. Windows may ask for permission. Open **Settings → Updates → App updates** to check or restart manually. A failed check leaves the installed version usable.

### Publishing a release

1. Before the first release, save the contents of the matching private key as the [repository Actions secret](https://github.com/VrajP0518/LineLens/settings/secrets/actions/new) named `TAURI_SIGNING_PRIVATE_KEY`. The release owner keeps the key in `$HOME\.tauri\LineLens\updater.key`. Keep a secure backup outside Git. Changing the key breaks the update path for existing installs.
2. Push a commit to `main` with an exact title such as `V7.0`, `V7.1` or `V7.1.1`. Alternatively, push a matching Git tag. Either capitalization of the leading V works. Regular commits and manual workflow runs build test artifacts only.
3. **Tauri Windows Build** stamps that version in the build checkout, verifies the MSI, signs both installers and publishes the installers, signatures, checksums and `latest.json` together. A release commit creates the tag at that commit. Wait for the workflow to finish before publishing the next version. Use a higher version for each release.

The repo keeps the base v7 version between releases. The installed app gets its exact version from the release build. The shared sports data and reviewed model channels publish separately as prereleases.

## What to look at first

1. Open **Home** for upcoming games and your watchlist.
2. Use **Picks** to filter by league, date, confidence and status.
3. Open **GameCast** for the available forecast, odds and game data.
4. Use **Performance** and **Prediction History** to review tracked model results.

MLB and WNBA use the trained prediction pipelines. NBA and NFL use the pregame estimates described above. NHL and soccer show scores.

## Features

- Home dashboard focused on today’s best opportunities
- Picks: NBA, NFL, MLB and WNBA prediction feed
- Props: qualified and research-only player projections
- NBA / NFL / MLB / WNBA: sport-specific boards, date navigation, live scores, player-level box scores, and model context
- Picks focus filters: All, Best Edge, Underdogs, and Favorites
- GameCast: matchup detail, odds, timeline, and postgame review
- Models, Reports, and Performance: evaluation, health, and accountability
- My Tracker and Prediction History
- Personalized notifications
- Background refresh with cached-data fallback
- Settings release-readiness diagnostics and secret-safe support report
- MLB tabs: Games, Predictions, Players, and Economics, with payroll-versus-wins analysis

## Data policy and limitations

LineLens shows real available data. Missing, stale, schedule-only, pending, and unavailable states are labelled beside the affected board or market. A missing odds snapshot is not treated as a zero edge, and a missing live feed is not treated as a final score.

Predictions and market information are for educational analysis only and **NOT BETTING ADVICE**. Model probabilities are estimates, not guarantees; historical performance does not ensure future results.

## Tech Stack

- Python
- JavaScript
- HTML
- CSS
- ML: scikit-learn, NumPy, pandas, joblib
- Data processing: Polars, PyArrow, pybaseball, nfl-data-py
- Desktop app: Tauri 2 with Rust
- Rust libraries: serde and tauri-plugin-opener
- Packaging/CI: Node.js/npm, GitHub Actions, Windows .msi/.exe builds
- Storage: bundled JSON/JavaScript exports, local Parquet files, and browser localStorage

## Project links

- [Source code](https://github.com/VrajP0518/LineLens)
- [Report an issue](https://github.com/VrajP0518/LineLens/issues)
- [Releases](https://github.com/VrajP0518/LineLens/releases)

Created by [Vraj Patel](https://github.com/VrajP0518).
