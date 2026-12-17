/* Portable favorites only. Never serialize settings, credentials, or diagnostics. */
(function (global) {
    'use strict';
    const SCHEMA = 'linelens.watchlist.v1';
    const LIMIT = 2000;
    function identifiers(values) {
        if (!Array.isArray(values) || values.length > LIMIT) throw Error('Watchlist has too many items or an invalid format.');
        if (values.some(value => typeof value !== 'string' || !/^(MLB|NFL|WNBA|NBA|NHL|SOCCER):[A-Za-z0-9_:@.+| /-]{1,240}$/.test(value))) throw Error('Watchlist contains an invalid team or game identifier.');
        return [...new Set(values)];
    }
    function validate(value) {
        if (!value || typeof value !== 'object' || value.schema !== SCHEMA) throw Error('This is not a supported LineLens watchlist file.');
        return {teams:identifiers(value.teams),games:identifiers(value.games)};
    }
    function parse(text) {
        if (typeof text !== 'string' || text.length > 1024 * 1024) throw Error('Watchlist file must be smaller than 1 MB.');
        let payload;
        try { payload=JSON.parse(text); } catch { throw Error('Watchlist file is not valid JSON.'); }
        return validate(payload);
    }
    function serialize(favorites, now = new Date()) {
        const payload=validate({schema:SCHEMA,teams:favorites.teams,games:favorites.games});
        return JSON.stringify({schema:SCHEMA,exported_at:now.toISOString(),...payload},null,2);
    }
    function merge(current, incoming) {
        const existing=validate({schema:SCHEMA,teams:current.teams,games:current.games});
        const added=validate({schema:SCHEMA,teams:incoming.teams,games:incoming.games});
        const teams=[...new Set([...existing.teams,...added.teams])];
        const games=[...new Set([...existing.games,...added.games])];
        if (teams.length > LIMIT || games.length > LIMIT) throw Error('Merged watchlist exceeds the 2,000-item limit.');
        return {teams,games};
    }
    global.LineLensWatchlistTransfer={SCHEMA,parse,serialize,merge};
})(typeof window === 'undefined' ? globalThis : window);
