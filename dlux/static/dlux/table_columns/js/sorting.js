/* DluxTableSorting: what the rows of a table are sorted by, in the Tables and data step.
 *
 * `rules(options)` answers for the popover of a table and for that of a column, so the two
 * cannot disagree; `panel(options)` is the list in the popover of a table. A sorting is a
 * list of names, `-` in front for downwards, as it is stored. Contract: docs/table-sorting.md.
 */
(function () {
    'use strict';

    const bare = (alias) => alias.replace(/^-/, '');
    const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
    const fill = (text, values) => text.replace(/\{(\w+)\}/g, (whole, key) => (key in values ? values[key] : whole));

    /** `read(model)`: the names stored for a table. `label(model, name)`: the header text of a column. `isShown(model, name)`. */
    function rules({ strings, read, label, isShown }) {
        const most = strings.max_keys || 5;
        const offer = (model) => model.sorting || { fields: [], project: [] };
        const field = (model, alias) => offer(model).fields.find((one) => one.name === bare(alias));
        const inForce = (model) => { const chosen = read(model); return chosen.length ? chosen : offer(model).project; };
        const position = (names, name) => names.findIndex((alias) => bare(alias) === name);

        const self = {
            most, field, inForce, read,
            fixed: (model) => Boolean(offer(model).fixed),
            /** Can the name decide anything, as the table stands now? */
            works(model, alias) {
                const found = field(model, alias);
                return Boolean(found && (!found.shown || isShown(model, found.name)));
            },
            name(model, alias) {
                const found = field(model, alias);
                return (found?.column && label(model, found.name)) || found?.label || bare(alias);
            },
            /** The words for upwards and downwards. */
            words(model, alias) {
                const found = field(model, alias);
                const [up, down] = found?.words || strings.words[found?.kind] || strings.words.other;
                return found?.turned ? [down, up] : [up, down];
            },
            /** The two directions of a field as aliases, the one that people expect first. */
            ways(model, name) {
                const found = field(model, name);
                const down = (found?.kind === 'date') !== Boolean(found?.turned);
                return down ? [`-${name}`, name] : [name, `-${name}`];
            },
            said: (model, alias) => fill(strings.named, {
                field: self.name(model, alias), words: self.words(model, alias)[Number(alias.startsWith('-'))],
            }),
            sentence: (names, model) => names.map((alias) => self.said(model, alias)).join(' · '),
            /** What sorts the table, in one line. */
            source(model) {
                if (self.fixed(model)) return strings.fixed;
                const chosen = read(model);
                if (chosen.length) return self.sentence(chosen, model);
                const project = self.sentence(offer(model).project, model);
                return project ? `${strings.by_project}: ${project}` : strings.by_project;
            },
            /** The sorting with `alias` in it: at its place, or as the first one. */
            put(model, alias) {
                const names = [...inForce(model)];
                const at = position(names, bare(alias));
                if (at === -1) return [alias, ...names];
                names[at] = alias;
                return names;
            },
            without: (model, name) => inForce(model).filter((alias) => bare(alias) !== name),
            has: (model, name) => position(inForce(model), name) !== -1,
            full: (model) => inForce(model).length >= most,
            /** One date of the table, for a table that nobody sorted yet. */
            suggestion(model) {
                if (read(model).length || self.fixed(model)) return '';
                const date = offer(model).fields.find((one) => one.kind === 'date' && one.column && self.works(model, one.name));
                if (!date || (self.full(model) && !self.has(model, date.name))) return '';
                const [alias] = self.ways(model, date.name);
                return offer(model).project[0] === alias ? '' : alias;
            },
            /** What there is to know about one name of a sorting. */
            notes(model, alias, names) {
                const found = field(model, alias);
                if (!self.works(model, alias)) return [strings.gone];
                const above = names.slice(0, names.indexOf(alias)).filter((one) => self.works(model, one));
                const decided = above.find((one) => field(model, one).decides);
                if (decided) {
                    // Said once, on the first one that it makes useless.
                    return decided === above[above.length - 1]
                        ? [fill(strings.no_effect, { field: self.name(model, decided) })] : [];
                }
                return [found.digits && strings.as_text, found.some && strings.some_readers].filter(Boolean);
            },
        };
        return self;
    }

    function make(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function icon(name) {
        const node = make('i', `bi ${name}`);
        node.setAttribute('aria-hidden', 'true');
        return node;
    }

    function press(className, label, glyph) {
        const node = make('button', className);
        node.type = 'button';
        node.appendChild(icon(glyph));
        if (label) node.setAttribute('aria-label', label);
        return node;
    }

    /** A list with its arrow: the themes draw a select without one. */
    function choice(select, className) {
        const box = make('span', `dlux-table-sorting__choice ${className}`);
        box.append(select, icon('bi-chevron-down'));
        return box;
    }

    /** `about`: the rules. `write(model, names)` stores a sorting; an empty one is the project's. `locked()`: nothing may change.
     *  `openedWith(model)`: the sorting that the window opened with. `resized()` is told when the list grows or shrinks. */
    function panel({ strings, about, write, locked, openedWith, resized }) {
        let model = null;
        let sortable = null;
        const listening = new AbortController();
        // A name that was chosen by going on is stored at once and drawn after the press or the key.
        let undrawn = false;
        let held = false;

        const node = make('div', 'dlux-table-sorting');
        node.dataset.tableSorting = '';
        node.setAttribute('role', 'group');
        node.setAttribute('aria-label', strings.sorting);
        const head = make('div', 'dlux-table-sorting__head');
        const back = press('btn btn-sm btn-outline-secondary', '', 'bi-arrow-counterclockwise');
        back.dataset.sortingReset = '';
        back.appendChild(make('span', '', strings.use_project));
        head.append(make('span', 'form-label small fw-semibold mb-0', strings.sorting), back);
        const source = make('p', 'dlux-table-sorting__source small text-muted mb-0');
        source.dataset.sortingSource = '';
        const list = make('ul', 'dlux-table-sorting__list list-unstyled mb-0');
        list.dataset.sortingList = '';
        list.setAttribute('aria-label', strings.sorting);
        const tools = make('div', 'dlux-table-sorting__tools');
        const suggest = press('btn btn-sm btn-outline-primary', '', 'bi-plus-lg');
        suggest.dataset.sortingSuggest = '';
        const suggested = make('span', '');
        suggest.appendChild(suggested);
        const add = make('select', 'form-select glass-input');
        add.dataset.sortingAdd = '';
        add.setAttribute('aria-label', strings.add);
        tools.append(suggest, choice(add, 'dlux-table-sorting__add'));
        const note = make('p', 'dlux-table-sorting__note small text-muted mb-0');
        note.dataset.sortingNote = '';
        node.append(head, source, list, tools, note);

        function change(names, focus) {
            write(model, names);
            draw();
            goTo(focus?.() || add);
        }

        function goTo(control) {
            control.focus({ preventScroll: true });
            // On a phone the popover can be longer than the window.
            control.scrollIntoView({ block: 'nearest' });
        }

        function row(alias, index, names) {
            const name = bare(alias);
            const label = about.name(model, alias);
            const works = about.works(model, alias);
            const item = make('li', 'dlux-table-sorting__row');
            item.dataset.sortingKey = name;
            const grip = press('btn btn-sm dlux-table-sorting__grip', `${strings.move}: ${label}`, 'bi-grip-vertical');
            grip.dataset.sortingGrip = '';
            grip.disabled = locked();
            const title = make('span', 'dlux-table-sorting__name');
            title.title = label;
            title.appendChild(make('bdi', '', label));
            item.append(grip, make('span', 'dlux-table-sorting__place text-muted', String(index + 1)), title);
            if (works) {
                const way = make('select', 'form-select glass-input');
                way.dataset.sortingWay = '';
                way.disabled = locked();
                way.setAttribute('aria-label', `${strings.direction}: ${label}`);
                const words = about.words(model, alias);
                about.ways(model, name).forEach((one) => way.add(new Option(
                    capital(words[Number(one.startsWith('-'))]), one, false, one === alias)));
                way.addEventListener('change', () => {
                    write(model, about.put(model, way.value));
                    // The list stays, so an arrow key on the field can go on.
                    foot();
                    resized();
                });
                item.appendChild(choice(way, 'dlux-table-sorting__way'));
            } else item.classList.add('is-gone');
            const out = press('btn btn-sm dlux-table-sorting__out', `${strings.take_out}: ${label}`, 'bi-x-lg');
            out.dataset.sortingOut = '';
            out.title = strings.take_out;
            out.disabled = locked();
            out.addEventListener('click', () => change(about.without(model, name), () => {
                const left = list.querySelectorAll('[data-sorting-out]');
                return left[Math.min(index, left.length - 1)];
            }));
            item.appendChild(out);
            about.notes(model, alias, names).forEach((text) => {
                const line = make('p', 'dlux-table-sorting__row-note small mb-0');
                if (!works) line.appendChild(icon('bi-exclamation-triangle me-1'));
                line.append(text);
                item.appendChild(line);
            });
            return item;
        }

        /** What stands around the list. */
        function foot() {
            const chosen = about.read(model);
            const fixed = about.fixed(model);
            back.hidden = !chosen.length || fixed;
            back.disabled = locked();
            source.hidden = Boolean(chosen.length) && !fixed;
            source.textContent = about.source(model);
            list.hidden = !chosen.length || fixed;
            tools.hidden = fixed;
            const alias = about.suggestion(model);
            suggest.hidden = !alias;
            suggest.dataset.alias = alias;
            suggest.disabled = locked();
            suggested.textContent = alias ? about.said(model, alias) : '';
            const full = about.full(model);
            add.disabled = locked() || full;
            const replaced = chosen.length && !openedWith(model).length && !(model.sorting.project || []).length;
            note.textContent = [
                full && fill(strings.most, { count: about.most }), replaced && strings.replaces,
            ].filter(Boolean).join(' ');
            note.hidden = fixed || !note.textContent;
        }

        function draw() {
            undrawn = false;
            foot();
            list.replaceChildren(...about.read(model).map(row));
            offer();
            if (node.isConnected) resized();
        }

        /** Draw the name that was added while the focus or a press was on its way to another control. */
        function catchUp() {
            if (!undrawn || held || listening.signal.aborted) return;
            undrawn = false;
            const at = document.activeElement;
            const inside = node.contains(at);
            foot();
            const drawn = list.children.length;
            about.read(model).forEach((alias, index, names) => { if (index >= drawn) list.appendChild(row(alias, index, names)); });
            offer();
            if (node.isConnected) resized();
            if (inside) goTo(at.closest('[hidden]') ? [...list.querySelectorAll('[data-sorting-out]')].pop() || add : at);
        }

        function offer() {
            const groups = [[strings.columns, true], [strings.fields, false]].map(([label, column]) => {
                const group = document.createElement('optgroup');
                group.label = label;
                model.sorting.fields.filter((one) => Boolean(one.column) === column
                    && !about.has(model, one.name) && about.works(model, one.name)).forEach((one) => {
                    const text = about.name(model, one.name);
                    group.appendChild(new Option(one.some ? fill(strings.some, { field: text }) : text, one.name));
                });
                return group;
            }).filter((group) => group.children.length);
            add.replaceChildren(new Option(strings.add, ''), ...groups);
        }

        /** `leaving`: the focus or a press is on its way to another control, which must still be there when it arrives. */
        function addChosen(leaving) {
            if (!add.value || add.disabled) return;
            const [alias] = about.ways(model, add.value);
            add.value = '';  // Leaving the field must not add it again.
            write(model, [...about.inForce(model), alias]);
            if (leaving) {
                undrawn = true;
                window.setTimeout(catchUp);
                return;
            }
            draw();
            goTo(add.disabled ? list.querySelector(`[data-sorting-key="${bare(alias)}"] [data-sorting-way]`) : add);
        }

        // On some systems a key on the closed field already changes it. Then the choice counts
        // once the person says so: with Enter, or by going on.
        let typed = -Infinity;
        add.addEventListener('keydown', (event) => {
            if (event.key === 'Enter' && add.value) {
                event.preventDefault();
                addChosen(false);
            } else if (event.key.length === 1 || /^(Arrow|Page|Home|End)/.test(event.key)) typed = event.timeStamp;
        });
        add.addEventListener('change', (event) => { if (event.timeStamp - typed > 100) addChosen(false); });
        add.addEventListener('blur', () => addChosen(true));
        document.addEventListener('pointerdown', () => { held = true; }, { capture: true, signal: listening.signal });
        // A key too: the release over an open list of the system is never reported.
        ['pointerup', 'pointercancel', 'keydown'].forEach((type) => document.addEventListener(type, () => {
            held = false;
            if (undrawn) window.setTimeout(catchUp);  // The click comes first.
        }, { capture: true, signal: listening.signal }));

        suggest.addEventListener('click', () => {
            const { alias } = suggest.dataset;
            change([alias, ...about.without(model, bare(alias))], () => list.querySelector('[data-sorting-way]'));
        });
        back.addEventListener('click', () => change([], () => (suggest.hidden ? add : suggest)));

        window.DluxAssets.load('sortable').then(() => {
            if (listening.signal.aborted) return;
            sortable = window.DluxSortable.create(list, {
                items: '[data-sorting-key]',
                handle: '[data-sorting-grip]',
                key: 'data-sorting-key',
                axis: 'y',
                disabled: () => locked(),
                labels: { item: (item) => item.querySelector('.dlux-table-sorting__name').textContent },
                onChange: ({ order }) => {
                    const names = about.read(model);
                    write(model, [
                        ...order.map((name) => names.find((alias) => bare(alias) === name)),
                        ...names.filter((alias) => !order.includes(bare(alias))),
                    ], true);
                    draw();
                },
            });
        }).catch(() => {});

        return {
            node,
            show(next) { model = next; draw(); return node; },
            focus() { goTo(list.querySelector('[data-sorting-way]') || (suggest.hidden ? add : suggest)); },
            end() { listening.abort(); if (sortable) sortable.destroy(); },
        };
    }

    window.DluxTableSorting = { rules, panel, capital, parts: { make, icon, press, choice, fill } };
}());
