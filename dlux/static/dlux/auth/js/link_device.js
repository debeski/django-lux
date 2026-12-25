/* The page with the QR code asks whether an app has scanned it, and goes on by itself. Nothing an
 * answer holds is written into the page: the next page is the server's. */
(function () {
    'use strict';

    // Opened by a phone's own camera: the code does not stay in the address or in the history.
    if (document.querySelector('[data-dlux-link-camera]') && window.location.hash) {
        window.history.replaceState(null, '', window.location.pathname);
    }

    const waiting = document.querySelector('[data-dlux-link-wait]');
    if (!waiting) return;
    const address = waiting.dataset.dluxLinkWait;
    const until = Date.now() + Number(waiting.dataset.seconds) * 1000;
    const goOn = () => window.location.replace(address);

    async function look() {
        let state = 'open';
        try {
            const response = await fetch(address, {
                credentials: 'same-origin', cache: 'no-store', headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            // Signed out in the meantime: the answer is a page.
            state = (await response.json().catch(() => ({}))).state;
        } catch (error) { /* no connection: ask again */ }
        if (state !== 'open' || Date.now() > until) {
            goOn();
        } else {
            window.setTimeout(look, Number(waiting.dataset.every) * 1000);
        }
    }

    window.setTimeout(look, Number(waiting.dataset.every) * 1000);
    // Back to this page: its code may be used or over.
    window.addEventListener('pageshow', (event) => { if (event.persisted) goOn(); });
}());
