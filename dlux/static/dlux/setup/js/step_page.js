/* A settings step on a page instead of in the dialog (dlux/setup/step_form.html).
 *
 * Several may stand on one page. Each saves through its own address without a page load and
 * is then drawn again from what is stored, or, when it is refused, from what was sent. The
 * other forms of the page keep what was typed into them. `dlux:settings-step-saved` on the
 * document tells the page (`detail.step`). Leaving the page with something unsaved asks, one
 * form after the other.
 *
 * Depends on setup/js/state.js, system/js/confirm_password.js, system/js/unsaved_guard.js and
 * helpers/dynamic_modal/js/main.js (dluxSendForm), which every signed-in page of base.html loads.
 */
(function (root) {
    'use strict';

    const { t } = root.DluxSetupDom;
    const { forgetSetupFormState, takeSettingsMark } = root.DluxSetup;

    const read = (response) => response.json().catch(() => ({}));

    /** Put the form of `answer` in the place of `form`; it starts its own scripts. */
    function replaceForm(form, answer) {
        const next = new DOMParser().parseFromString(answer.html || '', 'text/html')
            .querySelector('form.dlux-system-setup-form');
        if (!next) return null;
        const fresh = document.importNode(next, true);
        fresh.setAttribute('action', form.getAttribute('action'));
        fresh.dataset.dluxStepPage = form.dataset.dluxStepPage;
        form.replaceWith(fresh);
        return fresh;
    }

    // The line stays while the form is replaced, or a screen reader would not read it out.
    function say(step, text, isError) {
        const line = document.querySelector(`[data-dlux-step-status="${step}"]`);
        if (!line) return;
        line.classList.toggle('text-danger', Boolean(isError));
        line.classList.toggle('text-success', !isError);
        line.textContent = text;
    }

    const saveButton = (form) => form.querySelector('.dlux-btn-submit');

    function firstUnsaved() {
        const guard = root.dluxUnsavedGuard;
        return guard.skipPrompt() ? undefined : Array.from(document.querySelectorAll('form[data-dlux-step-page]')).find(guard.isDirty);
    }

    function startStepPage(form, { signal }) {
        const address = form.getAttribute('action');
        const step = form.dataset.dluxStepPage;
        const guard = root.dluxUnsavedGuard;
        const headers = { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' };
        let saving = null;

        /** Resolves to whether it is stored. */
        async function save(submitter) {
            const body = new FormData(form);
            const hadFocus = form.contains(document.activeElement);
            let shown = form;
            say(step, '');
            submitter.disabled = true;
            // The form is drawn again from the answer: what is typed until then would be lost.
            form.inert = true;
            try {
                const answer = await root.dluxConfirmPassword.whenAsked((password) => {
                    if (password) body.set('current_password', password);
                    return root.dluxSendForm(form, address, body).then(({ data }) => data);
                });
                if (signal.aborted) return false;
                if (answer && answer.success) {
                    forgetSetupFormState(form);
                    takeSettingsMark(form, answer.settings_mark);
                    // It is saved, also when the stored values do not arrive.
                    shown = replaceForm(form, await fetch(address, { headers }).then(read).catch(() => ({}))) || form;
                    say(step, t('settings_step_saved', 'Saved.'));
                    document.dispatchEvent(new CustomEvent('dlux:settings-step-saved', { detail: { step } }));
                    return true;
                }
                // Refused, called off at the password question, or no answer: it is still unsaved.
                const refused = answer && replaceForm(form, answer);
                guard.submitRefused(form, refused);
                // A refused form takes the focus to its first refused setting (setup/js/main.js).
                if (refused) shown = null;
                else if (answer) say(step, answer.error || t('settings_not_saved', 'Not saved'), true);
            } catch (error) {
                guard.submitCalledOff(form);
                say(step, root.dluxNoAnswer(), true);
            } finally {
                submitter.disabled = false;
                form.inert = false;
                // Unless the reader went on elsewhere meanwhile.
                const free = !document.activeElement || document.activeElement === document.body;
                if (shown && hadFocus && free) saveButton(shown)?.focus();
            }
            return false;
        }

        /** Before the page is left in place. */
        function ask({ leave, stay }) {
            let next = stay;
            const asked = guard.prompt({
                form,
                onSave() {
                    next = async () => {
                        saving = null;
                        form.requestSubmit(saveButton(form));
                        if (await saving) leave();
                        else stay();
                    };
                },
                onDiscard() {
                    next = () => {};
                    forgetSetupFormState(form);
                    guard.baseline(form);
                    leave();
                },
                onClosed: () => next(),
            });
            if (!asked) stay();
        }

        // On a page the guard is there before the scripts of the step, which write hidden fields
        // while they start. This one is the last of them.
        if (!form.hasAttribute('data-dlux-refused')) guard.baseline(form);

        // After the check of the fields (setup/js/shell.js), which may have stopped it.
        form.addEventListener('submit', (event) => {
            if (event.defaultPrevented) {
                guard.submitCalledOff(form);
                return;
            }
            event.preventDefault();
            saving = save(event.submitter || saveButton(form));
        }, { signal });
        window.addEventListener('beforeunload', (event) => {
            if (firstUnsaved() === form) event.preventDefault();
        }, { signal });
        document.addEventListener('dlux:page-leave', (event) => {
            if (!event.defaultPrevented && firstUnsaved() === form) ask(event.detail.hold());
        }, { signal });
    }

    root.DluxDom.component('form[data-dlux-step-page]', startStepPage);
})(typeof window !== 'undefined' ? window : globalThis);
