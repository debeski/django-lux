// Access & Security, Google and Apple: copy buttons for the redirect URIs, and
// the trash icon inside a saved secret's field (first click arms, second removes).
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

    const ARMED_MS = 4000;
    let armed = null;
    let armedTimer = 0;

    function setLook(button, confirm) {
        const label = confirm ? button.dataset.confirmLabel : button.dataset.removeLabel;
        button.classList.toggle('is-armed', confirm);
        button.setAttribute('data-dlux-tooltip', label);
        button.setAttribute('aria-label', label);
        const icon = button.querySelector('i');
        if (icon) icon.className = confirm ? 'bi bi-check-lg' : 'bi bi-trash3';
    }

    // The server renders the icon after its field; it moves inside the field's
    // end, in a wrapper that is the positioning context and nothing else, so the
    // field keeps its own shape and rounding.
    function place(button) {
        if (button.dataset.placed === 'true') return;
        const host = button.previousElementSibling;
        const input = host && host.querySelector('input:not([type="hidden"]), textarea');
        if (!input) return;
        button.dataset.placed = 'true';
        const target = input.closest('.dlux-reveal') || input;
        const wrap = document.createElement('span');
        wrap.className = 'dlux-secret-remove-wrap';
        if (input.tagName === 'TEXTAREA') wrap.classList.add('dlux-secret-remove-wrap--top');
        target.parentNode.insertBefore(wrap, target);
        wrap.appendChild(target);
        wrap.appendChild(button);
        // The input's margins are inside the wrapper: centre on the input itself.
        const centre = () => {
            const box = wrap.getBoundingClientRect();
            const field = input.getBoundingClientRect();
            if (field.height) wrap.style.setProperty('--dlux-secret-remove-center', `${(field.top - box.top + field.height / 2) / window.DluxDom.zoom()}px`);
        };
        centre();
        if (typeof ResizeObserver === 'function') new ResizeObserver(centre).observe(wrap);
    }

    function disarm() {
        window.clearTimeout(armedTimer);
        if (armed) setLook(armed, false);
        armed = null;
    }

    function arm(button) {
        disarm();
        armed = button;
        setLook(button, true);
        armedTimer = window.setTimeout(disarm, ARMED_MS);
        // The tooltip hides on every click; show the new text once this click is over.
        window.setTimeout(() => {
            if (armed === button) button.dispatchEvent(new PointerEvent('pointerover', { bubbles: true }));
        }, 0);
    }

    function status(button, text, failed) {
        const box = button.closest('.mb-3') || button.parentElement;
        let line = box.querySelector('[data-signin-secret-status]');
        if (!line) {
            line = document.createElement('div');
            line.className = 'form-text';
            line.setAttribute('role', 'status');
            line.setAttribute('data-signin-secret-status', '');
            box.appendChild(line);
        }
        line.classList.toggle('text-danger', Boolean(failed));
        line.textContent = text;
    }

    function remove(button) {
        disarm();
        const form = button.closest('form');
        const csrf = form && form.querySelector('[name="csrfmiddlewaretoken"]');
        const meta = document.querySelector('meta[name="csrf-token"]');
        const token = (csrf && csrf.value) || (meta && meta.getAttribute('content')) || '';
        const wrap = button.closest('.dlux-secret-remove-wrap');
        const input = wrap && wrap.querySelector('input, textarea');
        const held = form && form.querySelector('[name="dlux_settings_held"]');
        const sent = held ? { dlux_settings_held: held.value } : {};
        button.disabled = true;
        button.dataset.removing = 'true';
        // The provider's switch may have greyed the field in the meantime.
        const release = () => {
            delete button.dataset.removing;
            button.disabled = Boolean(button.closest('.dlux-dependent-settings.is-disabled'));
        };
        window.dluxConfirmPassword.whenAsked((password) => fetch(button.dataset.signinSecretRemove, {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'X-CSRFToken': token, 'X-Requested-With': 'XMLHttpRequest' },
            body: new URLSearchParams(password ? { ...sent, current_password: password } : sent),
        }).then((response) => response.json()))
            .then((data) => {
                if (!data) {
                    release();
                    return;
                }
                if (!data.ok) throw new Error(data.message);
                if (form) window.DluxSetup.takeSettingsMark(form, data.settings_mark);
                const help = input && document.getElementById(input.getAttribute('aria-describedby') || '');
                if (help) help.textContent = data.help || '';
                button.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
                status(button, data.message || '', false);
                button.remove();
                if (input) input.focus();
            })
            .catch(() => {
                release();
                status(button, button.dataset.failedLabel || '', true);
            });
    }

    document.addEventListener('click', (event) => {
        const copyButton = event.target.closest('[data-signin-copy]');
        if (copyButton) {
            event.preventDefault();
            copy(copyButton);
            return;
        }
        const removeButton = event.target.closest('[data-signin-secret-remove]');
        if (!removeButton) {
            disarm();
            return;
        }
        event.preventDefault();
        if (removeButton.disabled || removeButton.dataset.removing) return;
        if (armed === removeButton) {
            remove(removeButton);
        } else {
            arm(removeButton);
        }
    });

    // Captured, so Escape puts an armed button back without also closing the settings window.
    document.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape' || !armed) return;
        event.stopPropagation();
        disarm();
    }, true);

    document.addEventListener('focusout', (event) => {
        if (armed && event.target === armed && event.isTrusted) disarm();
    });

    const SELECTOR = '[data-signin-secret-remove]';
    document.querySelectorAll(SELECTOR).forEach(place);
    if (window.DluxDom) window.DluxDom.onAdded(SELECTOR, place);
}());
