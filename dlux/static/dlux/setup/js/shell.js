/* Setup wizard: shell interactions.
 *
 * Step validation marking, the Enter-key policy, the home-URL fields, the
 * global-search options and the fields that wait for a switch.
 *
 * The Enter policy is the load-bearing part. In a 14-step form, Enter must not
 * submit: it advances the wizard instead — except inside a textarea, where it
 * types a newline, and inside the language editor, where it adds the language
 * being typed. Each branch is a separate way for an operator to lose work.
 *
 * Depends on setup/js/dom.js and setup/js/state.js, in that order.
 */
(function (root) {
    'use strict';

    const {
        dependentReason,
        getNamedField,
        getNamedFieldInputs,
        getNamedFieldValue,
        getSetupStepControls,
        setDependentFieldEnabled,
        t,
        updateSetupStepValidationState
    } = root.DluxSetupDom;

    // The step-validation binding records and caches wizard state, which lives
    // in setup/js/state.js — that must load before this file.
    const { persistSetupFormState, rememberSetupWizardStep } = root.DluxSetup;

    function firstInvalidControlInStep(step) {
        return getSetupStepControls(step).find((field) => {
            if (typeof field.checkValidity !== 'function') return false;
            return !field.checkValidity();
        }) || null;
    }

    // The "include data in search" toggle is open only while global search is enabled
    // (mode !== 'disabled'). The mode is a toggle choice-selector, so its value is the
    // checked radio named titlebar_global_search_mode.
    function startGlobalSearchOptions(dataRow, { signal }) {
        const form = dataRow.closest('form');

        function sync() {
            const mode = getNamedFieldValue(form, 'titlebar_global_search_mode') || 'icon';
            setDependentFieldEnabled(
                dataRow,
                mode !== 'disabled',
                t('global_search_disabled_reason', 'Enable global search to include record data in results.'),
            );
        }

        form.addEventListener('change', (event) => {
            if (event.target && event.target.name === 'titlebar_global_search_mode') sync();
        }, { signal });
        sync();
    }

    function startHomeFields(step, { signal }) {
        const form = step.closest('form');
        const fieldPairs = [
            { discoveredName: 'home_url_discovered', inputName: 'home_url' },
            { discoveredName: 'public_root_url_discovered', inputName: 'public_root_url' },
        ];
        fieldPairs.forEach(({ discoveredName, inputName }) => {
            const routeFields = getNamedFieldInputs(form, discoveredName);
            const urlInput = getNamedField(form, inputName);
            if (!routeFields.length || !urlInput) {
                return;
            }

            const routeSelect = routeFields.find((field) => field.tagName === 'SELECT');
            const routeRadios = routeFields.filter((field) => field.type === 'radio');

            function selectableValues() {
                if (routeSelect) {
                    return new Set(
                        Array.from(routeSelect.options || [])
                            .map((option) => option.value)
                            .filter(Boolean)
                    );
                }
                return new Set(routeRadios.map((field) => field.value).filter(Boolean));
            }

            function syncSelectFromInput() {
                const currentValue = (urlInput.value || '').trim();
                const values = selectableValues();
                if (routeSelect) {
                    routeSelect.value = values.has(currentValue) ? currentValue : '';
                    return;
                }
                routeRadios.forEach((field) => {
                    if (!currentValue && !field.value) {
                        field.checked = true;
                        return;
                    }
                    field.checked = values.has(currentValue) && field.value === currentValue;
                });
            }

            if (routeSelect) {
                routeSelect.addEventListener('change', () => {
                    if (!routeSelect.value) {
                        return;
                    }
                    urlInput.value = routeSelect.value;
                    urlInput.dispatchEvent(new Event('input', { bubbles: true }));
                    urlInput.dispatchEvent(new Event('change', { bubbles: true }));
                }, { signal });
            }

            routeRadios.forEach((field) => {
                field.addEventListener('change', () => {
                    if (!field.checked || !field.value) {
                        return;
                    }
                    urlInput.value = field.value;
                    urlInput.dispatchEvent(new Event('input', { bubbles: true }));
                    urlInput.dispatchEvent(new Event('change', { bubbles: true }));
                }, { signal });
            });

            urlInput.addEventListener('input', syncSelectFromInput, { signal });
            urlInput.addEventListener('change', syncSelectFromInput, { signal });
            syncSelectFromInput();
        });
    }

    function startEnterBehavior(form, { signal }) {
        form.addEventListener('keydown', (event) => {
            if (event.key !== 'Enter' || event.defaultPrevented || event.isComposing) {
                return;
            }
            const target = event.target;
            const tagName = target && target.tagName ? target.tagName.toLowerCase() : '';
            if (tagName === 'textarea' || (target && target.closest && target.closest('button, a[href], summary'))) {
                return;
            }

            const languageEditor = target && target.closest && target.closest('[data-language-catalog-editor]');
            if (languageEditor && target.matches('input, select')) {
                const addButton = languageEditor.querySelector('[data-language-add]');
                if (addButton) {
                    event.preventDefault();
                    addButton.click();
                }
                return;
            }

            const steps = Array.from(form.querySelectorAll('.wizard-step'));
            if (steps.length < 2) {
                return;
            }
            const visibleStepIndex = steps.findIndex((step) => isElementVisible(step));
            const nextButton = form.querySelector('.dlux-btn-next');
            if (visibleStepIndex >= 0 && visibleStepIndex < steps.length - 1 && nextButton && isElementVisible(nextButton)) {
                event.preventDefault();
                nextButton.click();
            }
        }, { signal });
    }

    // Started by main.js, the last module: what the others write while they start is no
    // edit, and a step counts as edited from its first input on.
    function startStepValidation(form, { signal }) {
        let pendingFrame = null;
        const syncSoon = () => {
            if (pendingFrame) return;
            pendingFrame = window.requestAnimationFrame(() => {
                pendingFrame = null;
                updateSetupStepValidationState(form);
            });
        };

        form.addEventListener('input', (event) => {
            const step = event.target && event.target.closest ? event.target.closest('.wizard-step') : null;
            if (step) step.dataset.dluxStepUserEdited = 'true';
            syncSoon();
        }, { signal });
        form.addEventListener('change', (event) => {
            const step = event.target && event.target.closest ? event.target.closest('.wizard-step') : null;
            if (step) step.dataset.dluxStepUserEdited = 'true';
            syncSoon();
        }, { signal });
        form.addEventListener('invalid', syncSoon, { capture: true, signal });
        form.addEventListener('dlux:wizard-step-change', (event) => {
            rememberSetupWizardStep(form, event.detail && event.detail.currentStep);
            syncSoon();
        }, { signal });
        form.querySelectorAll('.dlux-btn-submit').forEach((button) => {
            button.addEventListener('click', (event) => {
                persistSetupFormState(form);
                const firstInvalidStep = updateSetupStepValidationState(form);
                if (firstInvalidStep < 0) return;
                const firstInvalidControl = firstInvalidControlInStep(form.querySelectorAll('.wizard-step')[firstInvalidStep]);
                if (!firstInvalidControl) return;
                event.preventDefault();
                const navItem = form.querySelector(`[data-dlux-wizard-step-target="${firstInvalidStep}"]`);
                if (navItem) navItem.click();
                window.setTimeout(() => {
                    if (typeof firstInvalidControl.reportValidity === 'function') {
                        firstInvalidControl.reportValidity();
                    }
                    if (typeof firstInvalidControl.focus === 'function') {
                        firstInvalidControl.focus({ preventScroll: false });
                    }
                }, 0);
            }, { signal });
        });
        form.addEventListener('submit', (event) => {
            persistSetupFormState(form);
            const firstInvalidStep = updateSetupStepValidationState(form);
            if (firstInvalidStep < 0) return;
            const firstInvalidControl = firstInvalidControlInStep(form.querySelectorAll('.wizard-step')[firstInvalidStep]);
            if (!firstInvalidControl) return;
            event.preventDefault();
            const navItem = form.querySelector(`[data-dlux-wizard-step-target="${firstInvalidStep}"]`);
            if (navItem) navItem.click();
            window.setTimeout(() => {
                if (typeof firstInvalidControl.reportValidity === 'function') {
                    firstInvalidControl.reportValidity();
                }
                if (typeof firstInvalidControl.focus === 'function') {
                    firstInvalidControl.focus({ preventScroll: false });
                }
            }, 0);
        }, { signal });

        updateSetupStepValidationState(form);
    }

    function isElementVisible(element) {
        if (!element) return false;
        return window.getComputedStyle(element).display !== 'none' && window.getComputedStyle(element).visibility !== 'hidden';
    }

    // Greys out a `data-settings-needs-switch="<field>"` while that switch is off.
    function startSwitchDependent(field, { signal }) {
        const form = field.closest('form');
        const toggle = form && getNamedField(form, field.dataset.settingsNeedsSwitch);
        if (!toggle) return;
        const sync = () => setDependentFieldEnabled(field, toggle.checked, dependentReason(toggle));
        toggle.addEventListener('change', sync, { signal });
        sync();
    }

    function setNamedFieldReadonly(form, name, isReadonly) {
        const inputs = getNamedFieldInputs(form, name);
        if (!inputs.length) {
            return;
        }

        const selectorRoot = inputs[0].closest('[data-dlux-selector]');
        if (selectorRoot) {
            selectorRoot.classList.toggle('is-readonly', Boolean(isReadonly));
        }

        inputs.forEach((input) => {
            if (isReadonly) {
                input.setAttribute('tabindex', '-1');
                input.setAttribute('aria-disabled', 'true');
            } else {
                input.removeAttribute('tabindex');
                input.removeAttribute('aria-disabled');
            }
        });
    }

    // Both layouts order their titlebar actions now; the Dropdown layout simply
    // offers fewer of them, because its user shortcuts stay in the hub card.
    const TITLEBAR_ACTIONS_ONLY_KEYS = [
        'profile', 'help', 'users', 'activity', 'reports', 'sections', 'settings', 'auth',
    ];

    function syncTitlebarActionsBuilderVisibility(form) {
        const style = getNamedFieldValue(form, 'titlebar_user_hub_style') || 'dropdown';
        const titlebarActions = style === 'titlebar_actions';
        form.querySelectorAll('[data-titlebar-actions-order-builder]').forEach((builder) => {
            builder.classList.remove('d-none');
            builder.setAttribute('aria-hidden', 'false');
            builder.querySelectorAll('[data-titlebar-action-order-item]').forEach((item) => {
                const key = item.getAttribute('data-action-key');
                const offered = titlebarActions || TITLEBAR_ACTIONS_ONLY_KEYS.indexOf(key) === -1;
                // Hidden, never removed: the stored order keeps every key so
                // switching layouts back restores the arrangement untouched.
                item.classList.toggle('d-none', !offered);
            });
        });
    }

    root.DluxDom.component('[data-dlux-setup-step="homepage"]', startHomeFields);
    root.DluxDom.component('form.dlux-system-setup-form', startEnterBehavior);
    root.DluxDom.component('[data-global-search-data-field]', startGlobalSearchOptions);
    root.DluxDom.component('form.dlux-system-setup-form [data-settings-needs-switch]', startSwitchDependent);

    root.DluxSetup = Object.assign(root.DluxSetup || {}, {
        firstInvalidControlInStep,
        setNamedFieldReadonly,
        startStepValidation,
        syncTitlebarActionsBuilderVisibility
    });
})(typeof window !== 'undefined' ? window : globalThis);
