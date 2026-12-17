/* LineLens shared data contracts.
 *
 * These small, dependency-free helpers keep freshness, provenance, and market
 * state consistent across the Home desk, boards, and Trust Center. They do
 * not mutate official exports or expose provider credentials.
 */
(function () {
    "use strict";

    const CONTRACT_VERSION = "linelens.data.v1";
    const FRESHNESS = { live: 180, shared: 7 * 60 * 60, odds: 60 * 60, props: 60 * 60 };

    function meta(payload) { return payload?.metadata || payload?.meta || payload || {}; }
    function iso(value) {
        const parsed = Date.parse(String(value || ""));
        return Number.isFinite(parsed) ? new Date(parsed).toISOString() : null;
    }
    function ageSeconds(value, now = Date.now()) {
        const parsed = Date.parse(String(value || ""));
        return Number.isFinite(parsed) ? Math.max(0, (now - parsed) / 1000) : null;
    }
    function freshness(value, kind = "shared", now = Date.now()) {
        const timestamp = value?.source_timestamp || value?.snapshot_at || value?.generated_at || meta(value).generated_at || value?.fetched_at;
        const age = ageSeconds(timestamp, now);
        const limit = FRESHNESS[kind] || FRESHNESS.shared;
        if (age === null) return { state: "unknown", age_seconds: null, max_age_seconds: limit, label: "Freshness unavailable" };
        if (Date.parse(timestamp) > now + 60000) return { state: "unknown", age_seconds: null, max_age_seconds: limit, label: "Timestamp is in the future" };
        const state = age <= limit ? "current" : age <= limit * 2 ? "aging" : "stale";
        return { state, age_seconds: age, max_age_seconds: limit, label: state === "current" ? "Current" : state === "aging" ? "Aging" : "Stale" };
    }
    function envelope(payload, kind = "shared", options = {}) {
        const metadata = meta(payload);
        const generated = iso(metadata.generated_at || payload?.generated_at);
        const fetched = iso(metadata.fetched_at || metadata.received_at || payload?.fetched_at) || generated;
        const source = metadata.source || metadata.provider || options.source || "unknown";
        const status = metadata.source_status || metadata.status || options.status || "unknown";
        return {
            schema_version: CONTRACT_VERSION,
            kind,
            generated_at: generated,
            fetched_at: fetched,
            source,
            status,
            freshness: freshness(payload, kind),
            provenance: {
                provider: metadata.provider || source,
                channel: metadata.channel || options.channel || "bundled-export",
                commit_sha: metadata.commit_sha || null,
                bundle_sha256: metadata.bundle_sha256 || null,
                fallback_source: metadata.fallback_source || metadata.last_successful_fallback || null,
            },
            warnings: Array.isArray(metadata.warnings) ? metadata.warnings : [],
            payload,
        };
    }
    function feedHealth(payload, runtime = {}) {
        const wrapped = envelope(payload, "live");
        const metadata = meta(payload);
        const providerHealth = metadata.provider_health || {};
        const attempts = Array.isArray(metadata.provider_attempts) ? metadata.provider_attempts : [];
        return {
            schema_version: CONTRACT_VERSION,
            feed: "live",
            state: wrapped.freshness.state,
            source_status: wrapped.status,
            source: wrapped.source,
            generated_at: wrapped.generated_at,
            age_seconds: wrapped.freshness.age_seconds,
            retry_count: Number(runtime.retryCount || metadata.retry_count || 0),
            next_retry_at: runtime.nextRetryAt || metadata.next_retry_at || null,
            last_error: runtime.lastError || metadata.last_error || null,
            provider_health: providerHealth,
            provider_attempts: attempts,
            fallback_source: wrapped.provenance.fallback_source,
            warnings: wrapped.warnings,
        };
    }
    function americanImplied(price) {
        const value = finiteNumber(price);
        if (value === null || Math.abs(value) < 100) return null;
        return value > 0 ? 100 / (value + 100) : Math.abs(value) / (Math.abs(value) + 100);
    }
    function noVig(homePrice, awayPrice) {
        const home = americanImplied(homePrice);
        const away = americanImplied(awayPrice);
        if (home === null || away === null || home + away <= 0) return { home: null, away: null, overround: null };
        const total = home + away;
        return { home: home / total, away: away / total, overround: total - 1 };
    }
    function finiteNumber(value) {
        if ((typeof value !== "number" && typeof value !== "string") || String(value).trim() === "") return null;
        const result = Number(value);
        return Number.isFinite(result) ? result : null;
    }
    function probability(value) {
        const number = finiteNumber(value);
        return number !== null && number >= 0 && number <= 1 ? number : null;
    }
    function marketIdentityMatches(game, snapshot) {
        if (!game || !snapshot || !game.home || !game.away || !game.sport) return false;
        if (game.sport !== snapshot.sport || game.home !== snapshot.home || game.away !== snapshot.away) return false;
        const instant = value => typeof value === 'string' && /T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? Date.parse(value) : NaN;
        const gameTime = instant(game.game_time || game.commence_time);
        const marketTime = instant(snapshot.game_time || snapshot.commence_time);
        const id = game.game_id || game.id;
        const other = snapshot.game_id || snapshot.id;
        if (id && other && String(id) === String(other)) {
            return !Number.isFinite(gameTime) || !Number.isFinite(marketTime) || Math.abs(gameTime - marketTime) < 300000;
        }
        // Team/day alone cannot distinguish a doubleheader or consecutive-day games.
        return Number.isFinite(gameTime) && Number.isFinite(marketTime) && Math.abs(gameTime - marketTime) < 300000;
    }
    function edgeAssessment(game, snapshot, now = Date.now()) {
        const pick = String(game?.model_pick || game?.pick || "").toUpperCase();
        const side = pick && pick === String(game?.home || "").toUpperCase() ? "home" : pick && pick === String(game?.away || "").toUpperCase() ? "away" : null;
        const model = probability(game?.home_win_probability ?? game?.model_home_win);
        const market = probability(snapshot?.[`market_implied_${side}`]);
        const homeNoVig = probability(snapshot?.no_vig_home), awayNoVig = probability(snapshot?.no_vig_away);
        const paired = homeNoVig !== null && awayNoVig !== null && Math.abs(homeNoVig + awayNoVig - 1) < .001;
        const homeImplied = probability(snapshot?.market_implied_home), awayImplied = probability(snapshot?.market_implied_away);
        const total = homeImplied !== null && awayImplied !== null ? homeImplied + awayImplied : 0;
        const fair = paired ? (side === "home" ? homeNoVig : awayNoVig) : total > 0 && market !== null ? market / total : null;
        const current = freshness(snapshot, "odds", now);
        const kind = snapshot?.market_type || snapshot?.market || "moneyline";
        const reason = !side ? "pick_missing" : model === null ? "model_probability_missing" : !marketIdentityMatches(game, snapshot) ? "event_mismatch" : game?.sport === "NFL" || !["moneyline", "h2h"].includes(kind) ? "market_mismatch" : market === null || fair === null ? "market_probability_missing" : !["current", "aging"].includes(current.state) || current.age_seconds >= FRESHNESS.odds ? "odds_stale_or_unknown" : null;
        return {
            schema_version: CONTRACT_VERSION,
            side,
            model_probability: model !== null && side ? (side === "home" ? model : 1 - model) : null,
            market_probability: market,
            no_vig_probability: fair,
            edge: reason ? null : (side === "home" ? model : 1 - model) - fair,
            freshness: current,
            suppressed: Boolean(reason),
            suppression_reason: reason,
        };
    }

    window.LineLensContracts = { CONTRACT_VERSION, FRESHNESS, meta, freshness, envelope, feedHealth, americanImplied, noVig, edgeAssessment, finiteNumber, probability, marketIdentityMatches };
}());
