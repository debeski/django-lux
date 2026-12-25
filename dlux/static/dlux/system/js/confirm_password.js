/*
 * Global confirm-password prompt (DSRP-1: external asset, no inline JS).
 *
 * window.dluxConfirmPassword({
 *   title, description|message,   // dynamic heading + body copy
 *   confirmLabel,                 // confirm button text
 *   requirePassword,              // show + require the current-password field
 *   allowRecent,                  // leave the field out while the password was typed
 *                                 //   in the last ten minutes; onConfirm then gets ''.
 *                                 //   The view must agree: require_current_password(
 *                                 //   request, allow_recent=True). Any error brings it back.
 *   danger,                       // red icon + danger confirm button (destructive)
 *   icon,                         // bootstrap icon class override
 *   onConfirm(password, { showError, showSuccess })  // may return a Promise;
 *                                 //   resolve false to keep the modal open
 * })
 *
 * window.dluxConfirmPassword.whenAsked(send)
 *   For a request that needs the password only sometimes. send(password) returns a
 *   Promise of the parsed answer. It runs at once with ''; when the answer carries
 *   `confirm_password` ({title, description}) the window asks and send() runs again
 *   with what was typed. Resolves with the last answer once the window is gone, or
 *   with null when it was closed instead.
 *
 * Drives the single #dluxConfirmModal partial rendered in base.html. Reused by
 * the profile security actions (via showConfirmation) and the admin panel
 * force-password command, so every "confirm with your password" prompt shares
 * one design and behaviour.
 */
