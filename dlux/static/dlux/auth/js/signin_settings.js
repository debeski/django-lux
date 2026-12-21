// Access & Security, Google and Apple: copy buttons for the redirect URIs, and
// the trash button that removes a saved secret (first click arms, second removes).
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
        button.classList.toggle('btn-danger', confirm);
        button.classList.toggle('btn-outline-danger', !confirm);
        button.setAttribute('data-dlux-tooltip', label);
        button.setAttribute('aria-label', label);
        const icon = button.querySelector('i');
        if (icon) icon.className = confirm ? 'bi bi-check-lg' : 'bi bi-trash3 text-danger';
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
            if (armed === button) button.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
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
        const group = button.closest('.input-group');
        const input = group && group.querySelector('input, textarea');
        button.disabled = true;
        fetch(button.dataset.signinSecretRemove, {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'X-CSRFToken': token, 'X-Requested-With': 'XMLHttpRequest' },
        })
            .then((response) => (response.ok ? response.json() : Promise.reject(response)))
            .then((data) => {
                const help = input && document.getElementById(input.getAttribute('aria-describedby') || '');
                if (help) help.textContent = data.help || '';
                button.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
                status(button, data.message || '', false);
                button.remove();
                if (input) input.focus();
            })
            .catch(() => {
                button.disabled = false;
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
        if (removeButton.disabled) return;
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
}());
