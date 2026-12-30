/* DluxAutomaticLabels: the known texts for records that are there, and the site's own words, in the Tables and data step.
 *
 * `records(options)` stands below a field on "Automatic", `words(options)` below all tables. The words are one text,
 * `tables_config.label_words`: a line of languages, then a line for each word, parted by tabs. docs/second-labels.md.
 */
(function () {
    'use strict';

    const { parts: { make, press, fill } } = window.DluxTableSorting;
    const FEW = 20;

    const linesOf = (text) => {
        const [codes, ...rows] = (text || '').split('\n').map((line) => line.split('\t'));
        return rows.map((cells) => Object.fromEntries(cells.map((cell, at) => [codes[at], cell]).filter(([code, cell]) => code && cell)));
    };

    /** `lines` as the text that is stored; '' without one. A language that the site has no more keeps its place. */
    function textOf(lines, codes) {
        const all = [...new Set([...codes, ...lines.flatMap(Object.keys)])];
        const kept = lines.filter((line) => Object.values(line).some(Boolean));
        return kept.length ? [all, ...kept.map((line) => all.map((code) => line[code] || ''))].map((cells) => cells.join('\t')).join('\n') : '';
    }

    function button(className, text) {
        const node = make('button', `btn btn-sm ${className}`, text);
        node.type = 'button';
        return node;
    }

    const clean = (text) => text.replace(/\s+/g, ' ').trim();

    function wordInput(languages, code, value, label, longest) {
        const input = make('input', 'form-control form-control-sm glass-input');
        input.value = value;
        const turn = () => { input.dir = input.value ? 'auto' : languages[code]?.dir || 'auto'; };
        input.addEventListener('input', turn);
        turn();
        Object.assign(input, { type: 'text', lang: code, maxLength: longest, autocomplete: 'off', placeholder: languages[code]?.name || code });
        input.setAttribute('aria-label', label);
        input.dataset.word = code;
        input.setAttribute('data-dlux-unsaved-ignore', '');
        return input;
    }

    /** What is there for one `field` on Automatic. `saved()`: is what the window says of it stored? `words` is `words()` from below. */
    function records({ strings, languages, address, field, saved, locked, resized, words, counted, signal }) {
        const node = make('div', 'dlux-automatic-labels');
        const buttons = make('div', 'dlux-automatic-labels__buttons');
        const open = button('btn-outline-secondary', strings.fill);
        const take = button('btn-outline-secondary', strings.take);
        const about = make('div', 'dlux-automatic-labels__about');
        const status = make('p', 'small mb-0');
        status.setAttribute('role', 'status');
        open.dataset.labelsFill = '';
        take.dataset.labelsTake = '';
        buttons.append(open, take);
        node.append(buttons, about, status);
        let running = false;

        async function send(what) {
            const response = await fetch(address, {
                method: 'POST', credentials: 'same-origin', signal,
                headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '', 'X-Requested-With': 'XMLHttpRequest' },
                body: new URLSearchParams({ do: what, model: field.model, field: field.name }),
            });
            if (!response.ok) throw new Error(String(response.status));
            return response.json();
        }

        async function finished(address) {
            while (!signal.aborted) {
                const response = await fetch(address, { cache: 'no-store', credentials: 'same-origin', signal });
                if (!response.ok) throw new Error(String(response.status));
                const job = await response.json();
                if (job.status === 'completed') return job.result;
                if (job.status === 'failed') throw new Error(job.error);
                say(fill(strings.fill_running, { percent: job.progress_percent || 0 }));
                await new Promise((resolve) => { setTimeout(resolve, 1000); });
            }
            return null;
        }

        function say(text) { status.textContent = text; resized(); }
        function close() { about.replaceChildren(); resized(); }

        /** `work()` while nothing else can be pressed here. */
        async function during(pressed, work) {
            if (running) return;
            running = true;
            say('');
            pressed.setAttribute('aria-busy', 'true');
            draw();
            try {
                await work();
            } catch (_error) {
                if (!signal.aborted) say(strings.failed);
            }
            running = false;
            pressed.removeAttribute('aria-busy');
            draw();
        }

        function asked(sentence, yes, go) {
            const row = make('div', 'dlux-automatic-labels__buttons');
            const now = button('btn-primary', yes);
            const back = button('btn-outline-secondary', strings.cancel);
            now.dataset.labelsNow = go;
            back.addEventListener('click', () => { close(); buttons.querySelector('button:not([hidden])')?.focus(); });
            now.addEventListener('click', () => during(now, async () => {
                let answer = await send(go);
                if (answer.async) answer = await finished(answer.status_url);
                if (!answer) return;
                close();
                counted(answer.numbers);
                say(fill(strings[`${go}_done`], { count: answer.count }));
            }));
            row.append(now, back);
            return [make('p', 'small mb-0', sentence), row];
        }

        function folded(title, name, ...children) {
            const part = make('details', 'small');
            part.dataset[name] = '';
            part.append(make('summary', '', title), ...children);
            part.addEventListener('toggle', resized);
            return part;
        }

        function example([original, text]) {
            const item = make('li', '');
            item.append(make('bdi', '', original), ' \u2013 ', make('bdi', '', text));
            return item;
        }

        /** A text that no list knows, with room for the site's own. */
        function unknown([text, often, source]) {
            const row = make('div', 'dlux-automatic-labels__unknown');
            const said = make('bdi', '', text);
            const known = words.of(source, text);
            row.append(said, make('span', 'text-muted', `\u00d7 ${often}`));
            Object.keys(languages).filter((code) => code !== source).forEach((code) => {
                const input = wordInput(languages, code, known?.[code] || '', `${text}, ${languages[code].name}`, words.longest);
                input.disabled = locked();
                input.addEventListener('change', () => { words.put(source, text, code, clean(input.value)); });
                row.append(input);
            });
            return row;
        }

        open.addEventListener('click', () => during(open, async () => {
            const found = await send('preview');
            const parts = found.changed ? asked(fill(strings.fill_said, found), fill(strings.fill_now, { count: found.changed }), 'fill')
                : [make('p', 'small mb-0', fill(strings.fill_said, found))];
            if (found.turned) parts.splice(1, 0, make('p', 'small mb-0', fill(strings.fill_turned, found)));
            if (found.more) parts.splice(1, 0, make('p', 'small text-muted mb-0', fill(strings.fill_part, { count: found.records })));
            const list = make('ul', 'mb-0');
            list.append(...found.examples.map(example));
            about.replaceChildren(...parts,
                ...(found.examples.length ? [folded(strings.fill_examples, 'labelsExamples', list)] : []),
                ...(found.texts.length ? [folded(strings.fill_unknown, 'labelsUnknown', make('p', 'text-muted mb-1', strings.fill_unknown_hint),
                    ...found.texts.map(unknown))] : []));
            resized();
        }));
        take.addEventListener('click', () => {
            say('');
            about.replaceChildren(...asked(fill(strings.take_sure, { count: field.automatic }), strings.take_now, 'take'));
            resized();
        });

        function draw(mode = node.dataset.mode) {
            if (mode !== node.dataset.mode) about.replaceChildren();
            node.dataset.mode = mode;
            const ready = saved();
            open.hidden = mode !== 'auto';
            take.hidden = !field.automatic;
            node.hidden = !address || (open.hidden && take.hidden && !status.textContent);
            open.disabled = locked() || running || !ready;
            take.disabled = locked() || running;
            about.querySelectorAll('button').forEach((one) => { one.disabled = running || (one.dataset.labelsNow === 'fill' && !ready); });
            if (mode === 'auto' && !ready) say(strings.fill_first);
            else if (status.textContent === strings.fill_first) say('');
        }

        return { node, draw };
    }

    /** The site's own words, in `box`. `read()` and `write(text)`: the stored text. */
    function words({ box, strings, languages, read, write, locked }) {
        const codes = Object.keys(languages);
        const host = box.querySelector('[data-label-words-list]');
        const search = make('input', 'form-control form-control-sm glass-input');
        const list = make('div', 'dlux-label-words__list');
        const note = make('p', 'small text-muted mb-0');
        const head = make('div', 'dlux-label-words__head');
        const add = button('btn-outline-secondary', strings.add);
        const more = button('btn-outline-secondary', '');
        Object.assign(search, { type: 'search', dir: 'auto', autocomplete: 'off', placeholder: strings.find });
        search.setAttribute('aria-label', strings.find);
        search.setAttribute('data-dlux-unsaved-ignore', '');
        search.dataset.wordsFind = '';
        add.dataset.wordsAdd = '';
        more.dataset.wordsMore = '';
        note.setAttribute('role', 'status');
        list.style.setProperty('--dlux-languages', codes.length);
        head.append(add, search);
        host.append(head, note, list, more);
        let lines = [];
        let stored = null;
        let all = false;

        function store() {
            stored = textOf(lines, codes);
            write(stored);
            tell();
        }

        function tell() {
            const half = lines.some((line) => Object.values(line).filter(Boolean).length === 1);
            note.textContent = lines.length >= strings.most ? fill(strings.full, { count: strings.most }) : half ? strings.half : '';
            add.disabled = locked() || lines.length >= strings.most;
        }

        function rowOf(line) {
            const row = make('div', 'dlux-label-words__line');
            const inputs = codes.map((code) => {
                const input = wordInput(languages, code, line[code] || '', languages[code].name, strings.longest);
                input.disabled = locked();
                input.addEventListener('input', () => { line[code] = clean(input.value); store(); });
                input.addEventListener('paste', (event) => {
                    const pasted = event.clipboardData.getData('text/plain').replace(/\r/g, '').replace(/\n+$/, '');
                    if (!/[\t\n]/.test(pasted)) return;
                    event.preventDefault();
                    const from = codes.indexOf(code);
                    const rows = pasted.split('\n').map((text) => text.split('\t').map(clean));
                    rows.forEach((cells, at) => {
                        const one = at ? {} : line;
                        cells.slice(0, codes.length - from).forEach((cell, place) => { one[codes[from + place]] = cell; });
                        if (at && lines.length < strings.most) lines.splice(lines.indexOf(line) + at, 0, one);
                    });
                    store();
                    draw();
                });
                input.addEventListener('keydown', (event) => {
                    if (event.key !== 'Enter' || event.isComposing) return;
                    event.preventDefault();
                    if (code === codes[codes.length - 1]) add.click();
                    else inputs[codes.indexOf(code) + 1].focus();
                });
                return input;
            });
            const out = press('btn btn-sm btn-outline-secondary', '', 'bi-x-lg');
            out.setAttribute('aria-label', `${strings.remove}: ${Object.values(line).filter(Boolean).join(', ')}`);
            out.title = strings.remove;
            out.disabled = locked();
            out.addEventListener('click', () => {
                const next = row.nextElementSibling || row.previousElementSibling;
                lines.splice(lines.indexOf(line), 1);
                store();
                draw();
                (next ? list.children[Math.min(list.children.length - 1, [...list.children].indexOf(next))]?.querySelector('input') : null) || add.focus();
            });
            row.append(...inputs, out);
            return row;
        }

        function draw() {
            const wanted = search.value.trim().toLocaleLowerCase();
            const found = lines.filter((line) => !wanted || Object.values(line).some((text) => text.toLocaleLowerCase().includes(wanted)));
            const shown = all ? found : found.slice(0, FEW);
            search.hidden = lines.length <= FEW;
            list.replaceChildren(...shown.map(rowOf));
            more.hidden = shown.length === found.length;
            more.textContent = fill(strings.more, { count: found.length });
            tell();
        }

        search.addEventListener('input', draw);
        search.addEventListener('keydown', (event) => { if (event.key === 'Enter') event.preventDefault(); });
        more.addEventListener('click', () => { all = true; draw(); });
        add.addEventListener('click', () => {
            // The newest first, where it is seen however long the list is.
            search.value = '';
            const empty = lines.find((line) => !Object.values(line).some(Boolean));
            if (!empty) lines.unshift({});
            draw();
            list.children[empty ? lines.indexOf(empty) : 0]?.querySelector('input').focus();
        });

        return {
            longest: strings.longest,
            /** Shown where a field asks for words, or while there are any. */
            show(asked) {
                const text = read();
                if (text !== stored) {
                    stored = text;
                    lines = linesOf(text);
                    draw();
                }
                box.hidden = codes.length < 2 || !(asked || lines.length);
                tell();
            },
            of: (source, text) => lines.find((line) => line[source]?.toLocaleLowerCase() === text.toLocaleLowerCase()),
            put(source, text, code, answer) {
                const line = lines.find((one) => one[source]?.toLocaleLowerCase() === text.toLocaleLowerCase());
                if (line) line[code] = answer;
                else if (answer && lines.length < strings.most) lines.unshift({ [source]: text, [code]: answer });
                store();
                draw();
            },
        };
    }

    window.DluxAutomaticLabels = { records, words };
}());