(function () {
    'use strict';

    function q(root, sel) { return root ? root.querySelector(sel) : null; }

    // The server sets this cookie for ten minutes after a right password. It only
    // spares the question: the session decides (dlux.auth.typed_password).
    function typedLately() { return /(?:^|;\s*)dlux_password_typed=1(?:;|$)/.test(document.cookie); }

    function dluxConfirmPassword(config) {
        config = config || {};
        var modalEl = document.querySelector('[data-dlux-confirm-modal]');
        if (!modalEl || !window.bootstrap) { return; }

        var titleEl = q(modalEl, '[data-dlux-confirm-title]');
        var descEl = q(modalEl, '[data-dlux-confirm-description]');
        var alertEl = q(modalEl, '[data-dlux-confirm-alert]');
        var iconEl = q(modalEl, '[data-dlux-confirm-icon]');
        var wrapEl = q(modalEl, '[data-dlux-confirm-password-wrap]');
        var passwordEl = q(modalEl, '[data-dlux-confirm-password]');
        var errorEl = q(modalEl, '[data-dlux-confirm-error]');
        var successEl = q(modalEl, '[data-dlux-confirm-success]');

        var requirePassword = !!config.requirePassword;
        var asking = requirePassword && !(config.allowRecent && typedLately());
        var busyNow = false;
        var danger = !!config.danger;
        var description = config.description != null ? config.description : (config.message || '');

        if (titleEl && config.title != null) { titleEl.textContent = config.title; }
        if (descEl) { descEl.textContent = description; }
        if (alertEl) {
            alertEl.classList.toggle('alert-danger', danger);
            alertEl.classList.toggle('alert-warning', !danger);
        }
        if (iconEl) {
            iconEl.className = 'bi flex-shrink-0 mt-1 ' + (config.icon
                || (danger ? 'bi-exclamation-triangle-fill' : 'bi-exclamation-triangle-fill'));
        }
        function syncPassword() {
            if (wrapEl) { wrapEl.classList.toggle('d-none', !asking); }
            if (passwordEl) {
                passwordEl.required = asking;
                passwordEl.disabled = busyNow || (requirePassword && !asking);
            }
        }
        if (passwordEl) {
            passwordEl.value = '';
            passwordEl.classList.remove('is-invalid');
        }
        syncPassword();

        function hide(el) { if (el) { el.textContent = ''; el.classList.add('d-none'); } }
        function say(msg) {
            hide(successEl);
            if (errorEl) { errorEl.textContent = msg || ''; errorEl.classList.toggle('d-none', !msg); }
        }
        function showError(msg) {
            say(msg);
            if (!requirePassword || !passwordEl) { return; }
            // The ten minutes may have run out, or the server asks every time.
            asking = true;
            syncPassword();
            passwordEl.classList.add('is-invalid');
            passwordEl.focus();
        }
        function showSuccess(msg) {
            hide(errorEl);
            if (successEl) { successEl.textContent = msg || ''; successEl.classList.toggle('d-none', !msg); }
        }
        // A page instead of an answer, or none at all: the browser's own words help nobody.
        function showFailure(err) {
            if (err && err.message && !(err instanceof SyntaxError || err instanceof TypeError)) {
                showError(err.message);
            } else {
                say((errorEl && errorEl.dataset.noAnswerMsg) || 'No answer came back. Reload the page and check.');
            }
        }
        hide(errorEl);
        hide(successEl);

        // Fresh submit button each open so listeners never stack.
        var oldSubmit = q(modalEl, '[data-dlux-confirm-submit]');
        var submitEl = oldSubmit.cloneNode(true);
        oldSubmit.parentNode.replaceChild(submitEl, oldSubmit);
        submitEl.disabled = false;
        // The template's own label; an earlier window may have put another one there.
        submitEl.dataset.ownLabel = submitEl.dataset.ownLabel || submitEl.textContent.trim();
        submitEl.textContent = config.confirmLabel || submitEl.dataset.ownLabel;
        submitEl.classList.toggle('btn-danger', danger);
        submitEl.classList.toggle('btn-primary', !danger);

        var modal = window.bootstrap.Modal.getInstance(modalEl) || new window.bootstrap.Modal(modalEl);

        // Closing would only hide a request that is under way, not stop it.
        function keepOpen(event) { if (busyNow) { event.preventDefault(); } }
        modalEl.addEventListener('hide.bs.modal', keepOpen);
        modalEl.addEventListener('hidden.bs.modal', function letGo() {
            modalEl.removeEventListener('hide.bs.modal', keepOpen);
        }, { once: true });

        function setBusy(busy) {
            submitEl.disabled = busyNow = busy;
            modalEl.querySelectorAll('[data-bs-dismiss="modal"]').forEach(function (button) { button.disabled = busy; });
            syncPassword();
            if (busy) {
                submitEl.dataset.originalHtml = submitEl.innerHTML;
                var label = submitEl.textContent.trim();
                submitEl.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>';
                submitEl.append(label);
            } else if (submitEl.dataset.originalHtml) {
                submitEl.innerHTML = submitEl.dataset.originalHtml;
                delete submitEl.dataset.originalHtml;
            }
        }

        // Bootstrap ignores hide() until the show transition has ended, so a
        // confirm that resolved sooner (a pasted password and Enter, a busy page)
        // left the prompt open over whatever it opened. Close once it is shown.
        var opened = false;
        modalEl.addEventListener('shown.bs.modal', function markOpened() { opened = true; }, { once: true });

        function close() {
            busyNow = false;
            var hiding = false;
            function onHide() { hiding = true; }
            modalEl.addEventListener('hide.bs.modal', onHide);
            modal.hide();
            modalEl.removeEventListener('hide.bs.modal', onHide);
            if (hiding || opened) { return; }
            function hideWhenShown() {
                modalEl.removeEventListener('hidden.bs.modal', forget);
                modal.hide();
            }
            function forget() {
                modalEl.removeEventListener('shown.bs.modal', hideWhenShown);
            }
            modalEl.addEventListener('shown.bs.modal', hideWhenShown, { once: true });
            modalEl.addEventListener('hidden.bs.modal', forget, { once: true });
        }

        function attempt() {
            var password = passwordEl && (asking || !requirePassword) ? passwordEl.value : '';
            if (asking && !password) {
                showError((passwordEl && passwordEl.dataset.requiredMsg) || 'Please enter your current password.');
                return;
            }
            hide(errorEl);
            if (typeof config.onConfirm !== 'function') { close(); return; }

            var result = config.onConfirm(password, { showError: showError, showSuccess: showSuccess });
            if (!result || typeof result.then !== 'function') {
                if (result !== false) { close(); }
                return;
            }
            setBusy(true);
            result
                .then(function (shouldClose) { if (shouldClose !== false) { close(); } })
                .catch(showFailure)
                .finally(function () {
                    setBusy(false);
                    // What was disabled lost the focus while the answer was on its way.
                    if (modalEl.classList.contains('show')) { (asking && passwordEl ? passwordEl : modalEl).focus(); }
                });
        }

        submitEl.addEventListener('click', attempt);
        if (requirePassword && passwordEl) {
            function onKey(e) { if (e.key === 'Enter') { e.preventDefault(); attempt(); } }
            function onInput() { passwordEl.classList.remove('is-invalid'); hide(errorEl); }
            passwordEl.addEventListener('keydown', onKey);
            passwordEl.addEventListener('input', onInput);
            modalEl.addEventListener('hidden.bs.modal', function cleanup() {
                passwordEl.removeEventListener('keydown', onKey);
                passwordEl.removeEventListener('input', onInput);
                modalEl.removeEventListener('hidden.bs.modal', cleanup);
            });
        }

        // Opened from inside another modal (the Operations panel, a dynamic
        // modal), the prompt would render under it: same z-index, earlier in the
        // DOM. Raise it and its backdrop as .dlux-modal-stacked in main.css does
        // for the unsaved-changes prompt.
        var stacked = Boolean(document.querySelector('.modal.show:not([data-dlux-confirm-modal])'));
        var opener = document.activeElement;
        modalEl.classList.toggle('dlux-modal-stacked', stacked);
        if (stacked) {
            document.body.classList.add('dlux-modal-stacked-open');
            modalEl.addEventListener('hidden.bs.modal', function unstack() {
                modalEl.removeEventListener('hidden.bs.modal', unstack);
                modalEl.classList.remove('dlux-modal-stacked');
                document.body.classList.remove('dlux-modal-stacked-open');
                // Bootstrap drops `modal-open` when any modal hides; the one
                // underneath is still open.
                var below = document.querySelector('.modal.show');
                if (!below) { return; }
                document.body.classList.add('modal-open');
                // Bootstrap keeps one focus listener per page and this window's replaced the
                // one of the modal underneath: switch that off and on, or Tab leaves it.
                var under = window.bootstrap.Modal.getInstance(below);
                var trap = under && under._focustrap;
                if (trap && typeof trap.activate === 'function' && typeof trap.deactivate === 'function') {
                    trap.deactivate();
                    trap.activate();
                }
                (opener && below.contains(opener) && !opener.disabled ? opener : below).focus({ preventScroll: true });
            });
        }

        if (requirePassword && passwordEl) {
            // On `shown`: Bootstrap focuses the dialog itself when its transition
            // ends, which took the focus back from a field focused any earlier.
            modalEl.addEventListener('shown.bs.modal', function focusPassword() {
                modalEl.removeEventListener('shown.bs.modal', focusPassword);
                if (asking) { passwordEl.focus(); }
            });
        }
        modal.show();
        return modal;
    }

    function whenAsked(send) {
        return send('').then(function (first) {
            var question = first && first.confirm_password;
            var modalEl = document.querySelector('[data-dlux-confirm-modal]');
            if (!question || !modalEl || !window.bootstrap) { return first; }
            return new Promise(function (resolve) {
                var answer = null;
                modalEl.addEventListener('hidden.bs.modal', function () { resolve(answer); }, { once: true });
                dluxConfirmPassword({
                    title: question.title,
                    description: question.description,
                    icon: 'bi-shield-lock',
                    requirePassword: true,
                    onConfirm: function (password) {
                        return send(password).then(function (next) {
                            if (next && next.confirm_password) { throw new Error(next.message); }
                            answer = next;
                        });
                    },
                });
            });
        });
    }

    dluxConfirmPassword.typedLately = typedLately;
    dluxConfirmPassword.whenAsked = whenAsked;
    window.dluxConfirmPassword = dluxConfirmPassword;
})();
