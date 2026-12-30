/* DluxTreeBuilder: arrange entries in levels, next to a list of what can be added.
 *
 *   const builder = DluxTreeBuilder.create(element, place);
 *   builder.load(nodes); builder.nodes(); builder.destroy();
 *   DluxTreeBuilder.component(selector, start); DluxTreeBuilder.whenReady(element, signal, start);
 *
 * `element` holds the markup of dlux/helpers/tree_builder.html. `place` says what the
 * entries are: how one is described, what may hold others and which fields it has. The
 * entries stay the caller's own objects; the builder puts them in order and adds nothing
 * to them. Moving is DluxSortable, the panel of an entry DluxInspectorShell.
 * Contract: docs/tree-builder.md.
 */
(function (root) {
    'use strict';

    /** Where an entry stands. No document needed. */
    const levels = {
        /** `{ siblings, index, parent, level }` of `node`, or null. */
        find(nodes, node, inside, parent = null, level = 0) {
            const index = nodes.indexOf(node);
            if (index >= 0) return { siblings: nodes, index, parent, level };
            for (const other of nodes) {
                const found = levels.find(other[inside] || [], node, inside, other, level + 1);
                if (found) return found;
            }
            return null;
        },

        /** How many levels `node` takes up with what is in it. */
        height(node, inside) {
            return 1 + Math.max(0, ...(node[inside] || []).map((child) => levels.height(child, inside)));
        },
    };

    if (typeof module !== 'undefined' && module.exports) module.exports = { levels };
    if (!root.document || root.DluxTreeBuilder) return;

    const document = root.document;
    const TEXTS = {
        sidebar_reorder: 'Reorder',
        move_up: 'Up',
        move_down: 'Down',
        sidebar_move_root: 'Move To Root',
        sidebar_duplicate: 'Duplicate',
        sidebar_remove_entry: 'Remove',
        navbar_clear_selection: 'Clear selection',
        sortable_moved_list: '{name}: {list}, position {position} of {total}',
        sortable_cancelled: 'Not moved',
        tree_top: 'Top level',
        tree_into: 'New entries go into {name}',
        tree_move_in: 'Into the entry above',
        tree_move_out: 'Out one level',
        tree_levels_full: 'No more than {levels} levels',
        tree_inside: 'Inside',
        tree_empty_folder: 'Drag entries here',
        tree_hint: 'Drag it, or move it with the arrow keys, Home and End. Page Up and Page Down take it to another list, Ctrl and the right arrow into the entry above, Ctrl and the left arrow out one level.',
        tree_hint_flat: 'Drag it, or move it with the arrow keys, Home and End.',
        tree_full: 'No more than {most} entries',
        tree_add_hint: 'Press to add it, or drag it to its place.',
        tree_removed: '{name}: removed',
        tree_all_removed: 'All entries removed',
        tree_used: 'Already added',
    };

    const text = (key, values = {}) => String((root.DLUX_STRINGS && root.DLUX_STRINGS[key]) || TEXTS[key])
        .replace(/\{(\w+)\}/g, (whole, name) => (name in values ? String(values[name]) : whole));

    const GRIP = '.dlux-tree__grip';
    const NAME = '.dlux-tree__name';
    let builders = 0;

    function make(tag, className, parent) {
        const element = document.createElement(tag);
        element.className = className;
        if (parent) parent.append(element);
        return element;
    }

    function button(className, parent) {
        const element = make('button', className, parent);
        element.type = 'button';
        return element;
    }

    const iconClass = (icon) => `bi ${/^[\w -]+$/.test(icon || '') ? icon : ''} dlux-tree__icon`;

    /** The icon, name and small text that an entry shows on either side. */
    function makeFace(parent) {
        const icon = make('i', 'bi', parent);
        icon.setAttribute('aria-hidden', 'true');
        const copy = make('span', 'dlux-tree__copy', parent);
        const label = make('span', 'dlux-tree__label', copy);
        const note = make('small', 'dlux-tree__note', copy);
        label.dir = 'auto';
        return { icon, label, note };
    }

    function drawFace(face, { icon, label, note }) {
        face.icon.className = iconClass(icon);
        face.label.textContent = label || '';
        face.note.textContent = note || '';
        face.note.hidden = !note;
    }

    function create(element, place) {
        const controller = new AbortController();
        const { signal } = controller;
        builders += 1;
        const group = `dlux-tree-builder-${builders}`;
        if (!element.id) element.id = group;
        const { inside } = place;
        const part = (name) => element.querySelector(`[data-tree-${name}]`);
        const tree = part('list');
        const catalog = part('catalog');
        const state = { nodes: place.nodes || [], selected: null, into: null, held: null, lastGroup: null };
        const keys = new WeakMap();
        const rows = new Map();
        const offers = new Map();
        let settling = 0;
        let keyCount = 0;

        const childrenOf = (node) => (node ? node[inside] || [] : state.nodes);
        /** The entries in `parent` (null: the top level), to put one among them. */
        const intoOf = (parent) => {
            if (parent && !parent[inside]) parent[inside] = [];
            return childrenOf(parent);
        };
        const find = (node) => levels.find(state.nodes, node, inside);
        const isRtl = () => root.getComputedStyle(element).direction === 'rtl';
        /** No more entries fit. */
        const isFull = () => Boolean(place.most) && state.nodes.length >= place.most;
        /** The settings around the builder are switched off. */
        const isOff = () => Boolean(element.closest('.is-disabled'));

        function keyOf(node) {
            if (!keys.has(node)) {
                keyCount += 1;
                keys.set(node, `entry-${keyCount}`);
            }
            return keys.get(node);
        }

        const rowOf = (node) => rows.get(keyOf(node));
        const listOf = (node) => (node ? rowOf(node).list : tree);
        const nodeOfList = (list) => {
            const row = rows.get(list.parentElement.getAttribute('data-tree-key'));
            return list === tree || !row ? null : row.node;
        };

        /** Whether `parent` (null: the top level) has room for `node` and what is in it. */
        function fits(parent, node) {
            if (parent && (!place.holds(parent) || (place.topOnly && place.topOnly(node)))) return false;
            return (parent ? find(parent).level + 1 : 0) + levels.height(node, inside) <= place.levels;
        }

        /** Where the next entry goes when `node` is chosen: into it, or into what it stands in. */
        function targetFor(node) {
            const at = node && find(node);
            if (!at) return null;
            return place.holds(node) && at.level + 1 < place.levels ? node : targetFor(at.parent);
        }

        /* Drawing */

        function makeRow(node) {
            const item = make('li', 'dlux-tree__item');
            item.setAttribute('data-tree-key', keyOf(node));
            const line = make('div', 'dlux-tree__row', item);
            const grip = button('dlux-tree__grip', line);
            make('i', 'bi bi-grip-vertical', grip).setAttribute('aria-hidden', 'true');
            const name = button('dlux-tree__name', line);
            const face = makeFace(name);
            const marks = make('span', 'dlux-tree__marks', name);
            const row = { node, item, grip, name, face, marks, list: null, sortable: null };
            if (place.holds(node)) {
                row.list = make('ul', 'dlux-tree__list', item);
                row.list.setAttribute('data-inside', text('tree_inside'));
                row.list.setAttribute('data-empty', text('tree_empty_folder'));
            }
            return row;
        }

        function drawRow(row) {
            const shown = place.describe(row.node);
            const selected = row.node === state.selected;
            drawFace(row.face, shown);
            row.item.classList.toggle('is-folder', Boolean(shown.folder));
            row.item.classList.toggle('is-target', row.node === state.into);
            row.name.classList.toggle('is-active', selected);
            row.name.setAttribute('aria-expanded', String(selected));
            row.grip.setAttribute('aria-label', `${text('sidebar_reorder')}: ${shown.label}`);
            if (row.list) row.list.setAttribute('aria-label', shown.label);
            row.marks.replaceChildren(...(shown.marks || []).map((mark) => {
                const badge = make('span', `badge ${mark.warning ? 'text-bg-warning' : 'dlux-tree__count'}`);
                badge.textContent = mark.text;
                if (mark.name) badge.setAttribute(`data-tree-${mark.name}`, '');
                if (mark.help) badge.setAttribute('data-dlux-tooltip', mark.help);
                return badge;
            }));
        }

        /** Put `items` into `list`, touching only what stands elsewhere. */
        function fill(list, items) {
            Array.from(list.children).forEach((child) => { if (!items.includes(child)) child.remove(); });
            items.forEach((item, index) => {
                if (list.children[index] !== item) list.insertBefore(item, list.children[index] || null);
            });
        }

        function drawLevel(list, nodes, level, drawn) {
            fill(list, nodes.map((node) => {
                const key = keyOf(node);
                if (!rows.has(key)) rows.set(key, makeRow(node));
                drawn.add(key);
                return rows.get(key).item;
            }));
            nodes.forEach((node) => {
                const row = rowOf(node);
                drawRow(row);
                if (!row.list) return;
                row.list.classList.toggle('is-full', level + 1 >= place.levels);
                drawLevel(row.list, childrenOf(node), level + 1, drawn);
            });
        }

        function makeOffer(offer, key) {
            const item = make('li', 'dlux-tree-catalog__item');
            item.setAttribute('data-tree-key', key);
            const press = button('dlux-tree-catalog__add', item);
            const face = makeFace(press);
            const count = make('span', 'badge dlux-tree__count', press);
            const used = make('i', 'bi bi-check2 dlux-tree-catalog__used', press);
            used.setAttribute('role', 'img');
            used.setAttribute('aria-label', text('tree_used'));
            make('i', 'bi bi-plus-lg dlux-tree-catalog__plus', press).setAttribute('aria-hidden', 'true');
            return { item, press, face, count, used };
        }

        function drawOffer(offer, key, folder) {
            const row = offers.get(key) || makeOffer(offer, key);
            row.offer = offer;
            offers.set(key, row);
            drawFace(row.face, offer);
            row.item.classList.toggle('is-folder', folder);
            row.count.textContent = offer.count || '';
            row.count.hidden = !offer.count;
            row.used.hidden = !offer.used;
            return row.item;
        }

        function drawCatalog() {
            const switches = {};
            element.querySelectorAll('[data-tree-switch]').forEach((input) => {
                switches[input.getAttribute('data-tree-switch')] = input.checked;
            });
            const groups = place.catalog({ search: part('search').value.trim(), switches });
            const items = [];
            const drawn = new Set();
            const add = (offer, kind) => {
                const key = `${kind}:${offer.id}`;
                drawn.add(key);
                items.push(drawOffer(offer, key, kind === 'folder'));
            };
            groups.forEach((offered) => {
                if (offered.entry) {
                    add(offered, 'folder');
                } else {
                    const heading = make('li', 'dlux-tree-catalog__heading');
                    heading.textContent = offered.label;
                    items.push(heading);
                }
                offered.entries.forEach((offer) => add(offer, 'page'));
            });
            fill(catalog, items);
            offers.forEach((row, key) => { if (!drawn.has(key)) offers.delete(key); });
            part('catalog-empty').hidden = groups.length > 0;
        }

        function drawInto() {
            const line = part('into');
            line.hidden = !state.into;
            if (state.into) part('into-name').textContent = text('tree_into', { name: place.describe(state.into).label });
        }

        function draw() {
            if (state.selected && !find(state.selected)) state.selected = null;
            if (state.into) state.into = targetFor(state.into);
            const active = element.contains(document.activeElement) ? document.activeElement : null;
            const offered = active && active.closest('.dlux-tree-catalog__add');
            const offeredAt = offered ? Array.from(catalog.querySelectorAll('.dlux-tree-catalog__add')).indexOf(offered) : -1;
            const drawn = new Set();
            drawLevel(tree, state.nodes, 0, drawn);
            rows.forEach((row, key) => {
                if (drawn.has(key)) return;
                if (row.sortable) row.sortable.destroy();
                rows.delete(key);
            });
            rows.forEach((row) => { if (row.list && !row.sortable) row.sortable = sort(row.list); });
            drawCatalog();
            drawInto();
            part('empty').hidden = state.nodes.length > 0;
            const clear = part('remove-all');
            if (clear) clear.disabled = !state.nodes.length;
            const full = part('full');
            if (full) full.hidden = !isFull();
            drawInspector();
            if (active && active.isConnected && document.activeElement !== active) active.focus({ preventScroll: true });
            else if (offered && !active.isConnected) focusOffer(offeredAt);
        }

        /** The entry that was pressed is not on offer any more: go on with the one in its place. */
        function focusOffer(index) {
            const left = Array.from(catalog.querySelectorAll('.dlux-tree-catalog__add'));
            (left[Math.min(Math.max(index, 0), left.length - 1)] || part('search')).focus({ preventScroll: true });
        }

        /* Moving */

        const nameOf = (item) => item.querySelector('.dlux-tree__label').textContent;

        function sort(list) {
            return root.DluxSortable.create(list, {
                items: '[data-tree-key]',
                key: 'data-tree-key',
                handle: `${GRIP}, ${NAME}`,
                hold: NAME,
                group,
                canDrop,
                onChange: moved,
                labels: { item: nameOf, hint: text(place.levels > 1 ? 'tree_hint' : 'tree_hint_flat') },
            });
        }

        function canDrop({ key, to }) {
            if (isOff()) return false;
            const row = rows.get(key);
            if (to === catalog) return Boolean(row);
            if (!row && isFull()) return false;
            const node = row ? row.node : offers.has(key) && offers.get(key).offer.entry;
            return Boolean(node) && fits(nodeOfList(to), node);
        }

        /** An entry was moved, by whatever means: the page shows it already, now the entries follow. */
        function moved({ key, to, index }) {
            const row = rows.get(key);
            const parent = to === catalog ? null : nodeOfList(to);
            const node = row ? row.node : place.make(offers.get(key).offer.entry);
            if (row) {
                const at = find(node);
                at.siblings.splice(at.index, 1);
            }
            if (to !== catalog) intoOf(parent).splice(index, 0, node);
            commit();
            draw();
            if (!row) reveal(node);
            else if (node === state.selected) follow(node);
        }

        function moveTo(node, parent, index) {
            const from = find(node);
            return root.DluxSortable.get(listOf(from.parent)).move(keyOf(node), index, listOf(parent));
        }

        const say = (message) => root.DluxSortable.say(element, message);

        function moveIn(node) {
            const { siblings, index } = find(node);
            const above = siblings.slice(0, index).reverse();
            const parent = above.find((other) => fits(other, node));
            if (parent) moveTo(node, parent, childrenOf(parent).length);
            else say(above.some(place.holds) && !(place.topOnly && place.topOnly(node))
                ? text('tree_levels_full', { levels: place.levels }) : text('sortable_cancelled'));
        }

        function moveOut(node) {
            const { parent } = find(node);
            if (!parent) {
                say(text('sortable_cancelled'));
                return;
            }
            const above = find(parent);
            moveTo(node, above.parent, above.index + 1);
        }

        function insert(node, parent, index) {
            intoOf(parent).splice(index, 0, node);
            state.selected = node;
            state.into = targetFor(node);
            commit();
            draw();
            reveal(node);
            follow(node);
            const { siblings } = find(node);
            say(text('sortable_moved_list', {
                name: place.describe(node).label,
                list: parent ? place.describe(parent).label : text('tree_top'),
                position: index + 1,
                total: siblings.length,
            }));
        }

        function add(item) {
            const { entry } = offers.get(item.getAttribute('data-tree-key')).offer;
            if (isFull()) {
                say(text('tree_full', { most: place.most }));
                return;
            }
            const parent = state.into && fits(state.into, entry) ? state.into : null;
            catalogSortable.move(item.getAttribute('data-tree-key'), childrenOf(parent).length, listOf(parent));
        }

        function remove(node) {
            const { siblings, index, parent } = find(node);
            const name = place.describe(node).label;
            siblings.splice(index, 1);
            commit();
            draw();
            const next = siblings[index] || siblings[index - 1] || parent;
            (next ? rowOf(next).name : part('search')).focus({ preventScroll: true });
            say(text('tree_removed', { name }));
        }

        /** Scroll the list, never the page, to an entry that came in. */
        function reveal(node) {
            const { item, name } = rowOf(node);
            const box = tree.getBoundingClientRect();
            const rect = name.getBoundingClientRect();
            const zoom = root.DluxDom.zoom();
            if (rect.top < box.top) tree.scrollTop -= (box.top - rect.top) / zoom + 8;
            else if (rect.bottom > box.bottom) tree.scrollTop += (rect.bottom - box.bottom) / zoom + 8;
            item.classList.add('is-new');
            root.setTimeout(() => item.classList.remove('is-new'), 1200);
        }

        /** Keep the chosen entry on the screen: its panel shows only beside it. */
        const follow = (node) => rowOf(node).name.scrollIntoView({ block: 'nearest', behavior: 'instant' });

        function commit() {
            place.commit(state.nodes);
        }

        /* The chosen entry and its panel */

        function select(node, byKeyboard) {
            state.held = null;
            state.selected = node;
            state.into = targetFor(node);
            rows.forEach(drawRow);
            drawInto();
            drawInspector();
            const first = byKeyboard && shell.elements.fields.querySelector('input');
            if (first) first.focus({ preventScroll: true });
        }

        function deselect() {
            const node = state.selected;
            const hadFocus = shell.elements.panel.contains(document.activeElement);
            state.selected = null;
            rows.forEach(drawRow);
            if (hadFocus && node) rowOf(node).name.focus({ preventScroll: true });
        }

        function drawInspector() {
            const active = document.activeElement;
            const pressed = shell.elements.panel.contains(active) && active.getAttribute('data-inspector-action');
            shell.render(state.selected);
            if (!pressed || !state.selected) return;
            const actions = Array.from(shell.elements.actions.querySelectorAll('button:not(:disabled)'));
            (actions.find((action) => action.getAttribute('data-inspector-action') === pressed) || actions[0])
                .focus({ preventScroll: true });
        }

        function actionsFor(node) {
            const { siblings, index, parent } = find(node);
            const action = (id, label, icon, onClick, extra) => ({
                id, label, icon: `bi ${icon}`, onClick: () => { if (!isOff()) onClick(); }, ...extra,
            });
            const small = (label, disabled) => ({ iconOnly: true, title: label, disabled });
            const [up, down, inward, outward] = ['move_up', 'move_down', 'tree_move_in', 'tree_move_out'].map((key) => text(key));
            return [
                action('move-up', up, 'bi-arrow-up', () => moving(() => moveTo(node, parent, index - 1)), small(up, index === 0)),
                action('move-down', down, 'bi-arrow-down', () => moving(() => moveTo(node, parent, index + 1)), small(down, index === siblings.length - 1)),
                place.levels > 1 && action('move-in', inward, 'bi-indent dlux-tree-builder__mirrored', () => moving(() => moveIn(node)),
                    small(inward, !siblings.slice(0, index).some((other) => fits(other, node)))),
                place.levels > 1 && action('move-out', outward, 'bi-unindent dlux-tree-builder__mirrored', () => moving(() => moveOut(node)), small(outward, !parent)),
                place.levels > 1 && action('move-root', text('sidebar_move_root'), 'bi-distribute-horizontal',
                    () => moveTo(node, null, state.nodes.length), { disabled: !parent }),
                place.copy && action('duplicate-entry', text('sidebar_duplicate'), 'bi-copy',
                    () => insert(place.copy(node), parent, index + 1)),
                action('remove', text('sidebar_remove_entry'), 'bi-trash3', () => remove(node), { variant: 'outline-danger' }),
                action('clear-selection', text('navbar_clear_selection'), 'bi-x-lg', () => shell.clear(),
                    { iconOnly: true, title: text('navbar_clear_selection'), className: 'dlux-tree-builder__close' }),
            ].filter(Boolean);
        }

        /** A button of the panel moved the entry: the panel waits where it is, so the button can be
         *  pressed again on the same spot, and joins the entry when nothing more comes. */
        function moving(step) {
            const rect = anchorOf().getBoundingClientRect();
            state.held = { ownerDocument: document, parentElement: tree, getBoundingClientRect: () => rect };
            root.clearTimeout(settling);
            settling = root.setTimeout(release, 700);
            step();
        }

        function release() {
            state.held = null;
            shell.reposition();
        }

        const anchorOf = () => state.held || (state.selected ? rowOf(state.selected).name : null);

        const shell = root.DluxInspectorShell.create(part('inspector'), {
            adapter: {
                getActions: ({ selection }) => (selection ? actionsFor(selection) : []),
                getTitle: ({ selection }) => (selection ? place.describe(selection).label : ''),
                getBadge: ({ selection }) => (selection ? place.badge(selection) : ''),
                getFields: ({ selection }) => (selection ? place.fields(selection, () => {
                    const row = rowOf(selection);
                    drawRow(row);
                    drawInto();
                    shell.elements.title.textContent = row.face.label.textContent;
                    commit();
                }) : []),
                getAnchor: anchorOf,
                clearSelection: deselect,
                commit,
            },
            strings: { empty: '' },
            includeClearAction: false,
            presentation: 'popover',
            actionsPlacement: 'panel',
            dismissOnOutsideClick: true,
            dismissIgnoreSelector: `#${root.CSS.escape(element.id)} ${NAME}`,
        });

        /* What a person does */

        const on = (target, type, listener) => target && target.addEventListener(type, listener, { signal });

        on(tree, 'click', (event) => {
            const name = event.target.closest(NAME);
            const row = name && rows.get(name.closest('[data-tree-key]').getAttribute('data-tree-key'));
            if (!row || isOff()) return;
            state.lastGroup = null;
            if (state.selected === row.node) shell.clear();
            else select(row.node, event.detail === 0);
        });
        on(tree, 'keydown', (event) => {
            const inward = { ArrowRight: !isRtl(), ArrowLeft: isRtl() }[event.key];
            const item = event.target.closest(`${GRIP}, ${NAME}`) && event.target.closest('[data-tree-key]');
            if (inward === undefined || !item || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || isOff()) return;
            event.preventDefault();
            const { node } = rows.get(item.getAttribute('data-tree-key'));
            if (inward) moveIn(node);
            else moveOut(node);
        });
        // Escape closes the panel, not the dialog around it.
        on(element, 'keydown', (event) => {
            if (event.key !== 'Escape' || !state.selected) return;
            event.preventDefault();
            event.stopPropagation();
            shell.clear();
        });
        on(catalog, 'click', (event) => {
            const pressed = event.target.closest('.dlux-tree-catalog__add');
            if (!pressed || isOff()) return;
            // The second click of a double click may fall on another entry, which moved up.
            if (event.detail < 2) add(pressed.closest('[data-tree-key]'));
        });
        on(part('search'), 'input', drawCatalog);
        element.querySelectorAll('[data-tree-switch]').forEach((input) => on(input, 'change', drawCatalog));
        const press = (name, listener) => on(part(name), 'click', (event) => { if (!isOff()) listener(event); });
        press('into-top', (event) => {
            const hadFocus = event.currentTarget === document.activeElement;
            state.into = null;
            rows.forEach(drawRow);
            drawInto();
            if (!hadFocus) return;
            const { top } = catalog.getBoundingClientRect();
            focusOffer(Array.from(catalog.querySelectorAll('.dlux-tree-catalog__add'))
                .findIndex((offer) => offer.getBoundingClientRect().top >= top));
        });
        press('add-group', (event) => {
            const node = place.newGroup();
            // Groups added in a row stand side by side, as pages do: the last one is still empty.
            const last = state.lastGroup === state.into && state.into && !childrenOf(state.into).length
                ? find(state.into) : null;
            const into = state.into && fits(state.into, node) ? state.into : null;
            const parent = last ? last.parent : into;
            insert(node, parent, last ? last.index + 1 : childrenOf(parent).length);
            if (event.detail === 0) select(node, true);
            state.lastGroup = node;
        });
        press('add-all', () => {
            const added = place.addAll();
            if (!added.length) return;
            state.nodes.push(...added);
            commit();
            draw();
            reveal(added[0]);
        });
        press('remove-all', (event) => {
            const hadFocus = event.currentTarget === document.activeElement;
            state.nodes.splice(0);
            commit();
            draw();
            if (hadFocus) (part('add-group') || part('search')).focus({ preventScroll: true });
            say(text('tree_all_removed'));
        });

        // Spoken with each new position; a list without levels has only its title to go by.
        const title = document.getElementById(tree.closest('[aria-labelledby]')?.getAttribute('aria-labelledby'));
        tree.setAttribute('aria-label', place.levels > 1 || !title ? text('tree_top') : title.textContent);
        const treeSortable = sort(tree);
        const catalogSortable = root.DluxSortable.create(catalog, {
            items: '[data-tree-key]',
            key: 'data-tree-key',
            handle: '.dlux-tree-catalog__add',
            hold: true,
            unordered: true,
            group,
            canDrop,
            onChange: moved,
            labels: { item: nameOf, hint: text('tree_add_hint'), moved: text('tree_removed'), movedList: text('tree_removed') },
        });
        draw();

        return {
            nodes: () => state.nodes,
            /** Show other entries: nothing is written. */
            load(nodes) {
                state.nodes = nodes;
                state.selected = state.into = null;
                draw();
            },
            destroy() {
                controller.abort();
                root.clearTimeout(settling);
                rows.forEach((row) => { if (row.sortable) row.sortable.destroy(); });
                treeSortable.destroy();
                catalogSortable.destroy();
                shell.destroy();
            },
        };
    }

    /** Run `start` once DluxSortable is on the page; the function it returns runs when `signal`
     *  aborts. Without the file the builders in `element` say so in place of their lists. */
    function whenReady(element, signal, start) {
        root.DluxAssets.load('sortable').then(() => {
            const end = signal.aborted ? null : start();
            if (end) signal.addEventListener('abort', end, { once: true });
        }, () => {
            element.querySelectorAll('[data-tree-builder]').forEach((builder) => {
                builder.classList.add('is-failed');
                builder.querySelector('[data-tree-failed]').hidden = false;
            });
        });
    }

    /** `DluxDom.component()` for a builder that needs DluxSortable from the start. */
    function component(selector, start) {
        root.DluxDom.component(selector, (element, scope) => {
            whenReady(element, scope.signal, () => start(element, scope));
        });
    }

    root.DluxTreeBuilder = { create, component, whenReady };
}(typeof window === 'undefined' ? globalThis : window));
