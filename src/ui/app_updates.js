/* The native updater owns the verified installer. The UI only schedules it. */
(function (global) {
    let invoke, notify, busy, pending, running = false;
    let status = "Checks on startup and every six hours.";
    let lastActivity = 0;

    function update(message) {
        status = message;
        const label = document.querySelector("[data-app-update-status]");
        if (label) label.textContent = status;
        const button = document.querySelector("[data-app-update]");
        if (button) {
            button.disabled = running;
            button.textContent = pending ? "Restart and install" : "Check for app updates";
        }
    }

    async function check() {
        if (running || pending) return;
        running = true;
        update("Checking for a signed release…");
        try {
            pending = await invoke("check_app_update", {});
            if (pending) {
                lastActivity = Date.now();
                const message = `LineLens v${pending} is ready. The app will restart after 90 seconds of inactivity.`;
                update(message);
                notify(message);
            } else {
                update("Up to date · Checked " + new Date().toLocaleString());
            }
        } catch {
            update("Couldn’t verify an update. LineLens will try again automatically.");
        } finally {
            running = false;
            update(status);
        }
    }

    async function install(manual) {
        if (!pending || running) return;
        if (busy()) {
            if (manual) notify("Waiting for the current data refresh to finish.");
            return;
        }
        if (!manual && (Date.now() - lastActivity < 90000 ||
            document.activeElement?.matches("input, textarea, [contenteditable=true]"))) return;
        running = true;
        update("Installing the verified update…");
        try {
            await invoke("install_app_update", {});
        } catch {
            pending = null;
            running = false;
            update("Installation failed. Check again to retry.");
        }
    }

    function start(nativeInvoke, toast, isBusy) {
        if (invoke) return;
        invoke = nativeInvoke;
        notify = toast;
        busy = isBusy;
        for (const name of ["pointermove", "pointerdown", "keydown", "wheel", "input"]) {
            document.addEventListener(name, () => { if (pending) lastActivity = Date.now(); }, { passive: true });
        }
        document.addEventListener("click", event => {
            if (event.target.closest("[data-app-update]")) pending ? install(true) : check();
        });
        global.setInterval(check, 6 * 60 * 60 * 1000);
        global.setInterval(() => install(false), 5000);
        check();
    }

    function panel(version) {
        return `<section class="panel"><header class="section-header"><h2>App updates</h2>
            <span class="chip chip--soft">${version}</span></header>
            <p>Signed Windows releases download automatically and install when LineLens is idle.</p>
            <p class="muted" role="status" data-app-update-status>${status}</p>
            <div class="report-actions"><button class="btn" type="button" data-app-update ${running ? "disabled" : ""}>
            ${pending ? "Restart and install" : "Check for app updates"}</button></div></section>`;
    }

    global.LineLensUpdates = { start, panel };
})(window);
