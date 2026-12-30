/* Setup wizard: the translation table of the Languages step.
 *
 * The rows arrive as data (`translation_table_data` in translations/runtime.py) and
 * only one page of what the part, the search and the filter leave is drawn. A search or
 * a filter looks in every part, and a row then names the part it is from; a part chosen
 * meanwhile stays only while it has a hit. What the
 * admin wrote is kept per key and language, not in the text boxes, so it stays through
 * filters, pages and added or removed languages. It is read from the hidden
 * `translations_override` field, which is also what is posted: own values only, for
 * the languages of the catalog.
 *
 * A browser that goes back to a page fills in what was typed, by the order of the
 * controls the server sent. The text boxes stay out of that (`autocomplete="off"`), or
 * their texts end up in other nameless controls of the form; `data-translation-typed`
 * is a control of the server's page that carries them instead.
 *
 * Every text is written as textContent or a control's value, never as HTML.
 *
 * Depends on setup/js/dom.js and setup/js/builder_model.js.
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const { getNamedFieldValue } = root.DluxSetupDom;
    const { normalizeLanguageCode } = root.DluxSetupModel;

    const PAGE_ROWS = 50;
    const tables = new WeakMap();

    // Texts are stored for the base language: `pt-br` in the catalog reads and writes `pt`.
    const textLanguage = (code) => normalizeLanguageCode(code).split('-')[0];

    // A text box gives line breaks back as \n, whatever the stored text has.
    const settled = (text) => String(text).replace(/\r\n?/g, '\n').trim();

    function catalogColumns(languages) {
        return languages.map(({ code, name, dir }) => ({ code, name: name || code, dir, lang: textLanguage(code) }));
    }

    function tableOf(form) {
        const matrix = form && form.querySelector('[data-translation-matrix]');
        if (!matrix) return null;
        if (tables.has(matrix)) return tables.get(matrix);

        const data = parseJson(matrix.querySelector('script[type="application/json"]').textContent, null);
        if (!data) return null;
        const part = matrix.querySelector('[data-translation-part]');
        const table = {
            matrix,
            part,
            partNames: new Map(Array.from(part.options, (option) => [option.value, option.text])),
            search: matrix.querySelector('[data-translation-search]'),
            status: matrix.querySelector('[data-translation-status]'),
            sources: data.sources,
            labels: data.source_labels,
            textIndex: new Map(data.texts.map((lang, index) => [lang, index])),
            columns: catalogColumns(data.languages),
            rows: data.groups.flatMap((group) => group.rows.map(([key, texts, origins]) => (
                { key, texts, origins, group: group.id, own: new Map() }
            ))),
            looking: false,
            page: 0,
            drawn: false
        };
        table.byKey = new Map(table.rows.map((row) => [row.key, row]));
        const typed = parseJson(matrix.querySelector('[data-translation-typed]').value, null);
        const stored = parseJson(getNamedFieldValue(form, 'translations_override'), null);
        Object.entries(typed || stored || {}).forEach(([code, values]) => {
            Object.entries(values || {}).forEach(([key, text]) => {
                const row = table.byKey.get(key);
                // An emptied text box is something typed; an empty stored text is none.
                if (row && (text || typed)) row.own.set(textLanguage(code), String(text));
            });
        });
        tables.set(matrix, table);
        return table;
    }

    function baseText(table, row, lang) {
        return row.texts[table.textIndex.get(lang)] || '';
    }

    function cellText(table, row, lang) {
        return row.own.has(lang) ? row.own.get(lang) : baseText(table, row, lang);
    }

    function cellSource(table, row, lang) {
        const base = table.sources[row.origins[table.textIndex.get(lang)] || 0];
        if (!row.own.has(lang)) return base;
        const own = settled(row.own.get(lang));
        if (!own) return 'missing';
        return own === settled(baseText(table, row, lang)) ? base : 'override';
    }

    function shownRows(table) {
        const search = table.search.value.trim().toLowerCase();
        const status = table.status.value;
        const part = table.part.value;
        return table.rows.filter((row) => {
            if (part !== 'all' && row.group !== part) return false;
            if (status !== 'all' && !table.columns.some(({ lang }) => cellSource(table, row, lang) === status)) return false;
            return !search
                || row.key.toLowerCase().includes(search)
                || table.columns.some(({ lang }) => cellText(table, row, lang).toLowerCase().includes(search));
        });
    }

    /** A search or filter that begins goes to all parts; the part is back when it ends. */
    function look(table) {
        const { part } = table;
        const looking = table.search.value.trim() !== '' || table.status.value !== 'all';
        if (looking && !table.looking) {
            table.partBefore = part.value;
            part.value = 'all';
        } else if (!looking && table.looking && part.value === 'all') {
            part.value = table.partBefore;
        }
        table.looking = looking;
        if (looking && !shownRows(table).length) part.value = 'all';
        drawFrom(table, 0);
    }

    function element(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function headerCell(column) {
        const header = element('th', '');
        header.scope = 'col';
        header.dataset.translationLangHeader = column.code;
        header.append(`${column.name} `, element('span', 'text-muted', `(${column.code})`));
        return header;
    }

    function showSource(table, cell, source) {
        cell.dataset.source = source;
        cell.querySelector('.dlux-translation-source').textContent = table.labels[source] || source;
    }

    function drawCell(table, row, column, rowNumber, columnNumber) {
        const cell = element('td', '');
        cell.dataset.translationCell = '';
        const input = element('textarea', 'form-control form-control-sm glass-input');
        input.dir = 'auto';
        input.id = `dlux-translation-${rowNumber}-${columnNumber}`;
        input.rows = 2;
        input.autocomplete = 'off';
        input.dir = column.dir;
        input.lang = column.code;
        input.dataset.translationInput = '';
        input.dataset.lang = column.lang;
        input.dataset.key = row.key;
        input.placeholder = baseText(table, row, column.lang);
        input.setAttribute('aria-label', `${row.key} (${column.code})`);
        input.value = cellText(table, row, column.lang);
        // The column headers are gone where a row is stacked on a phone.
        const language = element('span', 'dlux-translation-lang', column.name);
        language.setAttribute('aria-hidden', 'true');
        cell.append(language, input, element('span', 'badge dlux-translation-source'));
        showSource(table, cell, cellSource(table, row, column.lang));
        return cell;
    }

    function drawRow(table, row, number) {
        const line = document.createElement('tr');
        line.dataset.translationRow = '';
        line.dataset.translationKey = row.key;
        const key = element('th', 'dlux-translation-key', row.key);
        key.scope = 'row';
        const cells = table.columns.map((column, index) => drawCell(table, row, column, number, index));
        if (table.part.value === 'all') {
            const part = element('span', 'dlux-translation-part', table.partNames.get(row.group));
            part.id = `dlux-translation-part-${number}`;
            key.append(' ', part);
            cells.forEach((cell) => cell.querySelector('textarea').setAttribute('aria-describedby', part.id));
        }
        line.append(key, ...cells);
        return line;
    }

    function drawHeader(table) {
        const headers = table.matrix.querySelector('[data-translation-head]');
        headers.replaceChildren(headers.firstElementChild, ...table.columns.map(headerCell));
    }

    function draw(table) {
        const { matrix } = table;
        const rows = shownRows(table);
        table.page = Math.max(0, Math.min(table.page, Math.ceil(rows.length / PAGE_ROWS) - 1));
        const start = table.page * PAGE_ROWS;
        const page = rows.slice(start, start + PAGE_ROWS);
        matrix.querySelector('[data-translation-body]')
            .replaceChildren(...page.map((row, index) => drawRow(table, row, start + index)));

        const range = matrix.querySelector('[data-translation-range]');
        range.textContent = rows.length
            ? range.dataset.label
                .replace('{first}', start + 1)
                .replace('{last}', start + page.length)
                .replace('{total}', rows.length)
            : range.dataset.empty;
        const focused = document.activeElement;
        matrix.querySelectorAll('[data-translation-page]').forEach((button) => {
            button.disabled = button.dataset.translationPage === '-1' ? start === 0 : start + PAGE_ROWS >= rows.length;
        });
        // A button that switches itself off would drop the keyboard's place.
        if (matrix.contains(focused) && focused.matches('[data-translation-page]:disabled')) {
            const other = focused.parentElement.querySelector('[data-translation-page]:enabled');
            if (other) other.focus();
        }
        table.drawn = true;
    }

    function drawFrom(table, page) {
        table.page = page;
        draw(table);
        table.matrix.querySelector('.dlux-translation-table-wrap').scrollTop = 0;
    }

    /** Give the table the columns of the language catalog. */
    function syncTranslationColumns(form, languages) {
        const table = tableOf(form);
        if (!table) return;
        const columns = catalogColumns(Object.entries(languages).map(([code, { name, dir }]) => ({ code, name, dir })));
        const shape = (list) => list.map(({ code, dir, name }) => `${code} ${dir} ${name}`).join();
        const same = shape(columns) === shape(table.columns);
        table.columns = columns;
        if (!table.drawn) return;
        drawHeader(table);
        if (!same) draw(table);
    }

    function syncTranslationOverrides(form) {
        const field = form && form.querySelector('[name="translations_override"]');
        const table = field && tableOf(form);
        if (!table) return;
        const langs = Array.from(new Set(table.columns.map(({ lang }) => lang)));
        const overrides = {};
        table.rows.forEach((row) => {
            if (!row.own.size) return;
            langs.forEach((lang) => {
                if (!row.own.has(lang)) return;
                const value = settled(row.own.get(lang));
                if (!value || value === settled(baseText(table, row, lang))) return;
                if (!overrides[lang]) overrides[lang] = {};
                overrides[lang][row.key] = value;
            });
        });
        field.value = JSON.stringify(overrides);
    }

    function keepTyped(table) {
        const typed = {};
        table.rows.forEach((row) => row.own.forEach((text, lang) => {
            if (!typed[lang]) typed[lang] = {};
            typed[lang][row.key] = text;
        }));
        table.matrix.querySelector('[data-translation-typed]').value = JSON.stringify(typed);
    }

    function takeText(form, table, input) {
        const line = input.closest('[data-translation-row]');
        const { lang, key } = input.dataset;
        const row = table.byKey.get(key);
        row.own.set(lang, input.value);
        line.querySelectorAll('[data-translation-input]').forEach((other) => {
            if (other.dataset.lang !== lang) return;
            if (other !== input) other.value = input.value;
            showSource(table, other.closest('[data-translation-cell]'), cellSource(table, row, lang));
        });
        keepTyped(table);
        syncTranslationOverrides(form);
    }

    function startTranslationTable(matrix, { signal }) {
        const form = matrix.closest('form');
        const table = tableOf(form);
        if (!table) return;

        // The row stays while it is written in, also when it no longer fits the filter.
        matrix.querySelector('[data-translation-body]').addEventListener('input', (event) => {
            if (event.target.matches('[data-translation-input]')) takeText(form, table, event.target);
        });
        table.search.addEventListener('input', () => look(table));
        table.status.addEventListener('change', () => look(table));
        table.part.addEventListener('change', () => drawFrom(table, 0));
        matrix.querySelectorAll('[data-translation-page]').forEach((button) => {
            const step = button.dataset.translationPage;
            button.addEventListener('click', (event) => {
                // Pressed with the keyboard: go on from the buttons above the table, right before the new rows.
                if (!event.detail) matrix.querySelector(`[data-translation-page="${step}"]`).focus();
                drawFrom(table, table.page + Number(step));
            }, { signal });
        });
        drawHeader(table);
        draw(table);
        syncTranslationOverrides(form);
    }

    root.DluxDom.component('[data-translation-matrix]', startTranslationTable);

    root.DluxSetup = Object.assign(root.DluxSetup || {}, {
        syncTranslationColumns,
        syncTranslationOverrides
    });
})(typeof window !== 'undefined' ? window : globalThis);
