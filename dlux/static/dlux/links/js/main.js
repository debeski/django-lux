// The Links window: waiting for the agent to pair.
// Loaded with every view of the window, so it registers once.
(function () {
    'use strict';

    if (window.__dluxLinksInitialized) return;
    window.__dluxLinksInitialized = true;

    window.DluxDom.component('[data-dlux-pairing-wait]', (element, scope) => {
        scope.every(3000, () => {
            fetch(element.dataset.dluxPairingWait, {
                headers: { 'X-Requested-With': 'XMLHttpRequest' }, signal: scope.signal,
            })
                .then((response) => (response.ok ? response.json() : null))
                .then((data) => {
                    if (!data || (data.link.pending && !data.link.queue_error)) return;
                    const tab = document.querySelector('[data-dlux-links] [data-dlux-modal-nav] a[aria-current="page"]');
                    if (tab && element.closest('.modal.show')) tab.click();
                })
                .catch(() => {});
        });
    });
}());
