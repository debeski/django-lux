// Copy buttons for the Google and Apple redirect URIs in Access & Security.
(function () {
    'use strict';

    function copy(button) {
        const box = button.closest('[data-signin-redirect]');
        const input = box && box.querySelector('[data-signin-redirect-uri]');
        if (!input) return;
        const done = () => {
            const label = button.querySelector('span');
            if (!label) return;
            const original = label.textContent;
            label.textContent = button.dataset.copiedLabel || original;
            window.setTimeout(() => { label.textContent = original; }, 1500);
        };
        const fallback = () => {
            input.focus();
            input.select();
            try {
                if (document.execCommand('copy')) done();
            } catch (error) {
                // Left selected for a manual copy.
            }
        };
        if (navigator.clipboard && window.isSecureContext) {
            navigator.clipboard.writeText(input.value).then(done, fallback);
        } else {
            fallback();
        }
    }

    document.addEventListener('click', (event) => {
        const button = event.target.closest('[data-signin-copy]');
        if (button) {
            event.preventDefault();
            copy(button);
        }
    });
}());
