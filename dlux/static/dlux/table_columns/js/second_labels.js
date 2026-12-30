/* DluxTableSecondLabels: every field that can have a text in the site's other languages, in one list of the Tables and data step.
 *
 * `list(options)` stands below the tables. Fields are ticked, and one bar changes all ticked ones; a line above holds what counts
 * for the whole site. It reads and writes `second_labels` and `second_label_site` of `tables_config`: docs/second-labels.md.
 */
(function () {
    'use strict';

    const { capital, parts: { make, icon, press, choice, fill } } = window.DluxTableSorting;
    const OFF = 'off';
    const SITE = 'site';
    const TYPED = 'typed';
    // A question before the main language changes is answered from what was counted in this time.
    const PATIENCE = 15000;
    let ids = 0;

    function button(text, className = 'btn-outline-secondary') {
        const node = make('button', `btn btn-sm ${className}`, text);
        node.type = 'button';
        return node;
    }

    function tick(text, className) {
        const box = make('div', `form-check ${className}`);
        const input = Object.assign(make('input', 'form-check-input'), { type: 'checkbox', id: `dlux-label-field-${ids += 1}` });
        const label = Object.assign(make('label', 'form-check-label', text), { htmlFor: input.id });
        input.setAttribute('data-dlux-unsaved-ignore', '');
        box.append(input, label);
        return { box, input, label };
    }

    function selectOf(options, className, name) {
        const select = make('select', 'form-select form-select-sm glass-input');
        select.setAttribute('data-dlux-unsaved-ignore', '');
        select.append(...options.map(([value, text]) => new Option(text, value)));
        select.setAttribute('aria-label', name);
        return { select, box: choice(select, className) };
    }

    /** A list with its name before it. No label of a form, which the page draws in its own small letters. */
    function named(name, box) {
        const node = make('span', 'dlux-label-fields__named');
        const text = make('span', 'small', name);
        text.setAttribute('aria-hidden', 'true');
        node.append(text, box);
        return node;
    }

    /** `read()`: the setting as it is on the page, `opened` as the window opened with it, `write(part)` puts `part` into it.
     *  `address`: who answers about the records, '' in the first setup. `about` and `words`: for the texts that DjangoLux adds by itself. */
    function list({ box, groups, strings, languages, read, opened, write, locked, signal, address, about, words }) {
        const host = box.querySelector('[data-label-fields-list]');
        const codes = Object.keys(languages);
        const called = (code) => strings.language_names[code] || fill(strings.language_names.other, { language: languages[code]?.name || code });
        const mains = [...codes.map((code) => [code, called(code)]), [TYPED, strings.typed]];
        const modes = strings.modes.filter(({ mode }) => mode !== OFF);
        const modeName = (mode) => strings.modes.find((one) => one.mode === mode).label;
        const fields = groups.flatMap((group) => group.fields.map((field) => ({ ...field, group, id: `${field.model}.${field.name}` })));
        const ticked = new Set();
        const found = new Map();
        const rows = new Map();
        let shown = new Set();

        // --- what is set ---

        const entryIn = (config, field) => {
            const entry = config.second_labels?.[field.model]?.[field.name];
            return typeof entry === 'string' ? { mode: entry } : entry;
        };
        const siteIn = (config) => ({ mode: 'suggest', main: strings.default_language, ...config.second_label_site });
        /** What the administrator chose, else the project's code, else off. */
        const chosen = (field, config = read()) => entryIn(config, field) || field.start || { mode: OFF };
        /** The same with what comes from the whole site. */
        function inForce(field, config = read()) {
            const own = chosen(field, config);
            const site = siteIn(config);
            const mode = own.mode === SITE ? site.mode : own.mode;
            return {
                mode: mode === 'auto' && field.modes ? 'suggest' : mode, main: own.main || site.main,
                lists: own.lists || field.lists || (strings.lists.length ? [strings.lists[0].key] : []),
            };
        }
        const isOn = (field, config) => chosen(field, config).mode !== OFF;
        const follows = (field) => chosen(field).mode === SITE && !chosen(field).main;
        const mainOf = (field) => inForce(field).main;
        const counts = (field) => codes.includes(mainOf(field));

        function stateOf(field) {
            if (field.no) return field.no;
            const own = chosen(field);
            if (own.mode === OFF) return modeName(OFF);
            const { mode, main, lists } = inForce(field);
            return [
                !entryIn(read(), field) && strings.by_project, follows(field) ? strings.site : strings.own, modeName(mode),
                main === TYPED ? strings.typed : called(main),
                own.lists && strings.lists.filter(({ key }) => lists.includes(key)).map(({ label }) => label).join(', '),
            ].filter(Boolean).join(' \u00b7 ');
        }

        /** `change(entry, field)` gives another entry, or none to take it out, for each of `some`. */
        function apply(some, change) {
            const before = read();
            const all = { ...before.second_labels };
            some.forEach((field) => {
                const { [field.name]: _was, ...others } = all[field.model] || {};
                const next = change({ ...chosen(field, before) }, field);
                // Off holds anyway. One that was there keeps its place, so that deleted records take their texts along.
                const says = next && (next.mode !== OFF || field.start || entryIn(opened, field) || Object.keys(next).length > 1);
                all[field.model] = says ? { ...others, [field.name]: next } : others;
                if (!Object.keys(all[field.model]).length) delete all[field.model];
            });
            write({ second_labels: all });
            const states = new Set(some.map(stateOf));
            say(fill(strings.now, { fields: some.map(({ label }) => label).join(', '), state: [...states].join(' / ') }));
        }

        const say = (text) => { status.textContent = text; };

        // --- what stands in the records ---

        /** `{field: answer}` for the keys `some`. The server answers for a few at a time. `wanted()`: is it still asked for? */
        async function ask(what, some, main, wanted = () => true) {
            const answers = {};
            let left = some;
            const until = Date.now() + PATIENCE;
            while (left.length && wanted() && !signal.aborted && Date.now() < until) {
                const body = new URLSearchParams([['do', what], ...(main ? [['main', main]] : []), ...left.slice(0, 50).map((one) => ['field', one])]);
                const response = await fetch(address, {
                    method: 'POST', credentials: 'same-origin', signal, body,
                    headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '', 'X-Requested-With': 'XMLHttpRequest' },
                });
                if (!response.ok) throw new Error(String(response.status));
                Object.assign(answers, (await response.json()).found);
                left = left.filter((one) => !(one in answers));
            }
            return { answers, all: !left.length };
        }

        /** `asked`: somebody pressed for it. Else only what needs an eye is said. */
        async function look(some, asked) {
            const wanted = some.filter((field) => !field.no);
            if (!address || !wanted.length) return;
            wanted.forEach((field) => { if (asked) found.set(field.id, null); else found.delete(field.id); });
            draw();
            let answers = {};
            try {
                ({ answers } = await ask('look', wanted.map(({ id }) => id)));
            } catch (_error) {
                if (signal.aborted) return;
                say(strings.failed);
            }
            wanted.forEach((field) => { if (answers[field.id]) found.set(field.id, { ...answers[field.id], asked }); else found.delete(field.id); });
            draw();
        }

        /** Another main language that nearly all records of `field` are in, '' without one. */
        function proposed(field) {
            const { verdict, shares } = found.get(field.id) || {};
            const its = verdict === 'clear' ? shares[0][0] : [];
            return its.length === 1 && its[0] !== mainOf(field) && codes.includes(its[0]) ? its[0] : '';
        }

        function foundSaid(field) {
            if (!found.has(field.id)) return '';
            const { verdict, shares, asked } = found.get(field.id) || {};
            if (!verdict) return strings.looking;
            if (!asked && (verdict === 'few' || (verdict === 'clear' && !proposed(field)))) return '';
            const names = (its) => its.map(called).join(' / ');
            if (verdict === 'clear') return fill(strings.found_clear, { share: shares[0][1], language: names(shares[0][0]) });
            if (verdict === 'mixed') return shares.map(([its, share]) => fill(strings.found_part, { share, language: names(its) })).join(' \u00b7 ');
            return strings[`found_${verdict}`];
        }

        const withMain = (main) => ({ main: _main, ...entry }) => (main ? { ...entry, main } : entry);

        const question = make('div', 'dlux-label-fields__question');
        // `{where, choice}`: what was chosen in the menu there, and is not set yet.
        let asking = null;
        let timer = 0;
        const askedIn = (where) => (asking?.where === where ? asking : null);
        function showQuestion(where) { clearTimeout(timer); where.append(question); }
        function end() {
            asking?.where.classList.remove('is-asking');
            asking = null;
            clearTimeout(timer);
            question.remove();
        }
        // A new main language that nobody confirmed yet must not get lost with the save.
        window.addEventListener('submit', (event) => {
            if (!asking || !event.target.contains(box)) return;
            event.preventDefault();
            event.stopImmediatePropagation();
            showQuestion(asking.where);
            question.querySelector('button').focus({ preventScroll: true });
            question.scrollIntoView({ block: 'center' });
            say(question.textContent);
        }, { capture: true, signal });

        /** Change the main language with `go()`, after a question in `where` if records of the fields `some` would be marked for it.
         *  `choice` is what the menu there says until it is answered. */
        async function changeMain(main, some, where, choice, go) {
            end();
            const its = some.filter((field) => isOn(field) && !field.no);
            if (!address || !codes.includes(main) || !its.length) { go(); return; }
            const mine = { where, choice };
            asking = mine;
            where.classList.add('is-asking');
            const text = make('p', 'small mb-0', strings.counting);
            const now = button(strings.ask_now, 'btn-primary');
            const back = button(strings.cancel);
            text.setAttribute('role', 'status');
            now.dataset.mainNow = '';
            const answered = (then) => {
                end();
                then();
                where.querySelector('select:enabled')?.focus({ preventScroll: true });
            };
            now.addEventListener('click', () => answered(go));
            back.addEventListener('click', () => answered(draw));
            question.replaceChildren(text, now, back);
            // What is answered at once makes nothing move twice.
            timer = setTimeout(() => showQuestion(where), 400);
            let turned = 0;
            let missing = 0;
            let more = false;
            try {
                const { answers, all } = await ask('count', its.map(({ id }) => id), main, () => asking === mine);
                Object.values(answers).forEach((one) => { turned += one.turned; missing += one.missing; more = more || one.more; });
                more = more || !all;
            } catch (_error) {
                if (asking === mine) { text.textContent = strings.failed; showQuestion(where); }
                return;
            }
            if (asking !== mine) return;
            if (!missing && !more) { end(); go(); return; }
            text.textContent = fill(more ? strings.ask_more : strings.ask, { language: called(main), turned: turned.toLocaleString('en'), missing: missing.toLocaleString('en') });
            showQuestion(where);
        }

        // --- the line for the whole site ---

        const site = make('div', 'dlux-label-fields__site');
        const siteMain = selectOf(mains, 'dlux-label-fields__choice', `${strings.for_site}: ${strings.main}`);
        const siteMode = selectOf(modes.map(({ mode, label }) => [mode, label]), 'dlux-label-fields__choice', `${strings.for_site}: ${strings.how}`);
        siteMain.select.dataset.siteChoice = 'main';
        siteMode.select.dataset.siteChoice = 'mode';
        const following = make('span', 'small text-muted');
        const help = make('p', 'small text-muted mb-0 dlux-label-fields__help');
        site.append(make('span', 'fw-semibold', strings.for_site), named(strings.main, siteMain.box), named(strings.how, siteMode.box), following, help);
        const setSite = (part) => write({ second_label_site: { ...read().second_label_site, ...part } });
        siteMode.select.addEventListener('change', () => setSite({ mode: siteMode.select.value }));
        siteMain.select.addEventListener('change', () => {
            const main = siteMain.select.value;
            changeMain(main, fields.filter((field) => !chosen(field).main), site, main, () => setSite({ main }));
            draw();
        });

        // --- which fields are shown, and the ways to tick many ---

        const tools = make('div', 'dlux-label-fields__tools');
        const search = Object.assign(make('input', 'form-control form-control-sm glass-input'), { type: 'search', autocomplete: 'off', placeholder: strings.find });
        search.setAttribute('aria-label', strings.find);
        search.setAttribute('data-dlux-unsaved-ignore', '');
        search.dataset.labelFieldsFind = '';
        const show = selectOf(['on', 'names', 'own', 'proposals', 'all'].map((one) => [one, strings[`show_${one}`]]), 'dlux-label-fields__choice', strings.show);
        show.select.dataset.labelFieldsShow = '';
        const tickNames = button(strings.tick_names);
        const lookNow = button(strings.look);
        tickNames.dataset.tickNames = '';
        lookNow.dataset.look = '';
        lookNow.hidden = !address;
        tools.append(search, named(strings.show, show.box), tickNames, lookNow);

        const MATCHES = {
            on: (field) => isOn(field), names: (field) => field.title, own: (field) => isOn(field) && !follows(field),
            proposals: (field) => Boolean(proposed(field)), all: () => true,
        };

        /** Only here a row comes or goes: one that was just changed stays under the hand. */
        function choose() {
            const wanted = search.value.trim().toLocaleLowerCase();
            // The hint of an empty box stands where the page begins.
            search.toggleAttribute('dir', Boolean(search.value));
            if (search.value) search.dir = 'auto';
            const says = (field) => [field.label, field.id, field.group.label, ...(field.group.also || [])].some((text) => text.toLocaleLowerCase().includes(wanted));
            shown = new Set(fields.filter((field) => MATCHES[show.select.value](field) && (!wanted || says(field))));
            draw();
        }
        search.addEventListener('input', choose);
        search.addEventListener('keydown', (event) => {
            if (event.key === 'Enter') event.preventDefault();
            // It empties the box, and would close the window around it too.
            if (event.key === 'Escape' && search.value) event.stopPropagation();
        });
        show.select.addEventListener('change', choose);

        function tickAll(some, on = true) {
            some.forEach((field) => { if (on) ticked.add(field); else ticked.delete(field); });
            // It is about the fields that were ticked.
            if (askedIn(bar)) end();
            draw();
        }
        tickNames.addEventListener('click', () => {
            search.value = '';
            show.select.value = 'names';
            tickAll(fields.filter(({ title }) => title));
            choose();
        });
        lookNow.addEventListener('click', () => look(ticked.size ? [...ticked] : fields.filter((field) => shown.has(field)), true));

        // --- the fields ---

        const listed = make('div', 'dlux-label-fields__list');
        const nothing = make('p', 'small text-muted mb-0 dlux-label-fields__nothing', strings.none_shown);

        function rowOf(field) {
            const node = make('div', 'dlux-label-fields__row');
            node.dataset.secondLabel = field.id;
            const { box: name, input } = tick('', 'dlux-label-fields__name');
            name.querySelector('label').append(make('bdi', '', field.label));
            input.addEventListener('change', () => tickAll([field], input.checked));
            const state = make('span', 'dlux-label-fields__state small');
            state.id = `${input.id}-state`;
            input.setAttribute('aria-describedby', state.id);
            const numbers = make('span', 'dlux-label-fields__numbers small text-muted');
            const use = button('');
            use.dataset.useMain = '';
            use.addEventListener('click', () => {
                const main = proposed(field);
                apply([field], withMain(main === siteIn(read()).main ? '' : main));
                input.focus();
            });
            const more = Object.assign(make('button', 'dlux-label-fields__more small', strings.records), { type: 'button' });
            more.append(icon('bi-chevron-down'));
            more.setAttribute('aria-expanded', 'false');
            more.dataset.records = '';
            const inside = recordsOf(field);
            inside.node.hidden = true;
            more.addEventListener('click', () => {
                inside.node.hidden = !inside.node.hidden;
                node.classList.toggle('is-open', !inside.node.hidden);
                more.setAttribute('aria-expanded', String(!inside.node.hidden));
                inside.draw();
            });
            node.append(name, state, numbers, more, inside.node);
            return {
                node, input,
                draw() {
                    node.hidden = !shown.has(field);
                    if (node.hidden) return;
                    input.checked = ticked.has(field);
                    input.disabled = locked();
                    const { main } = inForce(field);
                    state.textContent = stateOf(field);
                    if (isOn(field) && main !== TYPED && !codes.includes(main)) state.append(' ', make('span', 'dlux-label-fields__warning', fill(strings.main_gone, { language: called(main) })));
                    state.classList.toggle('text-muted', !isOn(field) || follows(field));
                    const other = proposed(field);
                    const texts = ['people', 'automatic', 'outdated'].filter((kind) => field[kind]).map((kind) => fill(strings[kind], { count: field[kind] })).join(' \u00b7 ');
                    use.textContent = fill(strings.use, { language: called(other) });
                    use.disabled = locked();
                    numbers.replaceChildren(...[texts, foundSaid(field)].filter(Boolean).map((text) => make('span', '', text)), ...(other ? [use] : []));
                    more.hidden = !address || (!isOn(field) && !field.automatic);
                    inside.draw();
                },
            };
        }

        /** What can be asked and done about the records of one field. Drawn when somebody opens it. */
        function recordsOf(field) {
            const node = make('div', 'dlux-label-fields__records');
            const count = button('');
            const showThem = button(strings.show_records);
            const answer = make('span', 'small');
            const missing = make('ul', 'dlux-label-fields__missing');
            const line = make('div', 'dlux-label-fields__line');
            answer.setAttribute('role', 'status');
            count.dataset.count = '';
            showThem.dataset.showMissing = '';
            line.append(count, answer, showThem);
            let automatic = null;
            let countedFor = '';

            function forget() { countedFor = ''; answer.textContent = ''; showThem.hidden = true; missing.replaceChildren(); }
            async function during(pressed, work) {
                pressed.disabled = true;
                try { await work(mainOf(field)); } catch (_error) { if (!signal.aborted) answer.textContent = strings.failed; }
                pressed.disabled = locked();
            }
            count.addEventListener('click', () => during(count, async (main) => {
                forget();
                countedFor = main;
                answer.textContent = strings.counting;
                const { missing: many, more } = (await ask('count', [field.id], main)).answers[field.id];
                if (countedFor !== main) return;
                answer.textContent = fill(more ? strings.counted_more : many ? strings.counted : strings.counted_none, { count: many.toLocaleString('en'), language: called(main) });
                showThem.hidden = !many;
            }));
            showThem.addEventListener('click', () => during(showThem, async (main) => {
                const its = (await ask('show', [field.id], main)).answers[field.id];
                missing.replaceChildren(make('li', 'small text-muted', fill(strings.newest, { count: its.length })), ...its.map(({ text, url }) => {
                    const item = make('li', '');
                    const name = make(url ? 'a' : 'bdi', '', text);
                    // The settings on this page may not be saved yet.
                    if (url) Object.assign(name, { href: url, target: '_blank', rel: 'noopener', dir: 'auto' });
                    item.append(name);
                    return item;
                }));
                showThem.hidden = true;
            }));

            return {
                node,
                draw() {
                    if (node.hidden) return;
                    if (!automatic) {
                        automatic = window.DluxAutomaticLabels.records({
                            ...about, strings: strings.record_texts, field, words, locked, signal, resized() {},
                            saved: () => about.wordsSaved() && isOn(field, opened) && JSON.stringify(inForce(field)) === JSON.stringify(inForce(field, opened)),
                            counted(numbers) { Object.assign(field, { people: 0, automatic: 0, outdated: 0 }, numbers); found.delete(field.id); draw(); },
                        });
                        node.append(line, missing, automatic.node);
                        forget();
                    }
                    if (countedFor && countedFor !== mainOf(field)) forget();
                    line.hidden = !isOn(field) || !counts(field) || Boolean(field.no);
                    count.textContent = fill(strings.count, { language: called(mainOf(field)) });
                    automatic.draw(isOn(field) ? inForce(field).mode : OFF);
                },
            };
        }

        const parts = groups.map((group) => {
            const its = fields.filter((field) => field.group === group);
            const node = make('section', 'dlux-label-fields__group');
            const { box: head, input, label } = tick('', 'dlux-label-fields__head');
            label.classList.add('fw-semibold');
            label.append(make('bdi', '', capital(group.label)));
            if (group.also) head.append(make('span', 'small text-muted', fill(strings.also_in, { tables: group.also.join(', ') })));
            input.addEventListener('change', () => tickAll(its.filter((field) => shown.has(field)), input.checked));
            its.forEach((field) => rows.set(field, rowOf(field)));
            node.append(head, ...its.map((field) => rows.get(field).node));
            listed.append(node);
            return {
                draw() {
                    const here = its.filter((field) => shown.has(field));
                    const on = here.filter((field) => ticked.has(field)).length;
                    node.hidden = !here.length;
                    input.checked = here.length > 0 && on === here.length;
                    input.indeterminate = on > 0 && on < here.length;
                    input.disabled = locked();
                },
            };
        });
        listed.append(nothing);

        // --- the bar for the ticked ones ---

        const bar = make('div', 'dlux-label-fields__bar');
        const many = make('span', 'small fw-semibold dlux-label-fields__many');
        const turnOn = button(strings.turn_on, 'btn-primary');
        const turnOff = button(strings.turn_off);
        const asSite = button(strings.same_as_site);
        const asProject = button(strings.as_project);
        const clear = press('dlux-label-fields__clear', strings.clear, 'bi-x-lg');
        clear.title = strings.clear;
        // On a phone the menus stand behind it.
        const more = press('btn btn-sm btn-outline-secondary dlux-label-fields__menus', strings.change, 'bi-sliders');
        more.append(make('span', '', strings.change));
        more.setAttribute('aria-expanded', 'false');
        more.addEventListener('click', () => more.setAttribute('aria-expanded', String(bar.classList.toggle('is-open'))));
        Object.entries({ turnOn, turnOff, asSite, asProject, more, clear }).forEach(([name, node]) => { node.dataset.bar = name; });
        /** A list that names itself: choosing from it changes all ticked ones, whose rows say what holds. */
        function menu(title, options, name) {
            const made = selectOf([['', title], ...options], 'dlux-label-fields__menu', title);
            made.select.dataset.bar = name;
            made.select.options[0].hidden = true;
            return made;
        }
        const mainMenu = menu(strings.main, [[SITE, strings.site], ...mains], 'main');
        const modeMenu = menu(strings.how, [[SITE, strings.site], ...modes.map(({ mode, label }) => [mode, label])], 'mode');
        const listMenu = make('details', 'dlux-label-fields__lists');
        const listTitle = make('summary', 'btn btn-sm btn-outline-secondary', strings.word_lists);
        const listBox = make('div', 'dlux-label-fields__lists-box');
        const listTicks = strings.lists.map(({ key, label }) => {
            const one = tick(label, '');
            one.input.value = key;
            one.input.addEventListener('change', () => apply(onesOn(), (entry, field) => {
                const its = inForce(field).lists.filter((other) => other !== key);
                return { ...entry, lists: one.input.checked ? [...its, key] : its };
            }));
            listBox.append(one.box);
            return one;
        });
        listMenu.dataset.bar = 'lists';
        listMenu.append(listTitle, listBox);
        listMenu.hidden = !strings.lists.length;
        listMenu.addEventListener('keydown', (event) => {
            if (event.key !== 'Escape' || !listMenu.open) return;
            event.stopPropagation();
            listMenu.open = false;
            listTitle.focus();
        });
        document.addEventListener('click', (event) => { if (!listMenu.contains(event.target)) listMenu.open = false; }, { signal });
        bar.append(many, turnOn, turnOff, more, mainMenu.box, modeMenu.box, listMenu, asSite, asProject, clear);

        const some = () => fields.filter((field) => ticked.has(field));
        const onesOn = () => some().filter((field) => isOn(field) && !field.no);

        function turnedOn(change, its) {
            const were = its.filter((field) => isOn(field));
            apply(its, change);
            look(its.filter((field) => !were.includes(field)));
        }
        turnOn.addEventListener('click', () => turnedOn((entry) => ({ ...entry, mode: SITE }), some().filter((field) => !isOn(field) && !field.no)));
        turnOff.addEventListener('click', () => apply(some().filter((field) => isOn(field)), (entry) => ({ ...entry, mode: OFF })));
        asSite.addEventListener('click', () => {
            const main = siteIn(read()).main;
            const its = onesOn();
            changeMain(main, its.filter((field) => mainOf(field) !== main), bar, '', () => apply(its, ({ lists }) => ({ mode: SITE, ...(lists ? { lists } : {}) })));
        });
        asProject.addEventListener('click', () => apply(some().filter((field) => field.start), () => null));
        modeMenu.select.addEventListener('change', () => {
            const mode = modeMenu.select.value;
            // No word list knows people.
            turnedOn((entry, field) => ({ ...entry, mode: mode === 'auto' && field.modes ? 'suggest' : mode }), some().filter((field) => !field.no));
        });
        mainMenu.select.addEventListener('change', () => {
            const value = mainMenu.select.value;
            const main = value === SITE ? '' : value;
            const its = onesOn();
            const next = main || siteIn(read()).main;
            changeMain(next, its.filter((field) => mainOf(field) !== next), bar, value, () => apply(its, withMain(main)));
            draw();
        });
        /** The bar goes, and whoever was in it stays at the field that was ticked last. */
        function untick() {
            const inList = listed.contains(document.activeElement);
            const last = some().filter((field) => shown.has(field)).pop();
            tickAll(some(), false);
            if (!inList) (last ? rows.get(last).input : search).focus({ preventScroll: true });
        }
        clear.addEventListener('click', untick);
        box.addEventListener('keydown', (event) => {
            if (event.key !== 'Escape' || !ticked.size) return;
            // The window around it would close too.
            event.stopPropagation();
            event.preventDefault();
            untick();
        });

        const status = make('p', 'visually-hidden');
        status.setAttribute('role', 'status');
        status.dataset.labelFieldsStatus = '';

        function drawBar() {
            const its = some();
            const on = onesOn();
            const hidden = its.filter((field) => !shown.has(field)).length;
            bar.hidden = !its.length;
            if (!its.length) return;
            many.textContent = fill(hidden ? strings.ticked_hidden : strings.ticked, { count: its.length, hidden });
            const held = document.activeElement;
            mainMenu.select.value = askedIn(bar)?.choice || '';
            modeMenu.select.value = '';
            turnOn.disabled = locked() || !its.some((field) => !isOn(field) && !field.no);
            turnOff.disabled = locked() || !its.some((field) => isOn(field));
            modeMenu.select.disabled = locked() || its.every((field) => field.no);
            [mainMenu.select, ...listTicks.map(({ input }) => input)].forEach((one) => { one.disabled = locked() || !on.length; });
            asSite.disabled = locked() || !on.some((field) => !follows(field));
            asProject.hidden = !its.some((field) => field.start);
            asProject.disabled = locked() || !its.some((field) => field.start && entryIn(read(), field));
            listTicks.forEach(({ input }) => {
                const have = on.filter((field) => inForce(field).lists.includes(input.value)).length;
                input.checked = on.length > 0 && have === on.length;
                input.indeterminate = have > 0 && have < on.length;
            });
            // "Turn on" cannot be pressed twice, and the keyboard would be nowhere.
            if (bar.contains(held) && held.disabled) [turnOn, turnOff, clear].find((one) => !one.disabled).focus({ preventScroll: true });
        }

        function draw() {
            const now = siteIn(read());
            siteMain.select.querySelectorAll('[data-gone]').forEach((one) => one.remove());
            if (now.main !== TYPED && !codes.includes(now.main)) siteMain.select.add(Object.assign(new Option(called(now.main), now.main), { disabled: true }));
            [...siteMain.select.options].filter((one) => one.disabled).forEach((one) => { one.dataset.gone = ''; });
            const main = askedIn(site)?.choice || now.main;
            siteMain.select.value = main;
            siteMode.select.value = now.mode;
            siteMain.select.disabled = siteMode.select.disabled = locked();
            help.textContent = [
                main === TYPED ? strings.typed_help : fill(strings.main_help, { language: called(main) }),
                strings.modes.find(({ mode }) => mode === now.mode).help].join(' ');
            const on = fields.filter((field) => isOn(field) && !field.no);
            const follow = on.filter(follows).length;
            following.textContent = fill(strings.follow, { follow, own: on.length - follow });
            rows.forEach((row) => row.draw());
            parts.forEach((part) => part.draw());
            nothing.hidden = shown.size > 0;
            tickNames.disabled = locked() || !fields.some(({ title }) => title);
            drawBar();
        }

        host.append(site, tools, listed, bar, status);
        box.hidden = codes.length < 2 || !fields.length;
        show.select.value = fields.some((field) => isOn(field)) ? 'on' : 'names';
        choose();

        return {
            draw,
            /** The fields of `model`, a table, that are on. */
            on: (model) => fields.filter((field) => model.second_labels?.includes(field.id) && isOn(field) && !field.no),
            asksWords: () => fields.some((field) => isOn(field) && !field.no && ['suggest', 'auto'].includes(inForce(field).mode)),
            /** Show the fields of the table `label` and go there. */
            find(label) {
                search.value = label;
                show.select.value = 'all';
                choose();
                box.scrollIntoView({ block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
                search.focus({ preventScroll: true });
            },
        };
    }

    window.DluxTableSecondLabels = { list };
}());
