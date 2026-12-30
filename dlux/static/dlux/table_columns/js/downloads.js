/* DluxTableDownloads: what the lists of a model offer as a file, and what the files of its records
 * are called, in the Tables and data step.
 *
 * `panel(options)` is the part "Downloads" in the popover of a table. It reads and writes the entries
 * of the model in `tables_config.downloads` and `tables_config.file_names`: docs/list-downloads.md.
 */
(function () {
    'use strict';

    const { capital, parts: { make, icon, press, choice, fill } } = window.DluxTableSorting;
    const list = (value) => (Array.isArray(value) ? value.filter((one) => typeof one === 'string') : []);
    const same = (one, other) => one.length === other.length && one.every((name, index) => name === other[index]);
    // More fields than this beside those of the table wait behind a button.
    const FEW = 4;
    let ids = 0;

    function sayer(className, name) {
        const node = make('p', `${className} small text-muted mb-0`);
        node.dataset[name] = '';
        return { node, say(text) { node.textContent = text; node.hidden = !text; } };
    }

    function switchFor(text, className) {
        const box = make('div', `form-check form-switch ${className}`);
        const input = make('input', 'form-check-input');
        input.type = 'checkbox';
        input.setAttribute('role', 'switch');
        input.id = `dlux-table-download-${ids += 1}`;
        const label = make('label', 'form-check-label', text);
        label.htmlFor = input.id;
        box.append(input, label);
        return { box, input };
    }

    /** Fields as tiles that are numbered in the order they are pressed. `write(names)` stores the pressed ones.
     *  With `oneStays`, a text, the order means nothing: a tick stands in place of the number, and the last pressed
     *  field cannot be taken out. The text says why. */
    function tiles({ strings, title, locked, write, say, resized, oneStays }) {
        const node = make('div', 'dlux-table-tiles');
        const box = make('div', 'dlux-table-tiles__box');
        box.setAttribute('role', 'group');
        box.setAttribute('aria-label', title);
        const more = press('btn btn-sm btn-outline-secondary dlux-table-tiles__more', '', 'bi-chevron-down');
        more.dataset.tilesMore = '';
        more.prepend(make('span', '', strings.fields));
        const note = sayer('dlux-table-tiles__note', 'tilesNote');
        node.append(box, more, note.node);
        const drawn = new Map();
        let fields = [];
        let chosen = [];
        let most = 0;
        let also = '';
        let open = false;
        let kept = new Set();

        const field = (name) => fields.find((one) => one.name === name);
        const label = (name) => field(name)?.label || name;
        const isLast = (name) => Boolean(oneStays) && chosen.includes(name) && !chosen.some((one) => one !== name && field(one));

        function toggle(name) {
            const place = chosen.indexOf(name);
            if (locked() || (place === -1 && chosen.length >= most)) return;
            if (isLast(name)) { say(oneStays); return; }
            const next = place === -1 ? [...chosen, name] : chosen.filter((one) => one !== name);
            const leaves = place !== -1 && !field(name);
            write(next);
            if (leaves) (box.children[0] || more).focus({ preventScroll: true });
            if (oneStays) return;  // The pressed state says it all.
            const order = next.map((one, index) => `${index + 1} ${label(one)}`).join(' · ');
            say(place === -1 ? fill(strings.tile_place, { name: label(name), place: next.length })
                : [fill(strings.tile_out, { name: label(name) }), order].filter(Boolean).join('. '));
        }

        function tile(name) {
            if (drawn.has(name)) return drawn.get(name);
            const button = make('button', 'dlux-table-tile');
            button.type = 'button';
            button.dataset.tile = name;
            const place = make('span', 'dlux-table-tile__place');
            place.setAttribute('aria-hidden', 'true');
            button.append(place, make('bdi', 'dlux-table-tile__name'));
            button.addEventListener('click', () => toggle(name));
            drawn.set(name, button);
            return button;
        }

        function draw() {
            chosen.forEach((name) => kept.add(name));
            const others = fields.filter((one) => !one.column && !kept.has(one.name));
            const folds = others.length > FEW && fields.some((one) => one.column);
            const names = [
                ...fields.filter((one) => one.column || kept.has(one.name) || !folds || open).map((one) => one.name),
                ...chosen.filter((name) => !field(name)),
            ];
            const wanted = names.map(tile);
            // A tile stays where it is, so the finger and the focus stay on it.
            if (!same(names, [...box.children].map((one) => one.dataset.tile))) box.replaceChildren(...wanted);
            const full = chosen.length >= most;
            wanted.forEach((button) => {
                const name = button.dataset.tile;
                const number = chosen.indexOf(name) + 1;
                const [place, text] = button.children;
                button.setAttribute('aria-pressed', String(number > 0));
                button.setAttribute('aria-label', number && !oneStays ? fill(strings.tile_place, { name: label(name), place: number }) : label(name));
                if (isLast(name)) button.setAttribute('aria-disabled', 'true'); else button.removeAttribute('aria-disabled');
                button.classList.toggle('is-gone', !field(name));
                button.disabled = locked() || (full && !number);
                place.className = `dlux-table-tile__place${number ? ' badge text-bg-primary' : ''}`;
                if (oneStays) place.replaceChildren(...(number ? [icon('bi-check-lg')] : []));
                else place.textContent = number || '';
                text.textContent = label(name);
            });
            more.hidden = !folds;
            more.setAttribute('aria-expanded', String(open));
            const gone = chosen.filter((name) => !field(name));
            const some = chosen.filter((name) => field(name)?.some);
            const partly = chosen.filter((name) => field(name)?.partly);
            note.say([
                also,
                gone.length && `${gone.join(' · ')}: ${strings.gone}`,
                some.length && fill(strings.some_left_out, { field: some.map(label).join(' · ') }),
                partly.length && fill(strings.partly_left_out, { field: partly.map(label).join(' · ') }),
                full && fill(strings.most, { count: most }),
            ].filter(Boolean).join(' '));
        }

        more.addEventListener('click', () => { open = !open; draw(); resized(); });

        return {
            node, label,
            /** `anew`: for another model. `also`: what the note under the tiles begins with. */
            show(next, anew) {
                if (anew) { open = false; kept = new Set(); drawn.clear(); }
                ({ fields, chosen, most, also = '' } = next);
                draw();
            },
            focus() { box.querySelector('button:not(:disabled)')?.focus({ preventScroll: true }); },
        };
    }

    /** A line that says what holds, and opens to change it. */
    function fold(title, name) {
        const node = make('details', 'dlux-table-downloads__fold');
        node.dataset.downloadsFold = name;
        const head = make('summary', 'dlux-table-downloads__summary');
        const now = make('span', 'dlux-table-downloads__now text-muted');
        now.dataset.downloadsNow = '';
        head.append(make('span', 'dlux-table-downloads__what', title), now, icon('bi-chevron-down'));
        const body = make('div', 'dlux-table-downloads__body');
        node.append(head, body);
        return { node, head, body, say(text) { now.replaceChildren(make('bdi', '', text)); now.title = text; } };
    }

    /** A popover that fits is whole in sight already. In a longer one what was opened may be below the edge. */
    function bringUp(opened) {
        const popover = opened.closest('.dlux-inspector-shell__panel');
        let around = popover?.parentElement;
        while (around && !/auto|scroll/.test(getComputedStyle(around).overflowY)) around = around.parentElement;
        around = around || document.scrollingElement;
        if (!popover || popover.offsetHeight <= around.clientHeight) return;
        // The popover may be on its way to its title: that ends here.
        around.scrollTo({ top: around.scrollTop, behavior: 'instant' });
        opened.scrollIntoView({ block: 'nearest' });
    }

    /** `read(model, part)`: the entry of the model in a part of `tables_config`, `write(model, part, entry)` stores it, or
     *  takes it out without one. `label(model, name)`: the header text of a column. `address`: where the name of a real
     *  record is asked for. `locked()`: nothing may change. `say(text)` is read out, `resized()` told of another height. */
    function panel({ strings, address, read, openedWith, write, label, locked, say, resized }) {
        const COLUMNS = 'downloads';
        const NAMES = 'file_names';
        let model = null;
        let anew = true;
        let choosesFiles = false;

        const node = make('div', 'dlux-table-downloads');
        node.dataset.tableDownloads = '';
        node.setAttribute('role', 'group');
        node.setAttribute('aria-label', strings.title);
        const back = press('btn btn-sm btn-outline-secondary', '', 'bi-arrow-counterclockwise');
        back.dataset.downloadsReset = '';
        back.append(make('span', '', strings.use_project));
        const head = make('div', 'dlux-table-sorting__head');
        head.append(make('span', 'form-label small fw-semibold mb-0', strings.title), back);
        const switches = make('div', 'dlux-table-downloads__kinds');
        const kinds = new Map(Object.entries(strings.kinds).map(([kind, text]) => {
            const made = switchFor(text, 'dlux-table-downloads__kind');
            made.input.dataset.downloadsKind = kind;
            made.input.addEventListener('change', () => offer(kind, made.input.checked));
            switches.append(made.box);
            return [kind, made];
        }));
        const source = sayer('', 'downloadsSource');
        const files = make('div', 'dlux-table-downloads__files');
        files.dataset.downloadsFiles = '';
        const given = tiles({ strings, title: strings.files_title, locked, say, resized, oneStays: strings.files_one_stays, write: (names) => choose({ files: names }) });
        files.append(
            make('span', 'small fw-semibold', strings.files_title),
            make('p', 'small text-muted mb-0', `${strings.files_hint} ${strings.files_one_stays}`), given.node);

        const excel = fold(strings.columns_title, 'columns');
        const shown = press('btn btn-sm btn-outline-secondary', '', 'bi-arrow-counterclockwise');
        shown.dataset.downloadsShown = '';
        shown.append(make('span', '', strings.use_shown));
        const columns = tiles({ strings, title:strings.columns_title, locked, say, resized, write: (names) => choose({ columns: names }) });
        excel.body.append(make('p', 'small text-muted mb-0', strings.columns_hint), columns.node, shown);

        const named = fold(strings.names_title, 'names');
        const prefix = switchFor(strings.prefix, 'dlux-table-downloads__prefix');
        prefix.input.dataset.downloadsPrefix = '';
        const before = make('select', 'form-select glass-input');
        before.dataset.downloadsBefore = '';
        before.setAttribute('aria-label', strings.prefix_choice);
        const beforeBox = choice(before, 'dlux-table-downloads__before');
        const text = make('input', 'form-control glass-input dlux-table-downloads__text');
        text.type = 'text';
        text.maxLength = 60;
        text.dir = 'auto';
        text.dataset.downloadsText = '';
        text.setAttribute('aria-label', strings.prefix_text);
        text.placeholder = strings.prefix_text;
        const line = make('div', 'dlux-table-downloads__line');
        line.append(prefix.box, beforeBox, text);
        const names = tiles({ strings, title:strings.names_title, locked, say, resized, write: (fields) => rename({ fields }) });
        const example = make('div', 'dlux-table-downloads__example');
        example.dataset.downloadsExample = '';
        const standard = press('btn btn-sm btn-outline-secondary', '', 'bi-arrow-counterclockwise');
        standard.dataset.downloadsStandard = '';
        standard.append(make('span', '', strings.use_guess));
        named.body.append(make('p', 'small text-muted mb-0', strings.names_hint), line, names.node, example, standard);
        node.append(head, switches, files, source.node, excel.node, named.node);

        const project = () => model.downloads.project;
        /** Do the lists of the model begin with something different here, and did nobody choose yet? */
        const differs = (name) => model.downloads.differs.includes(name) && !Array.isArray(stored(COLUMNS)[name]);
        const stored = (part) => read(model, part) || {};
        const offered = () => (Array.isArray(stored(COLUMNS).offer) ? stored(COLUMNS).offer : project().offer);
        const chosenColumns = () => (Array.isArray(stored(COLUMNS).columns) ? list(stored(COLUMNS).columns) : project().columns);
        const allFiles = () => model.downloads.files.map((one) => one.name);
        /** The file fields that a download holds: all until somebody chooses. None is pressed where each list gives its own. */
        const chosenFiles = () => {
            if (Array.isArray(stored(COLUMNS).files)) return list(stored(COLUMNS).files);
            return differs('files') ? [] : project().files || allFiles();
        };
        /** The rule in force. One that says nothing is kept while the window is open, so that all can be taken out first. */
        const rule = () => ({ ...model.downloads.names.start, ...stored(NAMES) });
        const saysNothing = ({ prefix: kind, text: words, fields }) => !fields.length && (kind === 'none' || (kind === 'custom' && !words.trim()));

        function store(part, entry) {
            write(model, part, entry && Object.keys(entry).length ? entry : null);
            draw();
            resized();
        }

        /** Change `offer`, `columns` or `files`; what the project says anyway is not stored, unless it was. */
        function choose(change) {
            const entry = { ...stored(COLUMNS), ...change };
            const opened = openedWith(model, COLUMNS) || {};
            if (change.files) {
                entry.files = [...allFiles().filter((name) => change.files.includes(name)),
                    ...change.files.filter((name) => !allFiles().includes(name))];
            }
            Object.keys(change).forEach((name) => {
                // Without it each list would go on with its own.
                if (model.downloads.differs.includes(name)) return;
                if (name === 'files' && !project().files) {
                    // All pressed is how it starts: a file field that comes later is in it too.
                    if (same(entry.files, allFiles())) delete entry.files;
                    return;
                }
                if (same(entry[name], project()[name]) && !(name in opened)) delete entry[name];
            });
            store(COLUMNS, entry);
        }

        function offer(kind, on) {
            choose({ offer: model.downloads.kinds.filter((one) => (one === kind ? on : offered().includes(one))) });
        }

        const rename = (change) => store(NAMES, { ...rule(), ...change });

        // The example.
        const known = new Map();
        const listening = new AbortController();
        let running = null;
        let timer = 0;

        /** The name with the fields in brackets, where no record can show it. */
        function pattern() {
            const { prefix: kind, text: words, fields } = saysNothing(rule()) ? model.downloads.names.start : rule();
            const { model: record, types } = model.downloads.names;
            const front = { model: [capital(record)], type: [types[0]], both: [capital(record), types[0]], custom: [words.trim()] }[kind] || [];
            return [...front.filter(Boolean), ...fields.map((name) => `[${names.label(name)}]`)].join('_').replace(/\s+/g, '_');
        }

        function tell(found) {
            const some = Boolean(found?.length);
            const all = some ? found.slice(0, 3) : [pattern()];
            named.say(all[0]);
            example.replaceChildren(make('span', 'small fw-semibold', strings.example), ...all.map((name) => {
                const said = make('bdi', 'dlux-table-downloads__name', name);
                said.dataset.downloadsName = '';
                return said;
            }));
            if (!some) example.append(make('span', 'small text-muted', strings.example_none));
            if (node.isConnected) resized();
        }

        function ask(wait) {
            window.clearTimeout(timer);
            running?.abort();
            const query = new URLSearchParams({ model: model.key, rule: JSON.stringify(stored(NAMES)) }).toString();
            if (known.has(query)) { tell(known.get(query)); return; }
            timer = window.setTimeout(async () => {
                running = new AbortController();
                const { signal } = running;
                let found = [];
                try {
                    const response = await fetch(`${address}?${query}`, {
                        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' }, credentials: 'same-origin', signal,
                    });
                    if (response.ok) {
                        found = list((await response.json()).names);
                        known.set(query, found);
                    }
                } catch (_) { /* The name with the fields in brackets says it too. */ }
                if (!signal.aborted && !listening.signal.aborted) tell(found);
            }, wait);
        }

        function draw() {
            const { downloads } = model;
            const on = offered();
            kinds.forEach(({ box, input }, kind) => {
                box.hidden = !downloads.kinds.includes(kind);
                input.checked = on.includes(kind);
                input.disabled = locked();
            });
            const own = ['offer', 'columns', 'files'].some((name) => name in stored(COLUMNS));
            const declares = downloads.differs.length || project().offer.length || project().columns.length || project().files;
            back.hidden = !own || !declares;
            back.disabled = locked();
            source.say(differs('offer') ? strings.differs : declares && !own ? strings.by_project : '');

            const labelled = (fields) => [...fields.filter((one) => one.column), ...fields.filter((one) => !one.column)]
                .map((one) => ({ ...one, label: label(model, one.name) || one.label }));
            const taken = chosenFiles();
            // With one file field there is nothing to choose, unless a choice says something else. Once there, the tiles stay under the finger.
            choosesFiles = (choosesFiles && !anew) || allFiles().length > 1 || !same(taken, allFiles());
            files.hidden = !on.includes('files_page') || !choosesFiles;
            given.show({ fields: labelled(downloads.files), chosen: taken, most: Infinity, also: differs('files') ? strings.differs : '' }, anew);

            const picked = chosenColumns();
            excel.node.hidden = !on.some((kind) => kind.startsWith('excel'));
            columns.show({ fields: labelled(downloads.columns), chosen: picked, most: strings.max_columns, also: differs('columns') ? strings.differs : '' }, anew);
            excel.say(picked.map(columns.label).join(' · ') || (differs('columns') ? strings.by_project : strings.columns_shown));
            // Greyed and not gone: the tiles stay under the finger.
            shown.disabled = locked() || !(picked.length || differs('columns'));

            named.node.hidden = !downloads.names;
            if (downloads.names) {
                const { prefix: kind, text: words, fields } = rule();
                const types = downloads.names.types.slice(0, 2).join(', ') + (downloads.names.types.length > 2 ? '…' : '');
                prefix.input.checked = kind !== 'none';
                prefix.input.disabled = locked();
                before.replaceChildren(...[
                    ['model', `${strings.name_model} (${capital(downloads.names.model)})`], ['type', `${strings.name_type} (${types})`],
                    ['both', strings.prefix_both], ['custom', strings.prefix_custom],
                ].map(([value, said]) => new Option(said, value, false, value === kind)));
                beforeBox.hidden = kind === 'none';
                before.disabled = locked();
                text.hidden = kind !== 'custom';
                text.disabled = locked();
                if (text.value.trim() !== words) text.value = words;
                names.show({ fields: labelled(downloads.names.fields), chosen: list(fields), most: strings.max_names }, anew);
                standard.disabled = locked() || !Object.keys(stored(NAMES)).length;
                if (anew) { named.say('…'); example.replaceChildren(); }
                ask(anew ? 0 : 250);
            }
            anew = false;
        }

        let last = 'both';
        prefix.input.addEventListener('change', () => {
            if (!prefix.input.checked) last = rule().prefix;
            rename({ prefix: prefix.input.checked ? last : 'none' });
        });
        before.addEventListener('change', () => {
            rename({ prefix: before.value });
            if (before.value === 'custom') text.focus({ preventScroll: true });
        });
        text.addEventListener('input', () => rename({ text: text.value.trim() }));
        text.addEventListener('keydown', (event) => { if (event.key === 'Enter') event.preventDefault(); });
        back.addEventListener('click', () => { store(COLUMNS, null); switches.querySelector('input').focus({ preventScroll: true }); });
        shown.addEventListener('click', () => { choose({ columns: [] }); columns.focus(); });
        standard.addEventListener('click', () => { store(NAMES, null); names.focus(); });
        [excel, named].forEach((one, index, both) => one.head.addEventListener('click', (event) => {
            // By hand, so the popover finds its new place before anything else happens in it.
            event.preventDefault();
            one.node.open = !one.node.open;
            // One at a time, so the popover stays short.
            if (one.node.open) both[1 - index].node.open = false;
            resized();
            if (one.node.open) bringUp(one.node);
        }));

        return {
            node,
            show(next) {
                if (next !== model) {
                    model = next;
                    anew = true;
                    last = 'both';
                    excel.node.open = false;
                    named.node.open = false;
                }
                draw();
                return node;
            },
            end() { window.clearTimeout(timer); running?.abort(); listening.abort(); },
        };
    }

    window.DluxTableDownloads = { panel, parts: { fold, bringUp } };
}());
