/* Setup wizard: the form as a whole.
 *
 * Every module starts with the markup it belongs to (`DluxDom.component()`) and ends
 * with it, in the order of the `settings` bundle: setup/js/state.js first puts back what
 * was typed before a reload or a refused save, the steps start on those values, and this
 * module, the last one, tells them so and answers the wizard
 * (helpers/wizard/js/main.js) which step to open.
 *
 * Depends on every module above it in the `settings` bundle.
 */
(function (root) {
    'use strict';

    const {
        getNamedFieldInputs,
        getSetupStepControls,
        restoreImportedEmailPasswordNotice,
        stepHasRenderedServerError,
        stepHasValidationError,
        updateSetupStepValidationState
    } = root.DluxSetupDom;
    const {
        applySetupFormStateValues,
        forgetSetupFormState,
        rehydrateSetupLanguageEditors,
        rememberStateStep,
        startStepValidation,
        syncTranslationOverrides
    } = root.DluxSetup;
    const { applySystemSettingsPreview } = root.DluxSetupPreview;

    const SETTING = '[data-dlux-settings-toggle-field], [data-dlux-email-toggle-field], [id^="div_id_"], .dlux-settings-block';

    /** Tell the running steps about the values that were put back, once the wizard is there. */
    function finishSetupFormStateRestore(form, state) {
        rememberStateStep(form, state);
        applySetupFormStateValues(form, state.values, { dispatchEvents: true });
        rehydrateSetupLanguageEditors(form);
        restoreImportedEmailPasswordNotice(form);
        syncTranslationOverrides(form);
        applySystemSettingsPreview(form);
        forgetSetupFormState(form);
        delete form.__dluxPendingSetupState;
        // Putting the values back is no edit: what the server refused still stands.
        form.querySelectorAll('.wizard-step').forEach((step) => delete step.dataset.dluxStepUserEdited);
        openFirstRefusedStep(form);
    }

    function openFirstRefusedStep(form) {
        updateSetupStepValidationState(form);
        const refused = Array.from(form.querySelectorAll('.wizard-step')).findIndex(stepHasRenderedServerError);
        const navItem = form.querySelector(`[data-dlux-wizard-step-target="${refused}"]`);
        if (navItem) navItem.click();
    }

    // The setting of a refused field, for the reader: the control itself, or the section that
    // holds the editor of a hidden one.
    function refusedSetting(form, name) {
        const controls = getNamedFieldInputs(form, name);
        const control = controls.find((input) => input.checked) || controls[0];
        if (!control) return null;
        const hidden = control.type === 'hidden';
        return control.closest(hidden ? '.dlux-settings-section' : SETTING) || (hidden ? null : control);
    }

    // The visible control of a setting, or the setting itself where all of it is locked.
    function takeFocus(setting) {
        const open = getSetupStepControls(setting);
        const target = open.find((input) => input.checked && input.type === 'radio') || open[0] || setting;
        if (target === setting && !setting.hasAttribute('tabindex')) setting.tabIndex = -1;
        target.focus({ preventScroll: true });
    }

    // The reasons are beside Save too, but the setting may be far from there.
    function showFirstRefusedSetting(form) {
        const step = Array.from(form.querySelectorAll('.wizard-step')).find((one) => one.offsetParent !== null);
        const names = (form.querySelector('[data-dlux-refused-fields]')?.dataset.dluxRefusedFields || '').split(' ');
        if (!step) return;
        const settings = names.filter(Boolean).map((name) => refusedSetting(form, name));
        step.querySelectorAll('.invalid-feedback').forEach((error) => settings.push(error.closest(SETTING)));
        const first = settings.filter((setting) => setting && step.contains(setting) && setting.offsetParent !== null)
            .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))[0];
        if (!first) return;
        takeFocus(first);
        first.scrollIntoView({ block: first.offsetHeight > window.innerHeight / 2 ? 'start' : 'center' });
    }

    // Full-page setup only: lift the wizard action bar out of the scroll body into
    // the pinned footer row, so the body scrolls between the fixed nav and footer
    // (mirrors how the dynamic modal relocates actions into its sticky footer).
    function relocateSetupFooter(form) {
        const footer = form.querySelector('[data-dlux-setup-footer]');
        const actions = footer && form.querySelector('.dlux-setup-scroll .dlux-setup-wizard-actions');
        if (actions) footer.appendChild(actions);
    }

    function startSetupForm(form, { signal }) {
        relocateSetupFooter(form);
        const state = form.__dluxPendingSetupState;
        // The second for the project's own settings in the first setup, which are other forms.
        const refused = form.querySelector('[data-dlux-refused-fields]')
            || Array.from(form.querySelectorAll('.wizard-step')).some(stepHasRenderedServerError);
        if (!state && !refused) return;
        const show = () => window.requestAnimationFrame(() => {
            if (!signal.aborted) showFirstRefusedSetting(form);
        });
        window.requestAnimationFrame(() => {
            if (signal.aborted) return;
            if (state) finishSetupFormStateRestore(form, state);
            if (!refused) return;
            // The wizard opens the step first; it says so once.
            if (!form.querySelector('.dlux-btn-next') || form.dataset.dluxWizardBound === 'true') show();
            else form.addEventListener('dlux:wizard-step-change', show, { once: true, signal });
        });
    }

    root.__dluxGetWizardInitialStep = function (container) {
        const form = (container && container.matches && container.matches('form.dlux-system-setup-form'))
            ? container
            : container && container.querySelector
                ? container.querySelector('form.dlux-system-setup-form')
                : null;
        if (!form) return null;
        const refused = Array.from(form.querySelectorAll('.wizard-step')).findIndex(stepHasValidationError);
        return refused < 0 ? null : refused;
    };

    root.DluxDom.component('form.dlux-system-setup-form', startStepValidation);
    root.DluxDom.component('form.dlux-system-setup-form', startSetupForm);
})(typeof window !== 'undefined' ? window : globalThis);
