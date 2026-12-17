/* Local calendar changes are independent of network availability. */
(function (global) {
    'use strict';
    function dateKey(value = new Date()) {
        return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
    }
    function createDayTracker(initial, onChange) {
        let previous = dateKey(initial);
        return function check(value = new Date()) {
            const current = dateKey(value);
            if (current === previous) return false;
            const old = previous;
            previous = current;
            onChange({ previous: old, current });
            return true;
        };
    }
    function start(onChange) {
        const check = createDayTracker(new Date(), onChange);
        const wake = () => { if (!document.hidden) check(); };
        const timer = setInterval(wake, 30000);
        document.addEventListener('visibilitychange', wake);
        global.addEventListener('focus', wake);
        global.addEventListener('pageshow', wake);
        return () => {
            clearInterval(timer);
            document.removeEventListener('visibilitychange', wake);
            global.removeEventListener('focus', wake);
            global.removeEventListener('pageshow', wake);
        };
    }
    global.LineLensSessionClock = { dateKey, createDayTracker, start };
})(typeof window === 'undefined' ? globalThis : window);
