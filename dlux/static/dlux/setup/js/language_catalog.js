/* Setup wizard: the language catalog and the system name of each language.
 *
 * One change of the catalog reaches three places: the hidden `languages` field, the
 * name rows of the Branding step and the columns of the translation table.
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const {
        normalizeLanguageCode
    } = root.DluxSetupModel;
    const {
        getNamedFieldValue
    } = root.DluxSetupDom;
    const {
        createLanguageRow,
        createSystemNameRow,
        findSystemNameRow,
        readSystemNames,
        syncTranslationColumns,
        syncTranslationOverrides
    } = root.DluxSetup;
    const {
        applySystemSettingsPreview
    } = root.DluxSetupPreview;

    function syncLanguageCatalog(form) {
        if (!form) return;
        const languagesField = form.querySelector('[name="languages"]');
        const namesField = form.querySelector('[name="system_names"]');
        const defaultField = form.querySelector('[name="default_language"]');
        const languages = {};
        let fallbackLanguage = 'en';
        form.querySelectorAll('[data-language-row]').forEach((row, index) => {
            const code = normalizeLanguageCode(row.dataset.languageCode);
            if (!code) return;
            if (index === 0) fallbackLanguage = code;
            const nameInput = row.querySelector('[data-language-name]');
            const dirInput = row.querySelector('[data-language-dir]');
            const flagInput = row.querySelector('[data-language-flag]');
            const defaultInput = row.querySelector('[data-language-default]');
            languages[code] = {
                name: String(nameInput && nameInput.value ? nameInput.value : code).trim() || code,
                dir: dirInput && dirInput.value === 'rtl' ? 'rtl' : 'ltr',
                flag: String(flagInput && flagInput.value ? flagInput.value : '').trim()
            };
            if (defaultInput && defaultInput.checked) {
                fallbackLanguage = code;
            }
        });
        syncSystemNameRows(form, languages);
        const systemNames = readSystemNames(form);
        if (languagesField) languagesField.value = JSON.stringify(languages);
        // Only Branding renders the name rows; elsewhere they read as empty.
        if (namesField && form.querySelector('[data-system-name-list]')) namesField.value = JSON.stringify(systemNames);
        if (defaultField) {
            defaultField.value = fallbackLanguage;
        }
        syncTranslationColumns(form, languages);
        syncTranslationOverrides(form);
        applySystemSettingsPreview(form);
    }

    function ensureSystemNameRow(form, code, label, value) {
        const list = form && form.querySelector('[data-system-name-list]');
        if (!list || !code) return null;
        let row = findSystemNameRow(form, code);
        if (!row) {
            row = createSystemNameRow(code, label, value);
            list.appendChild(row);
        }
        const labelTarget = row.querySelector('.dlux-system-name-row__label');
        if (labelTarget) {
            labelTarget.textContent = label || code;
        }
        return row;
    }

    function syncSystemNameRows(form, languages) {
        if (!form || !languages) return;
        Object.entries(languages).forEach(([code, payload]) => {
            ensureSystemNameRow(form, code, payload && payload.name ? payload.name : code, '');
        });
        form.querySelectorAll('[data-system-name-row]').forEach((row) => {
            const code = normalizeLanguageCode(row.dataset.languageCode);
            if (code && !languages[code]) {
                row.remove();
            }
        });
    }

    function syncSystemNamesField(form) {
        if (!form) return;
        const namesField = form.querySelector('[name="system_names"]');
        if (namesField) namesField.value = JSON.stringify(readSystemNames(form));
        applySystemSettingsPreview(form);
    }

    function startSystemNames(editor, { signal }) {
        const form = editor.closest('form');
        if (!form) return;
        const write = () => syncSystemNamesField(form);
        ['input', 'change'].forEach((type) => editor.addEventListener(type, (event) => {
            if (event.target.matches('[data-system-name-input]')) write();
        }, { signal }));
        form.addEventListener('submit', write, { signal });
        write();
    }

    function addLanguageToCatalog(form, editor, code, name, dir, flag) {
        const list = editor && editor.querySelector('[data-language-list]');
        const normalizedCode = normalizeLanguageCode(code);
        if (!form || !list || !normalizedCode || list.querySelector(`[data-language-code="${normalizedCode}"]`)) {
            return null;
        }
        const label = name || normalizedCode;
        const row = createLanguageRow(normalizedCode, label, dir || 'ltr', flag || '');
        list.appendChild(row);
        ensureSystemNameRow(form, normalizedCode, label, '');
        const defaultInput = row.querySelector('[data-language-default]');
        if (defaultInput && !form.querySelector('[data-language-default]:checked')) {
            defaultInput.checked = true;
        }
        syncLanguageCatalog(form);
        return row;
    }

    function rebuildLanguageCatalog(form, languages, systemNames, defaultLanguage) {
        const editor = form && form.querySelector('[data-language-catalog-editor]');
        const list = editor && editor.querySelector('[data-language-list]');
        if (!form || !editor || !list || !languages || typeof languages !== 'object') return;
        list.innerHTML = '';
        Object.entries(languages).forEach(([rawCode, payload]) => {
            const code = normalizeLanguageCode(rawCode);
            if (!code) return;
            const meta = payload && typeof payload === 'object' ? payload : { name: String(payload || code) };
            addLanguageToCatalog(form, editor, code, meta.name || code, meta.dir || 'ltr', meta.flag || '');
        });
        const defaultCode = normalizeLanguageCode(defaultLanguage);
        const defaultInput = defaultCode ? form.querySelector(`[data-language-row][data-language-code="${defaultCode}"] [data-language-default]`) : null;
        if (defaultInput) {
            defaultInput.checked = true;
            keepOneDefault(form, defaultInput);
        }
        Object.entries(systemNames || {}).forEach(([rawCode, value]) => {
            const code = normalizeLanguageCode(rawCode);
            const row = ensureSystemNameRow(form, code, languages[code] && languages[code].name ? languages[code].name : code, value);
            const input = row && row.querySelector('[data-system-name-input]');
            if (input) {
                input.value = value || '';
            }
        });
        syncLanguageCatalog(form);
    }

    function rehydrateSetupLanguageEditors(form) {
        if (!form || !form.querySelector('[data-language-catalog-editor]')) {
            return;
        }
        const languages = parseJson(getNamedFieldValue(form, 'languages'), null);
        if (!languages || typeof languages !== 'object') {
            return;
        }
        const systemNames = parseJson(getNamedFieldValue(form, 'system_names'), {});
        const defaultLanguage = getNamedFieldValue(form, 'default_language') || 'en';
        rebuildLanguageCatalog(form, languages, systemNames, defaultLanguage);
    }

    // Each radio is a group of its own (they have no shared name), so the choice of one
    // clears the others here.
    function keepOneDefault(form, chosen) {
        form.querySelectorAll('[data-language-default]').forEach((input) => {
            if (input !== chosen) input.checked = false;
        });
    }

    function removeLanguage(form, row) {
        const code = normalizeLanguageCode(row.dataset.languageCode);
        row.remove();
        const systemNameRow = findSystemNameRow(form, code);
        if (systemNameRow) systemNameRow.remove();
        const defaultField = form.querySelector('[name="default_language"]');
        if (defaultField && !form.querySelector(`[data-language-row][data-language-code="${defaultField.value}"]`)) {
            const firstDefault = form.querySelector('[data-language-default]');
            if (firstDefault) firstDefault.checked = true;
        }
        syncLanguageCatalog(form);
    }

    function startLanguageCatalog(editor, { signal }) {
        const form = editor.closest('form');
        const list = editor.querySelector('[data-language-list]');
        const codeInput = editor.querySelector('[data-language-code-input]');
        const nameInput = editor.querySelector('[data-language-name-input]');
        const dirInput = editor.querySelector('[data-language-dir-input]');
        const flagInput = editor.querySelector('[data-language-flag-input]');
        if (!form || !list) return;

        list.addEventListener('input', () => syncLanguageCatalog(form), { signal });
        list.addEventListener('change', (event) => {
            if (event.target.matches('[data-language-default]') && event.target.checked) keepOneDefault(form, event.target);
            syncLanguageCatalog(form);
        }, { signal });
        editor.addEventListener('click', (event) => {
            const button = event.target.closest('button');
            if (!button) return;
            if (button.matches('[data-language-remove]')) {
                removeLanguage(form, button.closest('[data-language-row]'));
            } else if (button.matches('[data-language-suggestion]')) {
                const code = button.getAttribute('data-language-suggestion');
                addLanguageToCatalog(form, editor, code, code, 'ltr', '');
            } else if (button.matches('[data-language-add]')) {
                addLanguageToCatalog(form, editor, codeInput && codeInput.value, nameInput && nameInput.value, dirInput && dirInput.value, flagInput && flagInput.value);
                if (codeInput) codeInput.value = '';
                if (nameInput) nameInput.value = '';
                if (flagInput) flagInput.value = '';
            }
        }, { signal });
        form.addEventListener('submit', () => syncLanguageCatalog(form), { signal });
        // Languages typed before a refused save or a reload are not in the server's rows.
        if (form.__dluxPendingSetupState) rehydrateSetupLanguageEditors(form);
        syncLanguageCatalog(form);
    }

    root.DluxDom.component('[data-language-catalog-editor]', startLanguageCatalog);
    // After the catalog, which draws the names that were put back.
    root.DluxDom.component('[data-system-names-editor]', startSystemNames);

    root.DluxSetup = Object.assign(root.DluxSetup || {}, {
        rehydrateSetupLanguageEditors
    });
})(typeof window !== 'undefined' ? window : globalThis);
