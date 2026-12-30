/* Setup wizard: where the theme picker may sit.
 *
 * The sidebar toolbar can only host the theme picker while it exists. Turning the
 * sidebar or its toolbar off makes that option unchoosable and moves the selection to
 * the titlebar, which is what the server would resolve anyway.
 *
 * Depends on setup/js/dom.js.
 */
(function (root) {
    'use strict';

    const { readOtherStepSwitch } = root.DluxSetupDom;

    const SIDEBAR_SWITCHES = ['sidebar_enabled', 'sidebar_enable_toolbar'];

    function startThemePickerPlace(holder, { signal }) {
        const form = holder.closest('form');
        const step = holder.closest('[data-dlux-setup-step]');
        const sidebarInput = holder.querySelector('.dlux-choice-option__input[value="sidebar_toolbar"]');
        const titlebarInput = holder.querySelector('.dlux-choice-option__input[value="titlebar"]');

        function sync() {
            const hostable = SIDEBAR_SWITCHES.every((name) => readOtherStepSwitch(form, name, step));
            holder.setAttribute('data-sidebar-hostable', hostable ? 'true' : 'false');
            if (!sidebarInput) {
                return;
            }
            sidebarInput.disabled = !hostable;
            const option = sidebarInput.closest('[data-dlux-selector-option]');
            if (option) {
                option.classList.toggle('is-disabled', !hostable);
            }
            if (!hostable && sidebarInput.checked && titlebarInput) {
                titlebarInput.checked = true;
                titlebarInput.dispatchEvent(new Event('change', { bubbles: true }));
            }
        }

        form.addEventListener('change', ({ target }) => {
            if (SIDEBAR_SWITCHES.includes(target.name)) sync();
        }, { signal });
        sync();
    }

    root.DluxDom.component('[data-theme-picker-location]', startThemePickerPlace);
})(typeof window !== 'undefined' ? window : globalThis);
