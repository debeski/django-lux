(function () {
    'use strict';

    /** What `tables_config` holds by model. */
    const PARTS = ['columns', 'downloads', 'file_names'];

    function object(value) {
        return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    }

    function parse(value, fallback) {
        try { return JSON.parse(value); } catch (_) { return fallback; }
    }

    function canonical(value) {
        if (Array.isArray(value)) return value.map(canonical);
        if (value && typeof value === 'object') return Object.fromEntries(
            Object.keys(value).sort().map(key => [key, canonical(value[key])])
        );
        return value;
    }

    function element(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function button(className, text, label) {
        const node = element('button', className, text);
        node.type = 'button';
        if (label) node.setAttribute('aria-label', label);
        return node;
    }

    function start(root, {signal}) {
        const hidden = root.closest('form')?.querySelector('[name="tables_config"]');
        if (!hidden) return;
        let initialValue;
        let initialConfig;
        root.dataset.tableColumnsReady = '1';
        const catalog = parse(root.dataset.catalog, []);
        const strings = object(parse(root.dataset.strings, {}));
        const host = root.querySelector('[data-table-column-models]');
        const systemToggle = root.querySelector('[data-table-columns-system-toggle]');
        const empty = root.querySelector('[data-table-columns-empty]');
        const emptyMessage = empty.textContent;
        let showSystemItems = false;
        let writing = false;
        const sections = new Map();
        let selected = null;
        const languages = object(parse(root.dataset.languages, {}));
        const language = root.dataset.language || document.documentElement.lang;
        const iconHolder = root.querySelector('[data-table-column-icon-holder]');
        const iconPicker = iconHolder.querySelector('[data-dlux-icon-picker]');
        const iconValue = root.querySelector('[data-table-column-icon-value]');
        let iconTarget = null;

        function config() { return object(parse(hidden.value, {})); }

        function state(model) {
            const entry = object(object(config().columns)[model.key]);
            const names = model.columns.map(column => column.name);
            const hiddenNames = Array.isArray(entry.hidden) ? entry.hidden : [];
            const ordered = Array.isArray(entry.order) ? entry.order : [];
            const all = [...new Set([...ordered.filter(name => names.includes(name)), ...names])];
            let visible = all.filter(name => !hiddenNames.includes(name));
            if (!visible.length && names.length) visible = [names[0]];
            return {entry, names, visible};
        }

        function write(value, refreshInspector = true) {
            if (initialValue === undefined) {
                initialValue = hidden.value;
                initialConfig = JSON.stringify(canonical(parse(initialValue, {})));
            }
            hidden.value = JSON.stringify(canonical(value)) === initialConfig ? initialValue : JSON.stringify(value);
            writing = true;
            hidden.dispatchEvent(new Event('input', {bubbles: true}));
            hidden.dispatchEvent(new Event('change', {bubbles: true}));
            writing = false;
            render(refreshInspector);
        }

        function edit(model, change, refreshInspector = true) {
            const value = config();
            const columns = {...object(value.columns)};
            const entry = {...object(columns[model.key])};
            change(entry);
            if (Object.keys(entry).length) columns[model.key] = entry;
            else delete columns[model.key];
            value.columns = columns;
            write(value, refreshInspector);
        }

        function tableChanged(model) {
            const value = config();
            return PARTS.some(part => Object.hasOwn(object(value[part]), model.key));
        }
        function headerSettings(model, name) { return object(object(state(model).entry.headers)[name]); }
        function columnChanged(model, name) {
            const header = headerSettings(model, name);
            return Boolean(header.icon || Object.values(object(header.labels)).some(Boolean))
                || !state(model).visible.includes(name);
        }
        function sortingOf(model, columns = object(config().columns)) {
            const names = object(columns[model.key]).sorting;
            return Array.isArray(names) ? names.filter(alias => typeof alias === 'string') : [];
        }

        const openedConfig = config();
        const opened = object(openedConfig.columns);
        const sorting = window.DluxTableSorting.rules({
            strings, read:sortingOf, label, isShown:(model, name) => state(model).visible.includes(name),
        });
        const sortingPanel = window.DluxTableSorting.panel({
            strings, about:sorting, locked:() => hidden.disabled,
            openedWith:model => sortingOf(model, opened), resized:() => inspector.reposition(),
            write:(model, names, moved) => setSorting(model, names, {moved, refreshInspector:false}),
        });

        /** Store `entry` for the model `key` in a part of the setting, or take it out without one. */
        function store(part, key, entry) {
            const value = config();
            const entries = {...object(value[part])};
            if (entry) entries[key] = entry; else delete entries[key];
            write({...value, [part]:entries}, false);
        }

        const downloadsPanel = window.DluxTableDownloads.panel({
            strings:strings.downloads, address:root.dataset.fileNameUrl, label, locked:() => hidden.disabled,
            read:(model, part) => object(config()[part])[model.key],
            openedWith:(model, part) => object(openedConfig[part])[model.key],
            resized:() => inspector.reposition(),
            say:text => { root.querySelector('[data-table-columns-status]').textContent = text; },
            write:(model, part, entry) => store(part, model.key, entry),
        });

        const labelWords = window.DluxAutomaticLabels.words({
            box:root.querySelector('[data-label-words]'), strings:strings.second_labels.words, languages, locked:() => hidden.disabled,
            read:() => config().label_words || '', write:text => write({...config(), label_words:text}, false),
        });
        // Asked several times for each of maybe hundreds of fields.
        let asked = [null, {}];
        const once = () => {
            if (asked[0] !== hidden.value) asked = [hidden.value, config()];
            return asked[1];
        };
        const labelFields = window.DluxTableSecondLabels.list({
            box:root.querySelector('[data-label-fields]'), groups:parse(root.dataset.secondLabels, []),
            strings:strings.second_labels, languages, signal, locked:() => hidden.disabled, address:root.dataset.labelRecordsUrl || '',
            read:once, opened:openedConfig, write:part => write({...config(), ...part}, false),
            words:labelWords, about:{languages, address:root.dataset.automaticLabelsUrl || '',
                wordsSaved:() => (config().label_words || '') === (openedConfig.label_words || '')},
        });

        /** Which fields of `model` have a text in the other languages, in one line, and the way to the list of them. */
        function labelsLine(model) {
            const line = element('div', 'dlux-table-downloads dlux-label-fields__of-table');
            const names = element('bdi', 'text-muted', labelFields.on(model).map(field => field.label).join(', ') || strings.second_labels.modes[0].label);
            const change = button('btn btn-sm btn-outline-secondary', strings.second_labels.change);
            const text = element('p', 'small mb-0', `${strings.second_labels.part}: `);
            text.append(names);
            line.dataset.tableSecondLabels = '';
            change.addEventListener('click', () => {
                selected = null;
                render();
                labelFields.find(model.label);
            });
            line.append(text, change);
            return line;
        }

        function setSorting(model, names, {moved = false, refreshInspector = true} = {}) {
            edit(model, entry => {
                if (names.length) entry.sorting = names; else delete entry.sorting;
            }, refreshInspector);
            // A move is read out by DluxSortable.
            if (!moved) root.querySelector('[data-table-columns-status]').textContent =
                `${strings.sorting}, ${model.label}: ${sorting.source(model)}`;
        }

        function updateHeader(model, name, change, refreshInspector = true) {
            edit(model, entry => {
                const headers = {...object(entry.headers)};
                const header = {...object(headers[name])};
                change(header);
                if (Object.keys(header).length) headers[name] = header; else delete headers[name];
                if (Object.keys(headers).length) entry.headers = headers; else delete entry.headers;
            }, refreshInspector);
        }

        function label(model, name) {
            const column = model.columns.find(column => column.name === name);
            const labels = object(headerSettings(model, name).labels);
            return labels[language] || labels[language.split('-')[0]] || column?.label || '';
        }

        /** `all` with the shown ones in their new order: a removed one keeps its place. */
        function settle(all, shown) {
            const next = shown[Symbol.iterator]();
            return all.map(one => shown.includes(one) ? next.next().value : one);
        }

        /** `visible` in its new order; a removed column keeps the place it had among them. */
        function commit(model, visible, {reset = false, moved = false} = {}) {
            const value = config();
            const columns = {...object(value.columns)};
            const {entry, names} = state(model);
            if (reset) {
                PARTS.filter(part => Object.hasOwn(object(value[part]), model.key)).forEach(part => {
                    value[part] = {...value[part]};
                    delete value[part][model.key];
                });
                delete columns[model.key];
            } else {
                const next = {...entry};
                const staleHidden = (Array.isArray(entry.hidden) ? entry.hidden : []).filter(name => !names.includes(name));
                const staleOrder = (Array.isArray(entry.order) ? entry.order : []).filter(name => !names.includes(name));
                const hiddenNames = [...staleHidden, ...names.filter(name => !visible.includes(name))];
                const previousOrder = [...new Set([
                    ...(Array.isArray(entry.order) ? entry.order : []).filter(name => names.includes(name)), ...names,
                ])];
                const fullOrder = settle(previousOrder, visible);
                const order = JSON.stringify(names) === JSON.stringify(fullOrder) ? staleOrder : [...staleOrder, ...fullOrder];
                if (hiddenNames.length) next.hidden = hiddenNames; else delete next.hidden;
                if (order.length) next.order = order; else delete next.order;
                if (Object.keys(next).length) columns[model.key] = next; else delete columns[model.key];
            }
            value.columns = columns;
            write(value);
            // A move is read out by DluxSortable.
            if (!moved) root.querySelector('[data-table-columns-status]').textContent = model.label + ': ' + visible.map(name =>
                model.columns.find(column => column.name === name)?.label || name).join(', ');
        }

        function focus(model, name, selector) {
            const node = [...sectionOf(model).section.querySelectorAll(selector)].find(node => node.dataset.columnName === name);
            node?.focus({preventScroll: true});
        }

        /** The section of a model. It stays; its headers are drawn anew after each change. */
        function sectionOf(model) {
            if (sections.has(model.key)) return sections.get(model.key);
            const section = element('section', 'dlux-ribbon-builder__model');
            section.dataset.tableModel = model.key;
            const title = button('dlux-table-columns__title fw-semibold dlux-ribbon-builder__model-name', model.label);
            title.dataset.tableSelect = '';
            title.addEventListener('click', () => { selected = {modelKey:model.key}; render(); });
            const head = element('header', 'dlux-ribbon-builder__model-head');
            head.appendChild(title);
            const sort = button('btn btn-sm dlux-table-columns__sort');
            if (model.sorting) {
                sort.dataset.tableSort = '';
                sort.appendChild(element('i', 'bi bi-sort-down')).setAttribute('aria-hidden', 'true');
                sort.addEventListener('click', () => {
                    selected = {modelKey:model.key, bySorting:true};
                    render();
                    sortingPanel.focus();
                });
                head.appendChild(sort);
            }
            section.appendChild(head);
            const strip = element('div', 'dlux-table-columns__headers');
            strip.setAttribute('role', 'group');
            strip.setAttribute('aria-label', strings.headers + ': ' + model.label);
            section.appendChild(strip);
            const isShown = cell => cell.dataset.columnEnabled === 'true';
            const place = {section, strip, sort};
            place.end = window.DluxColumnStrip.sort(strip, {
                disabled: cell => hidden.disabled || !isShown(cell),
                // Only where commit() puts it: beside a removed header it may land one place on.
                canDrop: ({item, index}) => {
                    const cells = [...strip.children];
                    const next = cells.filter(cell => cell !== item);
                    next.splice(index, 0, item);
                    return settle(cells, next.filter(isShown)).indexOf(item) === index;
                },
                onChange: ({order}) => {
                    const {visible} = state(model);
                    commit(model, order.filter(name => visible.includes(name)), {moved:true});
                },
            });
            sections.set(model.key, place);
            return place;
        }

        function render(refreshInspector = true) {
            const visibleCatalog = catalog.filter(model => showSystemItems || !model.is_system);
            if (selected && !visibleCatalog.some(model => model.key === selected.modelKey)) selected = null;
            empty.hidden = visibleCatalog.length > 0;
            empty.textContent = catalog.length ? root.dataset.emptyProjectLabel : emptyMessage;
            const wanted = visibleCatalog.map(model => sectionOf(model).section);
            // Taking a strip out of the page would lose how far it is scrolled.
            if (wanted.length !== host.children.length || wanted.some((section, index) => host.children[index] !== section)) {
                host.replaceChildren(...wanted);
            }
            visibleCatalog.forEach(model => {
                const {names, visible} = state(model);
                const labels = new Map(model.columns.map(column => [column.name, label(model, column.name)]));
                const rawOrder = state(model).entry.order;
                const ordered = Array.isArray(rawOrder) ? rawOrder : [];
                const all = [...new Set([...ordered.filter(name => names.includes(name)), ...names])];
                const {strip, sort} = sectionOf(model);
                if (model.sorting) {
                    const chosen = sortingOf(model).length > 0 && !sorting.fixed(model);
                    sort.classList.toggle('btn-primary', chosen);
                    sort.classList.toggle('btn-outline-secondary', !chosen);
                    sort.title = `${strings.sorting}: ${sorting.source(model)}`;
                    sort.setAttribute('aria-label', `${strings.sorting}, ${model.label}: ${sorting.source(model)}`);
                }
                strip.replaceChildren(...all.map(name => {
                    const index = visible.indexOf(name);
                    const enabled = index !== -1;
                    const {cell, handle, arrows} = window.DluxColumnStrip.header({
                        name, label:labels.get(name), enabled, disabled:hidden.disabled,
                        selected:selected?.modelKey === model.key && selected.name === name,
                        icon:headerSettings(model, name).icon, previous:strings.previous, next:strings.next,
                    });
                    cell.dataset.columnEnabled = String(enabled);
                    handle.title = enabled ? strings.reorder : strings.removed;
                    handle.dataset.columnName = name;
                    // It cannot be moved, but it can be selected.
                    if (!enabled) handle.setAttribute('aria-disabled', 'false');
                    handle.addEventListener('click', () => { selected = {modelKey:model.key,name}; render(); });
                    arrows[0].disabled = hidden.disabled || !enabled || index === 0;
                    arrows[1].disabled = hidden.disabled || !enabled || index === visible.length - 1;
                    return cell;
                }));
            });
            labelFields.draw();
            labelWords.show(labelFields.asksWords());
            if (refreshInspector) inspector.render(selected);
            else {
                const found = selection();
                const restore = root.querySelector('[data-inspector-action="reset-column"]');
                if (restore && found?.column) restore.disabled = hidden.disabled || !columnChanged(found.model, found.column.name);
                const forget = root.querySelector('[data-inspector-action="reset-table"]');
                if (forget && found) forget.disabled = hidden.disabled || !tableChanged(found.model);
                inspector.reposition();
            }
        }

        function selection() {
            const model = selected && catalog.find(model => model.key === selected.modelKey);
            if (!model) return null;
            return {model, column: model.columns.find(column => column.name === selected.name)};
        }

        function setShown(model, name, shown) {
            const visible = state(model).visible;
            const {entry, names} = state(model);
            const all = [...new Set([...(Array.isArray(entry.order) ? entry.order : []).filter(item => names.includes(item)), ...names])];
            const next = shown ? all.filter(item => item === name || visible.includes(item)) : visible.filter(item => item !== name);
            if (!next.length) return;
            commit(model, next);
        }

        function resetColumn(model, name) {
            edit(model, entry => {
                const headers = {...object(entry.headers)};
                delete headers[name];
                if (Object.keys(headers).length) entry.headers = headers; else delete entry.headers;
                const next = (Array.isArray(entry.hidden) ? entry.hidden : []).filter(item => item !== name);
                if (next.length) entry.hidden = next; else delete entry.hidden;
            });
        }

        /** The short choice for one column. The list in the popover of the table holds the rest. */
        function sortField(model, name) {
            const {capital} = window.DluxTableSorting;
            const chosen = sortingOf(model);
            const works = sorting.works(model, name) && !sorting.fixed(model);
            const alias = chosen.find(alias => alias.replace(/^-/, '') === name) || '';
            const full = !sorting.has(model, name) && sorting.full(model);
            const words = sorting.words(model, name);
            return {
                id:'sorting', type:'select', label:strings.sorting, value:works ? alias : '',
                disabled:hidden.disabled || !works || full,
                options:[{value:'', label:chosen.length ? strings.unused : strings.by_project},
                    ...(works ? sorting.ways(model, name) : []).map(way => ({value:way, label:capital(words[Number(way.startsWith('-'))])}))],
                helpText:!works ? (sorting.fixed(model) ? strings.fixed : '')
                    : full ? strings.most.replace('{count}', sorting.most)
                    : alias ? sorting.notes(model, alias, chosen).join(' ')
                    : !chosen.length && object(model.sorting).project?.length ? sorting.source(model) : '',
                onChange:context => {
                    setSorting(model, context.value ? sorting.put(model, context.value) : sorting.without(model, name));
                    root.querySelector('[data-inspector-field="sorting"] select')?.focus({preventScroll:true});
                },
            };
        }

        iconValue.addEventListener('input', () => { if (iconTarget) iconTarget(iconValue.value.trim()); }, {signal});

        const inspector = window.DluxInspectorShell.create(root.querySelector('[data-table-column-inspector]'), {
            presentation: 'popover', actionsPlacement: 'panel', dismissOnOutsideClick: true, staysInUse: true,
            dismissIgnoreSelector: '.dlux-table-columns__header, [data-table-select], [data-table-sort]',
            strings: {empty: strings.empty_inspector, clearSelection: strings.clear},
            adapter: {
                getTitle: () => {
                    const found = selection();
                    return found ? (found.column ? label(found.model, found.column.name) : found.model.label) : '';
                },
                getActions: () => {
                    const found = selection();
                    if (!found) return [];
                    const {model, column} = found;
                    if (!column) return [{id:'personal-columns', type:'toggle', label:strings.user_controls,
                        checked:state(model).entry.user_columns !== false, disabled:hidden.disabled,
                        onChange:context => edit(model, entry => {
                            if (context.value) delete entry.user_columns; else entry.user_columns = false;
                        })}, {id:'reset-table', label:strings.reset, icon:'bi bi-arrow-counterclockwise',
                        disabled:hidden.disabled || !tableChanged(model),
                        onClick:() => commit(model, state(model).names, {reset:true})}];
                    const shown = state(model).visible.includes(column.name);
                    const last = shown && state(model).visible.length === 1;
                    return [
                        {id:'reset-column', label:strings.column_reset, icon:'bi bi-arrow-counterclockwise',
                            disabled:hidden.disabled || !columnChanged(model, column.name), onClick:() => resetColumn(model, column.name)},
                        {id:'remove-column', label:strings.remove, icon:'bi bi-trash3', variant:'outline-danger',
                            disabled:hidden.disabled || !shown || last,
                            onClick:() => setShown(model, column.name, false)},
                        {id:'shown', type:'toggle', label:strings.shown, checked:shown,
                            title:last ? strings.keepOne : '', disabled:hidden.disabled || last,
                            onChange:context => setShown(model, column.name, context.value)},
                    ];
                },
                getFields: () => {
                    const found = selection();
                    if (!found) return [];
                    const {model, column} = found;
                    if (!column) return [
                        model.sorting && {id:'sorting', type:'custom', fullWidth:true, render:() => sortingPanel.show(model)},
                        model.downloads && {id:'downloads', type:'custom', fullWidth:true, render:() => downloadsPanel.show(model)},
                        model.second_labels?.length && {id:'second-labels', type:'custom', fullWidth:true, render:() => labelsLine(model)},
                    ].filter(Boolean);
                    const header = headerSettings(model, column.name);
                    return [
                        {id:'labels', type:'localized-text', label:strings.labels,
                            languages:Object.entries(languages).map(([code, info]) => ({code, label:info.name || info.label || code})),
                            values:object(header.labels), disabled:hidden.disabled, commitOn:'input',
                            onInput:context => updateHeader(model, column.name, value => {
                                const labels = {...object(value.labels)};
                                if (context.value.trim()) labels[context.language] = context.value.trim();
                                else delete labels[context.language];
                                if (Object.keys(labels).length) value.labels = labels; else delete value.labels;
                            }, false)},
                        {id:'icon', type:'custom', render:() => {
                            const value = headerSettings(model, column.name).icon || '';
                            iconValue.value = value;
                            iconPicker.querySelector('[data-icon-input]').value = value;
                            const preview = iconPicker.querySelector('[data-icon-preview]');
                            preview.className = 'bi ' + (value || 'bi-table');
                            preview.classList.toggle('dlux-icon-picker-preview--empty', !value);
                            iconTarget = value => updateHeader(model, column.name, header => {
                                if (value) header.icon = value; else delete header.icon;
                            }, false);
                            return {node:iconPicker, cleanup:() => { iconTarget = null; iconHolder.appendChild(iconPicker); }};
                        }},
                        ...(model.sorting ? [sortField(model, column.name)] : []),
                    ];
                },
                getAnchor: () => {
                    if (!selected) return null;
                    const section = sections.get(selected.modelKey)?.section;
                    return selected.name ? [...(section?.querySelectorAll('[data-column-header]') || [])]
                        .find(node => node.dataset.columnHeader === selected.name) : section?.querySelector('[data-table-select]');
                },
                clearSelection: () => {
                    const previous = selection();
                    const bySorting = selected?.bySorting;
                    selected = null;
                    render(false);
                    if (previous?.column) focus(previous.model, previous.column.name, '[data-column-handle]');
                    else if (previous) sectionOf(previous.model).section
                        .querySelector(bySorting ? '[data-table-sort]' : '[data-table-select]')?.focus({preventScroll:true});
                },
            },
        });

        hidden.addEventListener('change', () => { if (!writing) render(); }, {signal});
        systemToggle.checked = false;
        systemToggle.addEventListener('change', () => {
            showSystemItems = systemToggle.checked;
            render();
        }, {signal});
        render();
        return () => {
            sections.forEach(({end}) => end());
            sortingPanel.end();
            downloadsPanel.end();
            inspector.destroy();
        };
    }

    window.DluxDom.component('[data-table-column-builder]', start);
})();
