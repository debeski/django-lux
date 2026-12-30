/* Setup wizard: the sidebar editor.
 *
 * The entries of the sidebar, with folders one level deep, arranged with DluxTreeBuilder
 * and kept in the hidden `sidebar_config` field, which is what is posted.
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const {
        availableItemDisplayLabel,
        buildCatalogLookup,
        cloneEntry,
        cloneGroupEntry,
        findCatalogEntry,
        groupedAvailableItems,
        languageChoice,
        makeGroupId,
        normalizeCatalog,
        normalizeSidebarConfig,
        resolveBuilderGroupLabel,
        resolveBuilderItemLabel,
        shownLanguage
    } = root.DluxSetupModel;
    const {
        t
    } = root.DluxSetupDom;
    const {
        applySystemSettingsPreview
    } = root.DluxSetupPreview;

    function startSidebarEditor(builder, { signal }) {
        const form = builder.closest('form');
        const hiddenInput = form ? form.querySelector('input[name="sidebar_config"]') : null;
        if (!hiddenInput) {
            return;
        }

        const given = (name, empty) => parseJson(builder.querySelector(`.dlux-sidebar-${name}-data`)?.value || empty, JSON.parse(empty));
        const languages = given('languages', '{}');
        // Saved entries the sidebar leaves out: no page behind them, or no route any more.
        const undrawn = new Set(given('undrawn', '[]'));
        const catalog = normalizeCatalog(given('catalog', '[]'));
        const catalogLookup = buildCatalogLookup(catalog);
        const fallbackCatalogLookup = buildCatalogLookup(normalizeCatalog(given('catalog-fallback', '[]')));
        const read = (config) => normalizeSidebarConfig(config, catalogLookup, fallbackCatalogLookup);
        let config = read(hiddenInput.value ? parseJson(hiddenInput.value, {}) : given('config', '{}'));

        const isGroup = (entry) => entry.kind === 'group';

        // The name typed for this language, then the page's own, then the stored one: an entry
        // reads here as it does in the list beside it and in the sidebar.
        function entryLabel(entry) {
            const discovered = findCatalogEntry(entry, catalogLookup);
            return languageChoice(entry.labels) || (discovered ? availableItemDisplayLabel(discovered) : entry.label || '');
        }

        const itemLabel = (item) => resolveBuilderItemLabel(
            item, findCatalogEntry(item, catalogLookup), findCatalogEntry(item, fallbackCatalogLookup));

        function makeEntry(source) {
            if (!isGroup(source)) {
                const item = cloneEntry(source);
                item.label = itemLabel(item);
                return item;
            }
            const group = cloneGroupEntry(source);
            group.items = group.items.map((item) => ({ ...item, label: itemLabel(item) }));
            group.label = resolveBuilderGroupLabel(group, group.items, fallbackCatalogLookup);
            return group;
        }

        let shown = { search: '', switches: {} };
        const available = () => groupedAvailableItems({
            catalog,
            config,
            search: shown.search,
            showSystemItems: shown.switches.system,
            showFormPages: shown.switches.form,
            showUnsure: shown.switches.unsure,
        });

        function copyOf(entry) {
            const suffix = t('sidebar_copy_suffix', 'Copy');
            if (isGroup(entry)) {
                const label = entry.label || entryLabel(entry) || t('sidebar_new_group', 'New Group');
                return { kind: 'group', id: makeGroupId(label), label: `${label} ${suffix}`, icon: entry.icon, items: [] };
            }
            const label = `${entryLabel(entry)} ${suffix}`;
            return {
                ...cloneEntry(entry),
                id: makeGroupId(entry.label || entry.url_name || entry.id || 'item'),
                label,
                labels: { ...entry.labels, [shownLanguage()]: label },
            };
        }

        function marksOf(entry) {
            if (isGroup(entry)) {
                return [entry.items.length ? { text: entry.items.length } : {
                    text: t('sidebar_empty_folder', 'Empty'),
                    help: t('sidebar_empty_folder_help', 'An empty folder is not saved. Put an entry into it.'),
                    warning: true,
                    name: 'empty-folder',
                }];
            }
            return undrawn.has(entry.url_name) ? [{
                text: t('sidebar_not_shown', 'Not shown'),
                help: t('sidebar_not_shown_help', 'The sidebar leaves this entry out: its address is not a page, or it no longer exists. You can remove it.'),
                warning: true,
                name: 'not-shown',
            }] : [];
        }

        const icon = root.DluxInspectorFields.icon({
            picker: builder.querySelector('[data-dlux-icon-picker][data-icon-field="sidebar_builder_entry_icon"]'),
            holder: builder.querySelector('[data-builder-icon-picker-holder]'),
            value: builder.querySelector('[data-builder-icon-value]'),
            fallback: 'bi-link-45deg',
            signal,
        });

        const tree = root.DluxTreeBuilder.create(builder.querySelector('[data-tree-builder]'), {
            nodes: config.entries,
            inside: 'items',
            levels: 2,
            holds: isGroup,
            topOnly: isGroup,
            catalog: (asked) => {
                shown = asked;
                return available().map((group) => ({
                    id: group.id,
                    label: group.label,
                    icon: group.icon,
                    count: group.items.length,
                    entry: group,
                    entries: group.items.map((item) => ({
                        id: item.id, label: availableItemDisplayLabel(item), icon: item.icon, note: item.url_name || item.id, entry: item,
                    })),
                }));
            },
            make: makeEntry,
            newGroup: () => ({
                kind: 'group',
                id: makeGroupId('group'),
                label: t('sidebar_new_group', 'New Group'),
                icon: 'bi-folder2-open',
                items: [],
            }),
            addAll: () => available().filter((group) => group.items.length).map(makeEntry),
            copy: copyOf,
            describe: (entry) => ({
                label: entryLabel(entry),
                icon: entry.icon,
                note: isGroup(entry) ? '' : entry.url_name,
                folder: isGroup(entry),
                marks: marksOf(entry),
            }),
            badge: (entry) => (isGroup(entry) ? t('sidebar_group_label', 'Group') : t('sidebar_item_badge', 'Entry')),
            fields: (entry, changed) => root.DluxInspectorFields.names({
                languages,
                labels: entry.labels,
                onChange: (labels) => {
                    if (Object.keys(labels).length) entry.labels = labels;
                    else delete entry.labels;
                    changed();
                },
            }).concat([icon.field('icon', entry.icon, (next) => {
                entry.icon = next;
                changed();
            })]),
            commit: () => {
                hiddenInput.value = JSON.stringify(config);
                applySystemSettingsPreview(form);
            },
        });

        hiddenInput.addEventListener('change', () => {
            config = read(parseJson(hiddenInput.value || '{}', {}));
            tree.load(config.entries);
        }, { signal });

        return tree.destroy;
    }

    root.DluxTreeBuilder.component('[data-sidebar-builder]', startSidebarEditor);
})(typeof window !== 'undefined' ? window : globalThis);
