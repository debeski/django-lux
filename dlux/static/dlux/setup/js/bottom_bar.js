/* Setup wizard: the Bottom Bar step.
 *
 * The bar's own list is arranged with DluxTreeBuilder in one level and kept with the choices
 * above it in the hidden `bottom_bar_config` field, which is what is posted. The sample shows
 * the bar as somebody sees it who may open every page, by the rules of dlux/bottom_bar.py.
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const { languageChoice } = root.DluxSetupModel;
    const {
        dependentReason,
        getNamedField,
        getNamedFieldValue,
        setDependentSectionEnabled,
        t
    } = root.DluxSetupDom;
    const { readBooleanField } = root.DluxSetupPreview;

    const REPLACE = 'replace';
    const OWN_LIST = 'own';

    /** The pages of the sidebar in their order, folders opened, each once. */
    function pagesOf(entries, found = new Map()) {
        (Array.isArray(entries) ? entries : []).forEach((entry) => {
            if (!entry || typeof entry !== 'object') return;
            if (entry.url_name && !found.has(entry.url_name)) found.set(entry.url_name, entry);
            if (entry.kind === 'group') pagesOf(entry.items, found);
        });
        return Array.from(found.values());
    }

    function startBottomBar(step, { signal }) {
        const form = step.closest('form');
        const builder = step.querySelector('[data-bottom-bar-builder]');
        const hidden = getNamedField(form, 'bottom_bar_config');
        const enabled = getNamedField(form, 'bottom_bar_enabled');
        if (!builder || !hidden || !enabled) return;

        const given = (name, empty) => parseJson(builder.querySelector(`[data-bottom-bar-${name}]`)?.value || '', empty);
        const most = Number(builder.dataset.most);
        const languages = given('languages', {});
        const undrawn = new Set(given('undrawn', []));
        const pages = new Map(given('catalog', []).filter((page) => page && page.url_name).map((page) => [page.url_name, page]));
        const sample = builder.querySelector('[data-bottom-bar-sample]');
        const own = builder.querySelector('[data-bottom-bar-own]');
        const copy = builder.querySelector('[data-bottom-bar-copy]');
        let entries = read();
        let tree = null;

        function read() {
            const { entries: stored } = parseJson(hidden.value || '{}', {});
            return (Array.isArray(stored) ? stored : []).filter((entry) => entry && entry.url_name);
        }

        const pageOf = (entry) => pages.get(entry.url_name) || {};
        const labelOf = (entry) => languageChoice(entry.labels) || pageOf(entry).label || entry.label || entry.url_name;
        const iconOf = (entry) => entry.icon || pageOf(entry).icon || 'bi-link-45deg';

        const choice = (name) => getNamedFieldValue(form, `bottom_bar_${name}`);
        const places = () => Number(choice('places')) || 5;

        // In the first setup the Sidebar step is in the same form, and its editor counts.
        function sidebar() {
            const live = getNamedField(form, 'sidebar_config');
            const config = live && live.value ? parseJson(live.value, {}) : given('sidebar', {});
            return { on: readBooleanField(form, '[name="sidebar_enabled"]', config.enabled !== false), pages: pagesOf(config.entries) };
        }

        /** What stands in the places, and which entries are in More. */
        function layout() {
            const side = sidebar();
            const source = choice('source') === OWN_LIST ? entries.filter((entry) => !undrawn.has(entry.url_name)) : side.pages;
            const bar = source.filter((entry) => choice('source') === OWN_LIST || pages.has(entry.url_name));
            const names = new Set(bar.map((entry) => entry.url_name));
            const left = choice('mode') === REPLACE && side.on
                && side.pages.some((page) => !names.has(page.url_name));
            const more = bar.length > 0 && (bar.length > places() || left);
            return { shown: more ? bar.slice(0, places() - 1) : bar, over: more ? bar.slice(places() - 1) : [], more };
        }

        function drawSample({ shown, more }) {
            const place = (icon, label) => {
                const item = document.createElement('li');
                const glyph = document.createElement('i');
                glyph.className = `bi ${/^[\w -]+$/.test(icon) ? icon : ''}`;
                glyph.setAttribute('aria-hidden', 'true');
                const name = document.createElement('span');
                name.textContent = label;
                name.dir = 'auto';
                item.append(glyph, name);
                return item;
            };
            sample.replaceChildren(...shown.map((entry) => place(iconOf(entry), labelOf(entry))),
                ...(more ? [place('bi-three-dots', t('bottom_bar_more', 'More'))] : []));
            sample.hidden = !shown.length;
            builder.querySelector('[data-bottom-bar-sample-empty]').hidden = shown.length > 0;
        }

        let inMore = new Set();

        function draw() {
            const now = layout();
            inMore = new Set(now.over.map((entry) => entry.url_name));
            drawSample(now);
            own.classList.toggle('d-none', choice('source') !== OWN_LIST);
            copy.disabled = !enabled.checked || !sidebar().pages.some((page) => pages.has(page.url_name));
        }

        function write() {
            hidden.value = JSON.stringify({
                ...parseJson(hidden.value || '{}', {}),
                enabled: enabled.checked,
                mode: choice('mode'),
                source: choice('source'),
                places: places(),
                entries,
            });
        }

        /** Something above the list or in the sidebar changed: the marks of the entries follow. */
        function sync() {
            setDependentSectionEnabled(form, step.querySelector('[data-bottom-bar-dependent]'), enabled.checked,
                root.DluxSetup.DEPENDENT_FIELDS.bottom_bar, dependentReason(enabled));
            draw();
            if (tree) tree.load(entries);
        }

        function marksOf(entry) {
            if (undrawn.has(entry.url_name)) {
                return [{
                    text: t('sidebar_not_shown', 'Not shown'),
                    help: t('bottom_bar_not_shown_help', 'The bar leaves this entry out: its address is not a page of the menus, or it no longer exists. You can remove it.'),
                    warning: true,
                    name: 'not-shown',
                }];
            }
            return inMore.has(entry.url_name)
                ? [{ text: t('bottom_bar_in_more', 'In More'), name: 'in-more' }] : [];
        }

        function offers({ search, switches }) {
            const needle = search.toLowerCase();
            const used = new Set(entries.map((entry) => entry.url_name));
            const groups = new Map();
            pages.forEach((page) => {
                if (used.has(page.url_name) || (page.is_system && !switches.system) || (page.is_unsure && !switches.unsure)
                    || ![page.label, page.url_name, page.group_label].some((value) => String(value || '').toLowerCase().includes(needle))) return;
                const label = page.group_label || page.group_key || t('navbar_routes', 'Routes');
                if (!groups.has(label)) groups.set(label, { label, entries: [] });
                groups.get(label).entries.push({ id: page.url_name, label: page.label, icon: page.icon, note: page.url_name, entry: page });
            });
            return Array.from(groups.values());
        }

        const icon = root.DluxInspectorFields.icon({
            picker: builder.querySelector('[data-dlux-icon-picker][data-icon-field="bottom_bar_entry_icon"]'),
            holder: builder.querySelector('[data-builder-icon-picker-holder]'),
            value: builder.querySelector('[data-builder-icon-value]'),
            signal,
        });

        /** `values` on the entry, without the ones that say nothing. */
        function put(entry, key, value, empty) {
            if (empty) delete entry[key];
            else entry[key] = value;
        }

        const createTree = () => root.DluxTreeBuilder.create(builder.querySelector('[data-tree-builder]'), {
            nodes: entries,
            inside: 'items',
            levels: 1,
            most,
            holds: () => false,
            catalog: offers,
            make: (page) => ({ id: page.url_name, url_name: page.url_name }),
            describe: (entry) => ({ label: labelOf(entry), icon: iconOf(entry), note: entry.url_name, marks: marksOf(entry) }),
            badge: () => t('sidebar_item_badge', 'Entry'),
            fields: (entry, changed) => root.DluxInspectorFields.names({
                languages,
                labels: entry.labels,
                placeholder: pageOf(entry).label || '',
                onChange: (labels) => {
                    put(entry, 'labels', labels, !Object.keys(labels).length);
                    changed();
                },
            }).concat([icon.field('icon', iconOf(entry), (next) => {
                put(entry, 'icon', next, !next || next === pageOf(entry).icon);
                changed();
            })]),
            commit: (nodes) => {
                entries = nodes;
                draw();
                write();
            },
        });

        copy.addEventListener('click', () => {
            entries = sidebar().pages.filter((page) => pages.has(page.url_name)).slice(0, places()).map((page) => {
                const entry = { id: page.url_name, url_name: page.url_name };
                // A folder's own page is named after the folder in the sidebar.
                put(entry, 'labels', { ...page.labels }, !Object.keys(page.labels || {}).length);
                put(entry, 'icon', page.icon, !page.icon || page.icon === pageOf(entry).icon);
                return entry;
            });
            draw();
            write();
            tree?.load(entries);
        }, { signal });

        form.addEventListener('change', ({ target }) => {
            if (target === hidden) {
                entries = read();
                sync();
            } else if (/^(bottom_bar_(enabled|mode|places|source)|sidebar_enabled)$/.test(target.name || '')) {
                sync();
                if (target.name !== 'sidebar_enabled') write();
            }
        }, { signal });
        // The editor of the sidebar writes without an event: looked at again when the step is opened.
        const live = getNamedField(form, 'sidebar_config');
        if (live) {
            let known = live.value;
            const opened = new IntersectionObserver(() => {
                if (live.value === known) return;
                known = live.value;
                sync();
            });
            opened.observe(builder);
            signal.addEventListener('abort', () => opened.disconnect(), { once: true });
        }

        sync();
        root.DluxTreeBuilder.whenReady(builder, signal, () => {
            tree = createTree();
            return () => { tree.destroy(); tree = null; };
        });
    }

    root.DluxDom.component('[data-dlux-setup-step="bottom_bar"]', startBottomBar);
})(typeof window !== 'undefined' ? window : globalThis);
