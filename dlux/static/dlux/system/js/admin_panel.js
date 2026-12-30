/* The admin panel's own controls: the command rail, "Force passwords", the checks of mail
 * and the task worker, the arrow that opens the details, and the address of the Links window.
 * Each starts and ends with its markup, on whatever page that stands. */
(function () {
    'use strict';

    function getCsrfToken() {
        return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
    }

    function startForcePasswords(openButton) {
        // Reuse the global confirm-password prompt (confirm_password.js) instead of
        // a bespoke modal — same design as every other "confirm with your password".
        openButton.addEventListener('click', () => {
            if (typeof window.dluxConfirmPassword !== 'function') {
                return;
            }
            window.dluxConfirmPassword({
                title: openButton.dataset.title,
                description: openButton.dataset.description,
                confirmLabel: openButton.dataset.confirmLabel,
                icon: 'bi-key-fill',
                danger: true,
                requirePassword: true,
                allowRecent: true,
                onConfirm: (currentPassword) => {
                    const body = new FormData();
                    body.append('current_password', currentPassword);
                    return fetch(openButton.dataset.url, {
                        method: 'POST',
                        headers: {
                            'X-CSRFToken': getCsrfToken(),
                            'X-Requested-With': 'XMLHttpRequest',
                        },
                        body,
                    })
                        .then((response) => response.json().then((data) => ({ ok: response.ok, data })))
                        .then(({ ok, data }) => {
                            if (!ok || data.status !== 'success') {
                                throw new Error(data.message || 'Unable to apply command.');
                            }
                            if (window.showToast && data.message) {
                                window.showToast(data.message, 'success');
                            }
                            return true;
                        });
                },
            });
        });
    }

    function startEmailHealth(container) {
        // Re-reads configuration + verification state. Unlike the task worker check this
        // touches no network and sends no mail — proving delivery is the Email
        // step's test-send button, not a status widget.
        const button = container.querySelector('[data-email-recheck]');
        const badge = container.querySelector('[data-email-badge]');
        if (!button || !badge) {
            return;
        }
        const detail = container.querySelector('[data-email-detail]');
        const note = container.querySelector('[data-email-note]');
        const checkUrl = container.getAttribute('data-check-url');
        const errorLabel = container.getAttribute('data-error-label') || 'Check failed';

        async function runCheck() {
            const response = await fetch(checkUrl, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': getCsrfToken(),
                    'X-Requested-With': 'XMLHttpRequest',
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({}),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok || !data.state) {
                throw new Error('email check failed');
            }
            badge.className = 'badge ' + (data.badge_class || 'bg-secondary');
            badge.textContent = data.label || '';
            badge.setAttribute('title', data.note || '');
            if (detail && data.detail) {
                detail.textContent = data.detail;
            }
            if (note) {
                note.textContent = data.note || '';
            }
        }

        function paintError() {
            badge.className = 'badge bg-danger';
            badge.textContent = errorLabel;
            badge.setAttribute('title', '');
        }

        button.addEventListener('click', () => {
            if (window.DluxLoadingButton) {
                if (window.DluxLoadingButton.isBusy(button)) {
                    return;
                }
                window.DluxLoadingButton.run(button, () => runCheck().catch((err) => {
                    paintError();
                    throw err;
                }));
                return;
            }
            runCheck().catch(paintError);
        });
    }

    function startTaskHealth(container) {
        // Re-reads the task worker row (heartbeats and queue counts) on demand.
        const button = container.querySelector('[data-task-recheck]');
        const badge = container.querySelector('[data-task-badge]');
        if (!button || !badge) {
            return;
        }
        const detail = container.querySelector('[data-task-detail]');
        const note = container.querySelector('[data-task-note]');
        const checkUrl = container.getAttribute('data-check-url');
        const errorLabel = container.getAttribute('data-error-label') || 'Check failed';

        async function runCheck() {
            const response = await fetch(checkUrl, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': getCsrfToken(),
                    'X-Requested-With': 'XMLHttpRequest',
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({}),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok || data.status !== 'ok' || !data.service) {
                throw new Error('task worker check failed');
            }
            const svc = data.service;
            badge.className = 'badge ' + (svc.badge_class || 'bg-secondary');
            badge.textContent = svc.label || '';
            badge.setAttribute('title', svc.note || '');
            if (detail && svc.detail) {
                detail.textContent = svc.detail;
            }
            if (note) {
                note.textContent = svc.note || '';
            }
        }

        function paintError() {
            badge.className = 'badge bg-danger';
            badge.textContent = errorLabel;
            badge.setAttribute('title', '');
        }

        button.addEventListener('click', () => {
            if (window.DluxLoadingButton) {
                if (window.DluxLoadingButton.isBusy(button)) {
                    return;
                }
                window.DluxLoadingButton.run(button, () => runCheck().catch((err) => {
                    paintError();
                    throw err; // let the button show its error state too
                }));
                return;
            }
            // Fallback if the shared spinner helper is unavailable.
            if (button.disabled) {
                return;
            }
            button.disabled = true;
            runCheck()
                .catch(paintError)
                .finally(() => {
                    button.disabled = false;
                });
        });
    }

    function startCommandRail(launcher, { signal }) {
        const toggle = launcher.querySelector('[data-admin-command-toggle]');
        if (!toggle) {
            return;
        }

        function setOpen(isOpen) {
            launcher.classList.toggle('is-open', isOpen);
            toggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
        }

        toggle.addEventListener('click', (event) => {
            event.stopPropagation();
            setOpen(!launcher.classList.contains('is-open'));
        });

        launcher.addEventListener('click', (event) => {
            if (event.target.closest('.dlux-admin-command-chip')) {
                setOpen(false);
            }
            event.stopPropagation();
        });

        document.addEventListener('click', () => {
            setOpen(false);
        }, { signal });

        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') {
                // The focus would be lost with the command it was on.
                if (launcher.classList.contains('is-open') && launcher.contains(document.activeElement)) {
                    toggle.focus();
                }
                setOpen(false);
            }
        }, { signal });
    }

    // #dlux-links and #dlux-links-<part>: the Links window, open. The menu entry and
    // notifications of the old Control Panel page lead here.
    function openHashLinks(chip) {
        const match = /^#dlux-links(?:-([a-z]+))?$/.exec(window.location.hash || '');
        if (!match) { return; }
        // Loading the page again must not open it again.
        window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search);
        const url = chip.getAttribute('data-dynamic-modal') + (match[1] ? '?part=' + match[1] : '');
        document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
            detail: { data: { url: url, title: chip.getAttribute('data-modal-title') } },
        }));
    }
    // One arrow at the foot of the admin panel opens what both of its cards keep
    // out of the way: System info's details table and the update settings. Both
    // at once, because the cards stretch to a common height — opening one alone
    // would just add empty space to the other.
    function startDetails(trigger) {
        const panels = Array.from(document.querySelectorAll('[data-dlux-more]'));
        if (!panels.length) { return; }
        // One class each way: the fold, the fade and the visibility that keeps
        // a closed panel out of the tab order are all the stylesheet's, which
        // is why nothing here has to time the animation or undo it halfway.
        trigger.addEventListener('click', function () {
            const open = trigger.getAttribute('aria-expanded') !== 'true';
            trigger.setAttribute('aria-expanded', open ? 'true' : 'false');
            trigger.classList.toggle('is-open', open);
            panels.forEach(function (panel) { panel.classList.toggle('is-open', open); });
        });
    }

    const component = window.DluxDom.component;
    component('[data-admin-command-launcher]', startCommandRail);
    component('[data-force-pass-change-open]', startForcePasswords);
    component('[data-dlux-email-health]', startEmailHealth);
    component('[data-dlux-task-health]', startTaskHealth);
    component('[data-dlux-expand]', startDetails);
    component('[data-dlux-links-open]', (chip, { signal }) => {
        openHashLinks(chip);
        window.addEventListener('hashchange', () => openHashLinks(chip), { signal });
    });
})();
