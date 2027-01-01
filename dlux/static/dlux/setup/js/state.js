/* Setup wizard: the form-state cache.
 *
 * The wizard mirrors the form into sessionStorage under
 * `dlux.systemSetupState:<surface>` so a rejected submit does not lose whatever
 * the operator already typed. Session-scoped on purpose: it survives a reload,
 * not a new tab. Written on submit and when the titlebar buttons are reordered —
 * a step change merely records the index in a dataset attribute.
 *
 * The first-run wizard restores it on any load. A settings step, in the dialog or on a page,
 * restores it only onto the form the server refused (`data-dlux-refused`): any
 * other opening must show what is stored, so there the copy is dropped. It can hold
 * typed passwords, so base_head.js also drops it on the next page after a save.
 *
 * This module comes before every step in the `settings` bundle, so they start on the
 * values it put back; setup/js/main.js finishes the restore once all of them run.
 *
 * Covered by tests-e2e/wizard.test.mjs ("submitting caches the form",
 * "a cached state is restored") and tests-e2e/settings_saved_state.test.mjs.
 *
 * Depends on setup/js/dom.js.
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const { getNamedFieldValue, restoreImportedEmailPasswordNotice } = root.DluxSetupDom;

    const SETUP_STATE_KEY_PREFIX = 'dlux.systemSetupState:';

    function applySetupFormStateValues(form, values, options) {
        const config = options && typeof options === 'object' ? options : {};
        const dispatchEvents = Boolean(config.dispatchEvents);
        const fieldsToDispatch = [];
        Object.entries(values || {}).forEach(([name, value]) => {
            const safeName = String(name).replace(/"/g, '\\"');
            const fields = Array.from(form.querySelectorAll(`[name="${safeName}"]`));
            if (!fields.length) {
                return;
            }

            if (fields[0].type === 'radio') {
                fields.forEach((field) => {
                    field.checked = field.value === value;
                });
                if (dispatchEvents) {
                    const checked = fields.find((field) => field.checked);
                    if (checked) {
                        fieldsToDispatch.push({ field: checked, input: false, change: true });
                    }
                }
                return;
            }

            fields.forEach((field) => {
                if (field.type === 'checkbox') {
                    if (Array.isArray(value)) {
                        const allowedValues = value.map((item) => String(item));
                        field.checked = allowedValues.includes(String(field.value));
                    } else {
                        field.checked = Boolean(value);
                    }
                } else if (field.multiple && field.options && Array.isArray(value)) {
                    const selectedValues = value.map((item) => String(item));
                    Array.from(field.options).forEach((option) => {
                        option.selected = selectedValues.includes(String(option.value));
                    });
                } else if (field.type !== 'file') {
                    field.value = value;
                }
                if (dispatchEvents && field.type !== 'file') {
                    fieldsToDispatch.push({ field, input: field.type !== 'checkbox', change: true });
                }
            });
        });
        fieldsToDispatch.forEach(({ field, input, change }) => {
            if (input) {
                field.dispatchEvent(new Event('input', { bubbles: true }));
            }
            if (change) {
                field.dispatchEvent(new Event('change', { bubbles: true }));
            }
        });
    }

    function getSetupStateKey(form) {
        return `${SETUP_STATE_KEY_PREFIX}${resolveSetupStateSurface(form)}`;
    }

    function persistSetupFormState(form) {
        if (!form || !form.classList.contains('dlux-system-setup-form')) {
            return;
        }

        const state = {
            surface: resolveSetupStateSurface(form),
            values: {},
        };
        const currentStep = readSetupWizardCurrentStep(form);
        if (currentStep !== null) {
            state.currentStep = currentStep;
        }

        const fieldsByName = new Map();
        form.querySelectorAll('input[name], select[name], textarea[name]').forEach((field) => {
            if (!field.name || field.name === 'csrfmiddlewaretoken' || field.disabled || field.type === 'file') {
                return;
            }
            if (!fieldsByName.has(field.name)) {
                fieldsByName.set(field.name, []);
            }
            fieldsByName.get(field.name).push(field);
        });

        fieldsByName.forEach((fields, name) => {
            if (!fields.length) {
                return;
            }
            const firstField = fields[0];

            if (firstField.type === 'radio') {
                const checked = fields.find((field) => field.checked);
                if (checked) {
                    state.values[name] = checked.value;
                }
                return;
            }

            if (firstField.type === 'checkbox') {
                if (fields.length === 1) {
                    state.values[name] = Boolean(firstField.checked);
                } else {
                    state.values[name] = fields
                        .filter((field) => field.checked)
                        .map((field) => field.value);
                }
                return;
            }

            if (firstField.multiple && firstField.options) {
                state.values[name] = Array.from(firstField.selectedOptions).map((option) => option.value);
                return;
            }

            state.values[name] = firstField.value;
        });

        sessionStorage.setItem(getSetupStateKey(form), JSON.stringify(state));
    }

    function forgetSetupFormState(form) {
        try {
            sessionStorage.removeItem(getSetupStateKey(form));
        } catch (err) { /* storage is blocked, so there is no copy */ }
    }

    function mayRestoreSetupFormState(form) {
        const oneStep = form.dataset.dluxSingleStepIndex !== undefined || form.closest('.modal');
        return !oneStep || form.hasAttribute('data-dlux-refused');
    }

    function readSetupWizardCurrentStep(form) {
        if (!form) {
            return null;
        }
        const datasetStep = Number(form.dataset.dluxWizardCurrentStep);
        if (Number.isInteger(datasetStep) && datasetStep >= 0) {
            return datasetStep;
        }
        const activeNavItem = form.querySelector('[data-dlux-wizard-step-target].is-active');
        const activeNavStep = activeNavItem ? Number(activeNavItem.getAttribute('data-dlux-wizard-step-target')) : NaN;
        if (Number.isInteger(activeNavStep) && activeNavStep >= 0) {
            return activeNavStep;
        }
        const steps = Array.from(form.querySelectorAll('.wizard-step'));
        const visibleIndex = steps.findIndex((step) => (
            !step.classList.contains('d-none') &&
            step.getAttribute('aria-hidden') !== 'true' &&
            step.style.display !== 'none'
        ));
        return visibleIndex >= 0 ? visibleIndex : null;
    }

    function rememberSetupWizardStep(form, step) {
        const resolvedStep = Number(step);
        if (!form || !Number.isInteger(resolvedStep) || resolvedStep < 0) {
            return;
        }
        form.dataset.dluxWizardCurrentStep = String(resolvedStep);
    }

    function resolveSetupStateSurface(form) {
        const action = form && form.getAttribute ? (form.getAttribute('action') || '') : '';
        try {
            const url = new URL(action || window.location.href, window.location.origin);
            return `${url.pathname}${url.search}`;
        } catch (err) {
            return `${window.location.pathname}${window.location.search}`;
        }
    }

    function readSetupState(form) {
        try {
            return parseJson(sessionStorage.getItem(getSetupStateKey(form)), null);
        } catch (err) {
            return null;
        }
    }

    function rememberStateStep(form, state) {
        const step = Number(state.currentStep);
        if (!Number.isInteger(step) || step < 0) return;
        rememberSetupWizardStep(form, step);
        form.dataset.dluxWizardInitialStep = String(step);
    }

    function restoreSetupFormState(form) {
        if (!mayRestoreSetupFormState(form)) {
            forgetSetupFormState(form);
            return;
        }
        const state = readSetupState(form);
        if (!state || state.surface !== resolveSetupStateSurface(form) || !state.values || typeof state.values !== 'object') {
            return;
        }
        if ((state.values.settings_import_id || '') !== (getNamedFieldValue(form, 'settings_import_id') || '')) {
            // Typed in the wizard of another settings file, or of none.
            forgetSetupFormState(form);
            return;
        }

        applySetupFormStateValues(form, state.values);
        form.__dluxPendingSetupState = state;
        rememberStateStep(form, state);
        restoreImportedEmailPasswordNotice(form);
    }

    /** A form that stays open after something of it was stored goes on with the mark of what is stored now. */
    function takeSettingsMark(form, mark) {
        const held = form.querySelector('input[name="dlux_settings_held"]');
        if (held && mark) held.value = mark;
    }

    root.DluxDom.component('form.dlux-system-setup-form', restoreSetupFormState);

    root.DluxSetup = Object.assign(root.DluxSetup || {}, {
        applySetupFormStateValues,
        forgetSetupFormState,
        persistSetupFormState,
        rememberSetupWizardStep,
        rememberStateStep,
        takeSettingsMark
    });
})(typeof window !== 'undefined' ? window : globalThis);
