/* DluxInspectorFields: the fields that builders on DluxInspectorShell share.
 *
 *   DluxInspectorFields.names({ languages, labels, placeholder, onChange })
 *       one text field per language; onChange(labels) gets the names that are filled in.
 *   DluxInspectorFields.icon({ picker, holder, value, fallback, signal })
 *       borrows the page's icon picker; `.field(id, icon, onChange)` is its field.
 *
 * Contract: docs/ui-integration.md, "Fields that builders share".
 */
(function (root) {
    'use strict';

    function names({ languages, labels, placeholder, onChange }) {
        const listed = Object.entries(languages && typeof languages === 'object' ? languages : {});
        let current = { ...(labels || {}) };
        return (listed.length ? listed : [['en', { name: 'en' }]]).map(([rawCode, language]) => {
            const code = String(rawCode).toLowerCase();
            return {
                id: `label-${code}`,
                type: 'text',
                label: `${(language && (language.name || language.label)) || code} (${code})`,
                value: current[code] || '',
                placeholder: placeholder || '',
                commitOn: 'input',
                onInput: ({ value }) => {
                    const name = String(value || '').trim();
                    current = { ...current };
                    if (name) current[code] = name;
                    else delete current[code];
                    onChange(current);
                },
            };
        });
    }

    /** `value` is the hidden input the picker writes to; `fallback` what an emptied box stands for. */
    function icon({ picker, holder, value, fallback = '', signal }) {
        const input = picker && picker.querySelector('[data-icon-input]');
        const preview = picker && picker.querySelector('[data-icon-preview]');
        const placeholder = (picker && picker.getAttribute('data-icon-default')) || 'bi-tag';
        let report = null;
        const clean = (name) => String(name || '').trim() || fallback;

        if (value) value.addEventListener('input', () => { if (report) report(clean(value.value)); }, { signal });

        function show(current) {
            const shown = clean(current);
            if (value) value.value = shown;
            if (input) input.value = shown;
            if (!preview) return;
            preview.className = `bi ${shown || placeholder}`;
            preview.classList.toggle('dlux-icon-picker-preview--empty', !shown);
        }

        return {
            field: (id, current, onChange) => ({
                id,
                type: 'custom',
                render: () => {
                    if (!picker) return null;
                    show(current);
                    report = onChange;
                    return {
                        node: picker,
                        cleanup: () => {
                            report = null;
                            if (holder && picker.parentNode !== holder) holder.append(picker);
                        },
                    };
                },
            }),
        };
    }

    root.DluxInspectorFields = { names, icon };
})(typeof window !== 'undefined' ? window : globalThis);
