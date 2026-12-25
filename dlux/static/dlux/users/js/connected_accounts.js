/* Google and Apple accounts: the emailed code of the connect and disconnect
 * dialogs, and a superuser removing one in a user's details. Both live inside
 * modals loaded later, so the clicks are caught on the document. */
(function () {
    'use strict';

    function post(url, body) {
        var csrf = document.querySelector('[name=csrfmiddlewaretoken]') || document.querySelector('meta[name="csrf-token"]');
        return fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
                'X-CSRFToken': csrf ? (csrf.value || csrf.content || '') : '',
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: body || ''
        }).then(function (response) {
            // The session ended: the page itself leads to the sign-in, so wait for that.
            if (response.redirected) { window.location.reload(); return new Promise(function () {}); }
            return response.json().catch(function () { return {}; }).then(function (data) {
                data.ok = response.ok;
                return data;
            });
        });
    }

    document.addEventListener('click', function (event) {
        var send = event.target.closest('[data-dlux-send-identity-code]');
        if (send) {
            var status = send.parentElement.querySelector('[data-dlux-identity-code-status]');
            send.disabled = true;
            post(send.getAttribute('data-dlux-send-identity-code')).then(function (data) {
                if (status) { status.textContent = data.message || ''; }
                window.setTimeout(function () { send.disabled = false; }, (data.cooldown_seconds || 0) * 1000);
            }).catch(function () { send.disabled = false; });
            return;
        }
        var remove = event.target.closest('[data-dlux-remove-account]');
        if (remove && typeof window.dluxConfirmPassword === 'function') {
            window.dluxConfirmPassword({
                title: remove.textContent.trim(),
                description: remove.getAttribute('data-confirm-msg'),
                confirmLabel: remove.textContent.trim(),
                requirePassword: true,
                allowRecent: true,
                danger: true,
                onConfirm: function (password) {
                    return post(remove.getAttribute('data-dlux-remove-account'), new URLSearchParams({ current_password: password }).toString())
                        .then(function (data) {
                            if (!data.ok || data.status !== 'success') { throw new Error(data.message || ''); }
                            remove.closest('[data-dlux-account-row]').remove();
                            return true;
                        });
                }
            });
        }
    });
}());
