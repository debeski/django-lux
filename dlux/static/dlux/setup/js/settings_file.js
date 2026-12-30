/* The first setup's settings file: sending it, taking it back and what the page says about it.
 *
 * The server reads the file, holds it and draws the whole wizard from it
 * (`system_setup_view`), so no list of settings lives here.
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const {
        getNamedFieldInputs,
        getNamedFieldValue,
        t
    } = root.DluxSetupDom;
    const {
        firstInvalidControlInStep
    } = root.DluxSetup;

    // The file input itself is clipped away; its drop zone shows the focus and opens on Enter.
    function importDropZone(input) {
        return input.closest('[data-dlux-file-widget]')?.querySelector('[data-dlux-file-drop]') || input;
    }

    function startFileInput(input, { signal }) {
        const form = input.closest('form');
        if (!form) return;
        input.addEventListener('change', () => {
            const file = input.files && input.files[0];
            if (!file) return;
            sendSetupImport(form, 'settings_import_file', file).catch((error) => {
                showSetupImportError(form, error.message);
                // The refused file must not go out with the finished form.
                input.value = '';
                input.dispatchEvent(new Event('change', { bubbles: true }));
                importDropZone(input).focus();
            });
        }, { signal });
        welcomeSetupImport(form, input);
    }

    // The card of a file the server holds.
    function startLoadedFile(card, { signal }) {
        const form = card.closest('form');
        const discard = card.querySelector('[data-settings-import-discard]');
        if (discard) {
            discard.addEventListener('click', () => {
                sendSetupImport(form, 'settings_import_discard', '1').catch((error) => {
                    showSetupImportError(form, error.message);
                    discard.focus();
                });
            }, { signal });
        }
        card.querySelectorAll('[data-settings-import-open]').forEach((button) => {
            button.addEventListener('click', () => openSetupField(form, button.dataset.settingsImportOpen), { signal });
        });
    }

    function openSetupField(form, name) {
        const field = getNamedFieldInputs(form, name)[0];
        const step = field && field.closest('.wizard-step');
        const index = Array.from(form.querySelectorAll('.wizard-step')).indexOf(step);
        const navItem = form.querySelector(`[data-dlux-wizard-step-target="${index}"]`);
        if (!navItem) return;
        navItem.click();
        window.setTimeout(() => field.focus(), 0);
    }

    function showSetupImportError(form, message) {
        const box = form.querySelector('[data-settings-import-error]');
        if (!box) return;
        box.textContent = message;
        box.classList.toggle('d-none', !message);
    }

    // What is typed or pressed before the wizard is drawn again belongs to the one
    // without the file, so the form takes nothing meanwhile.
    function setSetupImportBusy(form, busy) {
        form.inert = busy;
        const note = form.querySelector('[data-settings-import-busy]');
        if (note) note.classList.toggle('d-none', !busy);
        const status = document.querySelector('[data-settings-import-status]');
        if (status) status.textContent = busy ? t('system_setup_import_loading', 'Loading the file…') : '';
    }

    const SETUP_IMPORT_SENT = 'dlux.setupImportSent';

    async function sendSetupImport(form, name, value) {
        const body = new FormData();
        body.append(name, value);
        showSetupImportError(form, '');
        setSetupImportBusy(form, true);
        try {
            const response = await fetch(window.location.href, {
                method: 'POST',
                body,
                credentials: 'same-origin',
                headers: {
                    'X-CSRFToken': getNamedFieldValue(form, 'csrfmiddlewaretoken'),
                    'X-Requested-With': 'XMLHttpRequest',
                },
            }).catch(() => null);
            if (!response) {
                throw new Error(t('system_setup_import_failed', 'The file could not be loaded. Check the connection and try again.'));
            }
            // Signed out, or setup was finished elsewhere: the server says where to go.
            if (!response.redirected) {
                const answer = await response.json().catch(() => null);
                if (!answer || !answer.ok) {
                    throw new Error((answer && answer.message)
                        || t('system_setup_import_reload', 'The file could not be loaded. Reload the page and try again.'));
                }
                try {
                    sessionStorage.setItem(SETUP_IMPORT_SENT, JSON.stringify([name, getNamedFieldValue(form, 'settings_import_id') || '']));
                } catch (err) { /* storage is blocked: only the greeting is lost */ }
            }
        } catch (error) {
            setSetupImportBusy(form, false);
            throw error;
        }
        window.location.replace(window.location.pathname + window.location.search);
    }

    // The page was drawn again for a file: say how that went and put the focus there.
    function welcomeSetupImport(form, input) {
        let sent = null;
        try {
            sent = parseJson(sessionStorage.getItem(SETUP_IMPORT_SENT), null);
            sessionStorage.removeItem(SETUP_IMPORT_SENT);
        } catch (err) { return; }
        if (!sent) return;
        const [name, before] = sent;
        const card = form.querySelector('[data-settings-import-loaded]');
        // Every file the server keeps has an id of its own.
        if (name === 'settings_import_file' && (!card || getNamedFieldValue(form, 'settings_import_id') === before)) {
            showSetupImportError(form, t(
                'system_setup_import_not_kept',
                'The server did not keep the file, so setup goes on without it. Try a smaller file, or import it from Options after setup.'
            ));
        }
        window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
            const refused = form.querySelector('.wizard-step.dlux-setup-step-has-error');
            const target = refused ? firstInvalidControlInStep(refused) : card || (input && importDropZone(input));
            if (target) target.focus();
        }));
    }

    root.DluxDom.component('form.dlux-system-setup-form [data-settings-import-file]', startFileInput);
    root.DluxDom.component('[data-settings-import-loaded]', startLoadedFile);
})(typeof window !== 'undefined' ? window : globalThis);
