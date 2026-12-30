/* Setup wizard: the navbar editor.
 *
 * The page hierarchy the navbar shows, arranged with DluxTreeBuilder and kept in the
 * hidden `navbar_config` field, which is what is posted.
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const {
        languageChoice,
        readNavbarBuilderConfig
    } = root.DluxSetupModel;
    const {
        getNamedFieldValue,
        t
    } = root.DluxSetupDom;
    const {
        applySystemSettingsPreview,
        readBooleanField
    } = root.DluxSetupPreview;

    function startNavbarEditor(builder, { signal }) {
        const form = builder.closest('form');
        const hiddenInput = form ? form.querySelector('input[name="navbar_config"]') : null;
        if (!form || !hiddenInput) {
            return;
        }

        const catalog = parseJson(builder.querySelector('.dlux-navbar-catalog-data')?.value || '[]', [])
            .filter((entry) => entry && entry.kind === 'item' && entry.url_name);
        const languages = parseJson(builder.querySelector('.dlux-navbar-languages-data')?.value || '{}', {});
        const rootSelect = builder.querySelector('[data-navbar-root-select]');
        let config = readNavbarBuilderConfig(parseJson(hiddenInput.value || builder.querySelector('.dlux-navbar-config-data')?.value || '{}', {}));

        let tree = null;

        const catalogEntry = (urlName) => catalog.find((entry) => entry.url_name === urlName);

        function renderRootOptions() {
            rootSelect.querySelectorAll('optgroup').forEach((group) => group.remove());
            const routeGroup = document.createElement('optgroup');
            routeGroup.label = t('navbar_root_specific_pages', 'Specific page');
            const seen = new Set();
            catalog.forEach((entry) => {
                const urlName = String(entry.url_name || '').trim();
                if (!urlName || seen.has(urlName)) {
                    return;
                }
                // The hierarchy may parent an id-bound route, but the root has to
                // be reachable with no context — it renders on every page.
                if (entry.requires_args || entry.is_form_page) {
                    return;
                }
                seen.add(urlName);
                const option = document.createElement('option');
                option.value = `route:${urlName}`;
                option.textContent = `${String(entry.label || urlName).trim()} (${urlName})`;
                routeGroup.appendChild(option);
            });
            if (routeGroup.children.length) {
                rootSelect.appendChild(routeGroup);
            }

            const selectedValue = config.root.mode === 'route' ? `route:${config.root.url_name}` : config.root.mode;
            const available = Array.from(rootSelect.options).some((option) => option.value === selectedValue);
            if (!available) {
                config.root = { mode: 'neutral', url_name: '' };
            }
            rootSelect.value = available ? selectedValue : 'neutral';
        }

        // As the trail does (_node_to_crumb in dlux/navbar.py): the name typed for this language,
        // then the page's own translated one, then one typed for another language, then what
        // the page is called without a translation. A generated id is no name.
        function nodeLabel(node) {
            const typed = Object.values(node.labels || {}).find((label) => String(label || '').trim());
            const route = (node.kind === 'route' && catalogEntry(node.url_name)) || {};
            return String(languageChoice(node.labels) || (route.label_translated && route.label) || typed || route.label || '').trim()
                || t('navbar_untitled_node', 'Untitled group');
        }

        function serialize() {
            config.enabled = readBooleanField(form, '[name="navbar_enabled"]', false);
            config.default_mode = getNamedFieldValue(form, 'navbar_default_mode') === 'history' ? 'history' : 'hierarchy';
            config.allow_user_mode_override = readBooleanField(form, '[name="navbar_allow_user_mode_override"]', true);
            hiddenInput.value = JSON.stringify(config);
            applySystemSettingsPreview(form);
        }

        function usedPages(nodes, used = new Set()) {
            nodes.forEach((node) => {
                if (node.kind === 'route') used.add(node.url_name);
                usedPages(node.children, used);
            });
            return used;
        }

        function offers({ search, switches }) {
            const needle = search.toLowerCase();
            const used = usedPages(config.hierarchy.nodes);
            const groups = new Map();
            catalog.filter((entry) => (switches.system || !entry.is_system)
                && (switches.unsure || !entry.is_unsure)
                && [entry.label, entry.url_name, entry.group_label].some((value) => String(value || '').toLowerCase().includes(needle)))
                .forEach((entry) => {
                    const label = entry.group_label || entry.group_key || t('navbar_routes', 'Routes');
                    if (!groups.has(label)) groups.set(label, { label, entries: [] });
                    // A page of one record can be a step of the trail, but has no address of its own.
                    const needsId = entry.requires_args ? ` · ${t('navbar_route_needs_id', 'needs an id — not clickable')}` : '';
                    groups.get(label).entries.push({
                        id: entry.url_name,
                        label: entry.label,
                        icon: entry.icon || 'bi-link-45deg',
                        note: entry.url_name + needsId,
                        used: used.has(entry.url_name),
                        entry,
                    });
                });
            return Array.from(groups.values());
        }

        const createTree = () => root.DluxTreeBuilder.create(builder.querySelector('[data-tree-builder]'), {
            nodes: config.hierarchy.nodes,
            inside: 'children',
            levels: Number(builder.dataset.levels),
            holds: () => true,
            catalog: offers,
            make: (entry) => ({ kind: 'route', id: entry.url_name, url_name: entry.url_name, children: [] }),
            newGroup: () => ({ kind: 'manual', id: `manual-${Date.now()}-${Math.floor(Math.random() * 10000)}`, children: [] }),
            describe: (node) => {
                const page = node.kind === 'route';
                return {
                    label: nodeLabel(node),
                    icon: page ? (catalogEntry(node.url_name) || {}).icon || 'bi-link-45deg' : 'bi-folder2-open',
                    note: page ? node.url_name : node.url || '',
                    folder: !page,
                };
            },
            badge: (node) => (node.kind === 'route' ? node.url_name : t('navbar_manual_node', 'Grouping')),
            fields: (node, changed) => root.DluxInspectorFields.names({
                languages,
                labels: node.labels,
                placeholder: node.kind === 'route'
                    ? t('navbar_route_label_fallback', 'Use translated route label')
                    : t('navbar_manual_label_placeholder', 'Grouping label'),
                onChange: (labels) => {
                    if (Object.keys(labels).length) node.labels = labels;
                    else delete node.labels;
                    changed();
                },
            }).concat([{
                id: 'url',
                type: 'url',
                label: t('navbar_node_url', 'Optional URL'),
                value: node.url || '',
                placeholder: '/dashboard/',
                help: t('navbar_node_url_help', 'Leave blank for a non-clickable grouping label.'),
                commitOn: 'input',
                onInput: ({ value }) => {
                    const address = String(value || '').trim();
                    if (address) node.url = address;
                    else delete node.url;
                    changed();
                },
            }]),
            commit: serialize,
        });

        rootSelect.addEventListener('change', () => {
            const value = String(rootSelect.value || 'neutral');
            config.root = value.startsWith('route:')
                ? { mode: 'route', url_name: value.slice(6) }
                : { mode: value === 'home' ? 'home' : 'neutral', url_name: '' };
            serialize();
        }, { signal });
        hiddenInput.addEventListener('change', () => {
            config = readNavbarBuilderConfig(parseJson(hiddenInput.value || '{}', {}));
            renderRootOptions();
            if (tree) tree.load(config.hierarchy.nodes);
        }, { signal });

        renderRootOptions();
        // The root is chosen without dragging, so it does not wait for the tree.
        root.DluxTreeBuilder.whenReady(builder, signal, () => {
            tree = createTree();
            return tree.destroy;
        });
    }

    root.DluxDom.component('[data-navbar-builder]', startNavbarEditor);
})(typeof window !== 'undefined' ? window : globalThis);
