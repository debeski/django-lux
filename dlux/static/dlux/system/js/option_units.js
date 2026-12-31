/* A person's own settings (dlux/option_units.py), each bound to its markup by the
 * `data-option-unit` it carries. They work on any page that draws them, start when the
 * markup arrives and end with it (DluxDom.component, base/js/lazy.js).
 */
(function () {
    'use strict';

    const component = window.DluxDom.component;
    const unit = (name, start) => component(`[data-option-unit="option:${name}"]`, start);

    function save(preferences, { remember = true } = {}) {
        if (remember && window.USER_PREFS) Object.assign(window.USER_PREFS, preferences);
        return Promise.resolve(window.updatePreferences?.(preferences)).then((saved) => {
            if (!saved) window.showToast?.(window.dluxString('pins_not_saved', 'The change was not saved. Try again.'), 'error');
            return saved;
        });
    }

    /** Says so only once the server has kept the choice. */
    function saveAndSay(preferences, message, options) {
        save(preferences, options).then((saved) => { if (saved) window.showToast?.(message, 'success'); });
    }

    /* A list of choices, one of them on. `apply(value)` shows the choice on the page;
     * `atStart` does so for the one in force too. */
    function choices(name, { attribute, preference, fallback, apply = () => {}, atStart = false }) {
        unit(name, (root) => {
            const options = Array.from(root.querySelectorAll(`[${attribute}]`));
            const show = (value) => options.forEach((option) => {
                const on = option.getAttribute(attribute) === value;
                option.classList.toggle('is-active', on);
                option.setAttribute('aria-pressed', String(on));
            });
            const current = window.USER_PREFS?.[preference]
                || options.find((option) => option.classList.contains('is-active'))?.getAttribute(attribute)
                || fallback;
            show(current);
            if (atStart) apply(current);
            options.forEach((option) => option.addEventListener('click', () => {
                const value = option.getAttribute(attribute) || fallback;
                show(value);
                apply(value);
                save({ [preference]: value });
            }));
        });
    }

    choices('table-density', { attribute: 'data-table-density', preference: 'table_density', fallback: 'balanced' });
    choices('sidebar-density', {
        attribute: 'data-sidebar-density', preference: 'sidebar_density', fallback: 'balanced',
        apply: (density) => document.getElementById('sidebar')?.setAttribute('data-sidebar-density', density),
    });
    choices('form-density', {
        attribute: 'data-form-density', preference: 'form_density', fallback: 'balanced', atStart: true,
        apply: (density) => { document.body.dataset.dluxFormDensity = density; },
    });
    choices('modal-size', {
        attribute: 'data-modal-size', preference: 'modal_size', fallback: 'standard', atStart: true,
        apply: (size) => { document.body.dataset.dluxModalSize = size; },
    });
    choices('navbar-mode', {
        attribute: 'data-navbar-mode', preference: 'navbar_mode', fallback: 'hierarchy',
        apply: (mode) => window.setNavbarMode?.(mode),
    });
    // The theme and the language show their own choice (setTheme, setLanguage).
    unit('theme', (root) => {
        root.querySelectorAll('button[data-theme]').forEach((element) => element.addEventListener('click', () => {
            const theme = element.getAttribute('data-theme');
            window.setTheme?.(theme);
            save({ theme }, { remember: false });
        }));
    });
    unit('language', (root) => {
        root.querySelectorAll('[data-lang]').forEach((element) => element.addEventListener('click', () => {
            window.setLanguage?.(element.getAttribute('data-lang'));
        }));
    });
    unit('typography', (root) => {
        const options = Array.from(root.querySelectorAll('[data-font]'));
        options.forEach((option) => option.addEventListener('click', () => {
            options.forEach((other) => {
                other.classList.toggle('is-active', other === option);
                other.setAttribute('aria-pressed', String(other === option));
            });
            const font = option.getAttribute('data-font');
            const family = window.DLUX_FONT_FAMILIES?.[font];
            if (family) document.documentElement.style.setProperty('--dlux-main-font', `'${family}', sans-serif`);
            save({ font }, { remember: false });
        }));
    });

    // Choosing a page saves at once, like the theme.
    unit('landing-page', (root) => {
        const group = root.querySelector('[data-user-home-url-group]');
        group?.addEventListener('change', (event) => {
            // A radio button, or the list of a row in Compact.
            const field = event.target.closest('[name="user_home_url"]');
            if (!field || (field.type === 'radio' && !field.checked)) return;
            saveAndSay({ user_home_url: (field.value || '').trim() }, group.dataset.savedMessage || 'Saved', { remember: false });
        });
    });

    component('[data-option-unit] .accessibility-switch', (input) => {
        const mode = input.getAttribute('data-accessibility');
        input.checked = document.documentElement.classList.contains(`accessibility-${mode}`);
        input.addEventListener('change', () => window.setAccessibilityMode?.(mode));
    });

    // Assisted entry: two independent preferences, mirrored by the inline controls the
    // assisted-entry helper renders on supporting forms.
    const ASSIST_DEFAULTS = { autofill_from_related: true, sticky_forms: false, second_label_suggestions: true };
    component('[data-option-unit] [data-assist-pref]', (toggle) => {
        const key = toggle.getAttribute('data-assist-pref');
        const stored = window.USER_PREFS || {};
        toggle.checked = Object.prototype.hasOwnProperty.call(stored, key) ? Boolean(stored[key]) : ASSIST_DEFAULTS[key];
        toggle.addEventListener('change', () => {
            saveAndSay({ [key]: toggle.checked }, toggle.checked ? toggle.dataset.enabledMessage : toggle.dataset.disabledMessage);
        });
    });
})();
