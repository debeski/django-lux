// The Links window: copying a client ID, and waiting for the agent to pair.
// Loaded with every view of the window, so it registers once.
(function () {
    'use strict';

    if (window.__dluxLinksInitialized) return;
    window.__dluxLinksInitialized = true;

    function selectText(element) {
        const range = document.createRange();
        range.selectNodeContents(element);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
    }

    function copy(button) {
        const text = button.parentElement.querySelector('[data-dlux-copy-text]');
        if (!text) return;
        const done = () => {
            const icon = button.querySelector('i');
            icon.className = 'bi bi-check-lg';
            window.setTimeout(() => { icon.className = 'bi bi-copy'; }, 1500);
        };
        // Without a secure page there is no clipboard; the text stays selected.
        const fallback = () => {
            selectText(text);
            if (document.execCommand('copy')) done();
        };
        if (navigator.clipboard && window.isSecureContext) {
            navigator.clipboard.writeText(text.textContent).then(done, fallback);
        } else {
            fallback();
        }
    }

    document.addEventListener('click', (event) => {
        const button = event.target.closest('[data-dlux-copy]');
        if (button) copy(button);
    });

    window.DluxDom.component('[data-dlux-pairing-wait]', (element, scope) => {
        scope.every(3000, () => {
            fetch(element.dataset.dluxPairingWait, {
                headers: { 'X-Requested-With': 'XMLHttpRequest' }, signal: scope.signal,
            })
                .then((response) => (response.ok ? response.json() : null))
                .then((data) => {
                    if (!data || (data.link.pending && !data.link.queue_error)) return;
                    const tab = document.querySelector('[data-dlux-links] [data-dlux-modal-nav] a[aria-current="page"]');
                    if (tab && element.isConnected) tab.click();
                })
                .catch(() => {});
        });
    });
}());
