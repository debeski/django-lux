/* Setup wizard: theme and font pickers.
 *
 * Depends on setup/js/dom.js.
 */
(function (root) {
    'use strict';

    const { getNamedField } = root.DluxSetupDom;

    function startThemePicker(picker, { signal }) {
        const form = picker.closest('form');
        const input = form && getNamedField(form, 'default_theme');
        if (!input) return;

        const options = Array.from(picker.querySelectorAll('[data-setup-theme-choice]'));
        const allowToggleContainers = Array.from(picker.querySelectorAll('[data-setup-theme-allow-toggle]'));
        const allowedCheckboxes = Array.from(picker.querySelectorAll('[data-setup-theme-allowed]'));

        function getAllowedThemes() {
            return allowedCheckboxes
                .filter((checkbox) => checkbox.checked)
                .map((checkbox) => checkbox.getAttribute('data-setup-theme-allowed'));
        }

        function syncActive() {
            const allowedThemes = getAllowedThemes();
            if (!allowedThemes.length && allowedCheckboxes.length) {
                allowedCheckboxes[0].checked = true;
            }
            const resolvedAllowedThemes = getAllowedThemes();
            const activeTheme = resolvedAllowedThemes.includes(input.value) ? input.value : (resolvedAllowedThemes[0] || 'light');
            input.value = activeTheme;
            allowedCheckboxes.forEach((checkbox) => {
                const theme = checkbox.getAttribute('data-setup-theme-allowed');
                const isLocked = checkbox.checked && resolvedAllowedThemes.length === 1;
                checkbox.setAttribute('aria-disabled', isLocked ? 'true' : 'false');
                const container = checkbox.closest('[data-theme-option]');
                if (!container) {
                    return;
                }
                const isAllowed = resolvedAllowedThemes.includes(theme);
                const isDefault = theme === activeTheme;
                container.classList.toggle('is-locked', isLocked);
                container.classList.toggle('opacity-50', !isAllowed);
                container.classList.toggle('is-default', isDefault);
                const button = container.matches('[data-setup-theme-choice]')
                    ? container
                    : container.querySelector('[data-setup-theme-choice]');
                const preview = container.querySelector('.theme-preview[data-theme]');
                if (button) {
                    button.setAttribute('aria-pressed', isDefault ? 'true' : 'false');
                }
                if (preview) {
                    preview.classList.toggle('active', isDefault);
                }
            });
        }

        function previewTheme() {
            root.DluxSetupPreview.applySystemSettingsPreview(form);
        }

        function isThemeAllowControlTarget(target) {
            return Boolean(
                target &&
                target.closest &&
                target.closest('[data-setup-theme-allowed], [data-setup-theme-allowed-control]')
            );
        }

        function isThemeDefaultControlTarget(target) {
            return Boolean(
                target &&
                target.closest &&
                target.closest('[data-setup-theme-choice]')
            );
        }

        function setDefaultThemeFromOption(option) {
            const theme = option.getAttribute('data-setup-theme-choice') || 'light';
            const checkbox = picker.querySelector(`[data-setup-theme-allowed="${theme}"]`);
            if (checkbox && !checkbox.checked) {
                checkbox.checked = true;
                checkbox.dispatchEvent(new Event('change', { bubbles: true }));
            }
            input.value = theme;
            input.dispatchEvent(new Event('change', { bubbles: true }));
            syncActive();
            previewTheme();
        }

        function toggleAllowedThemeFromContainer(container) {
            const theme = container.getAttribute('data-setup-theme-allow-toggle') || '';
            if (!theme) return;
            const checkbox = picker.querySelector(`[data-setup-theme-allowed="${theme}"]`);
            if (!checkbox) return;
            if (checkbox.checked && getAllowedThemes().length === 1) {
                return;
            }
            const previousTheme = input.value;
            checkbox.checked = !checkbox.checked;
            checkbox.dispatchEvent(new Event('change', { bubbles: true }));
            if (previousTheme !== input.value) {
                input.dispatchEvent(new Event('change', { bubbles: true }));
                previewTheme();
            }
        }

        options.forEach((option) => {
            option.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                setDefaultThemeFromOption(option);
            }, { signal });
            option.addEventListener('keydown', (event) => {
                if (!['Enter', ' '].includes(event.key)) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                option.click();
            }, { signal });
        });

        allowToggleContainers.forEach((container) => {
            container.addEventListener('click', (event) => {
                if (isThemeAllowControlTarget(event.target) || isThemeDefaultControlTarget(event.target)) {
                    return;
                }
                event.preventDefault();
                toggleAllowedThemeFromContainer(container);
            }, { signal });
        });

        allowedCheckboxes.forEach((checkbox) => {
            checkbox.addEventListener('click', (event) => {
                event.stopPropagation();
                if (checkbox.checked && getAllowedThemes().length === 1) {
                    event.preventDefault();
                }
            }, { signal });
            checkbox.addEventListener('change', () => {
                const previousTheme = input.value;
                if (!getAllowedThemes().length) {
                    checkbox.checked = true;
                }
                syncActive();
                if (previousTheme !== input.value) {
                    input.dispatchEvent(new Event('change', { bubbles: true }));
                    previewTheme();
                }
            }, { signal });
        });

        syncActive();
    }

    function startFontPicker(picker, { signal }) {
        const allowedCheckboxes = Array.from(picker.querySelectorAll('[data-setup-font-allowed]'));

        allowedCheckboxes.forEach((checkbox) => {
            checkbox.addEventListener('change', () => {
                const container = checkbox.closest('[data-font-option]');
                if (container) {
                    container.classList.toggle('opacity-50', !checkbox.checked);
                }
            }, { signal });
            // Initial state
            const container = checkbox.closest('[data-font-option]');
            if (container) {
                container.classList.toggle('opacity-50', !checkbox.checked);
            }
        });
    }

    root.DluxDom.component('[data-setup-theme-picker]', startThemePicker);
    root.DluxDom.component('[data-setup-font-picker]', startFontPicker);
})(typeof window !== 'undefined' ? window : globalThis);
