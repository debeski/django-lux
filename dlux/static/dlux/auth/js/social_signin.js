/* Google / Apple sign-in: open the provider's page, then wait for the task
 * worker's answer and post to finish. The pages work without this script: their
 * Continue link and button do the same. */
(function () {
    'use strict';

    var handoff = document.querySelector('[data-dlux-social-redirect]');
    if (handoff) {
        window.location.replace(handoff.href);
        return;
    }

    var form = document.querySelector('[data-dlux-social-finish]');
    if (!form) {
        return;
    }
    var statusUrl = form.getAttribute('data-dlux-social-status-url');
    var delay = 700;
    var deadline = Date.now() + 60000;
    var sent = false;

    // The worker's answer is read once: a click on Continue ends the waiting.
    form.addEventListener('submit', function () { sent = true; });

    // Not form.submit(): the button's id is "submit", so that name is the button.
    function finish() {
        if (!sent) {
            form.requestSubmit();
        }
    }

    function poll() {
        if (sent || Date.now() > deadline) {
            return;
        }
        fetch(statusUrl, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
            .then(function (response) { return response.ok ? response.json() : { state: 'pending' }; })
            .then(function (data) {
                if (data.state === 'ready' || data.state === 'error') {
                    finish();
                    return;
                }
                delay = Math.min(delay * 1.4, 3000);
                window.setTimeout(poll, delay);
            })
            .catch(function () { window.setTimeout(poll, 3000); });
    }

    if (form.getAttribute('data-dlux-social-ready') === 'true') {
        finish();
    } else {
        window.setTimeout(poll, delay);
    }
}());
