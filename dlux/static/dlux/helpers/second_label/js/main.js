/* The text of a field in the site's other languages, in a small pill below its input.
 *
 * The input says in `data-dlux-second-labels` how it takes one and which are there; what somebody
 * gives goes with the form as `<name>--second-<language>`: docs/second-labels.md, "The pill".
 *
 * The line for the pill is always there, so nothing moves, and nothing stands in the input itself.
 * The pill takes no focus by itself, Tab passes it, and an answer that is late, wrong or missing
 * shows nothing. While somebody types nothing turns amber: that waits for the end of the word. A field with a main language wants the text in it on top: what was typed in another
 * one goes below as soon as somebody gives the main one, and only then.
 */
(function () {
    'use strict';

    const INPUT = '[data-dlux-second-labels]:not([data-dlux-second-labels="off"])';
    const PREFERENCE = 'second_label_suggestions';
    const WAIT = 600;
    const LONGEST_ASKED = 200;
    const SHORT = { ar: '\u0639' };
    // In a field with a main language fewer letters tell nothing, and these states wait until typing has stopped.
    const FEW = 3;
    const AMBER = ['missing', 'was'];
    // The place in the state of a page's visit.
    const VISIT = 'dluxSecondLabels';
    // Drawn here: the dark themes give every icon of the font one colour.
    const ICONS = {
        yes: 'M4 12.5 9.5 18 20 6.5', edit: 'M4 20l1-4L16.5 4.5a2 2 0 0 1 3 3L8 19z', no: 'M6 6l12 12M18 6 6 18',
        swap: 'M8 20V5M4 9l4-4 4 4M16 4v15M12 15l4 4 4-4', same: 'M5 9h14M5 15h14',
    };

    const t = (key, fallback) => window.DLUX_STRINGS?.[key] || fallback;
    const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_all, name) => values[name]);

    // --- the rules of dlux/second_labels.py, for what is typed and not sent yet ---

    // The spellings of alef, of haa and of yaa.
    const SAME = { '\u0623': '\u0627', '\u0625': '\u0627', '\u0622': '\u0627', '\u0671': '\u0627', '\u0629': '\u0647', '\u0649': '\u064a' };
    const ARABIC = /[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]/;
    const LATIN = /[A-Za-z\u00c0-\u024f\u1e00-\u1eff]/;
    const ARABIC_SCRIPT = ['ar', 'fa', 'ur', 'ps', 'ku', 'ckb', 'ug', 'sd'];

    const lettersOf = (text) => text.match(/\p{L}/gu) || [];
    const inArabicScript = (code) => ARABIC_SCRIPT.includes(code.split('-')[0]);

    /** What two spellings of the same original have in common. */
    const fold = (text) => text.normalize('NFC').trim().replace(/\s+/g, ' ').toLowerCase()
        .replace(/[\u0640\u064b-\u0652]/g, '').replace(/[\u0622\u0623\u0625\u0671\u0629\u0649]/g, (letter) => SAME[letter]);

    /** The one of `codes` that `text` is in without a doubt, or ''. The server refuses a text in it. */
    function surelyIn(text, codes) {
        const letters = lettersOf(text);
        const found = [['ar', ARABIC], ['en', LATIN]].find(([language, script]) => {
            const alike = codes.filter((code) => inArabicScript(code) === inArabicScript(language));
            return letters.length && alike.length === 1 && alike[0] === language && letters.every((letter) => script.test(letter));
        });
        return found ? found[0] : '';
    }

    const scriptOf = (code) => (inArabicScript(code) ? 'arabic' : 'latin');
    const scriptIn = (letter) => (ARABIC.test(letter) ? 'arabic' : LATIN.test(letter) ? 'latin' : 'other');

    /** With a digit, of one or two letters, or up to five Latin capitals: the same in every language. */
    function sameEverywhere(word) {
        const letters = lettersOf(word);
        const all = letters.join('');
        return letters.length < 3 || /\p{N}/u.test(word)
            || (letters.length <= 5 && letters.every((letter) => LATIN.test(letter)) && all === all.toUpperCase() && all !== all.toLowerCase());
    }

    /** Is `text` in the language `main` of its field ("right"), in another of `codes`, which stand in `its` ("turned"), or can nobody tell ("unsure")? */
    function told(text, main, codes) {
        if (!codes.includes(main)) return { how: 'unsure', its: [] };
        const words = text.normalize('NFC').replace(/[\p{M}\u0640]/gu, '').match(/[\p{L}\p{N}]+(?:['\u2019.&-][\p{L}\p{N}]+)*/gu) || [];
        const scripts = new Set(words.filter((word) => !sameEverywhere(word)).flatMap(lettersOf).map(scriptIn));
        const [only] = scripts.size === 1 ? scripts : [''];
        if (only === scriptOf(main)) return { how: 'right', its: [main] };
        const its = codes.filter((code) => only === scriptOf(code));
        return { how: its.length ? 'turned' : 'unsure', its };
    }

    function likelyIn(text, page) {
        const letters = lettersOf(text);
        const arabic = 2 * letters.filter((letter) => ARABIC.test(letter)).length >= letters.length;
        if (arabic === inArabicScript(page)) return page;
        return arabic ? 'ar' : 'en';
    }

    // --- parts ---

    function make(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function icon(path) {
        const [svg, drawn] = ['svg', 'path'].map((tag) => document.createElementNS('http://www.w3.org/2000/svg', tag));
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('aria-hidden', 'true');
        drawn.setAttribute('d', path);
        svg.append(drawn);
        return svg;
    }

    function button(kind, label, press) {
        const node = make('button', `dlux-second__button is-${kind}`);
        node.type = 'button';
        node.tabIndex = -1;
        node.title = label;
        node.setAttribute('aria-label', label);
        if (ICONS[kind]) node.append(icon(ICONS[kind]));
        // The focus stays where it is, and with it the keyboard of a phone.
        node.addEventListener('mousedown', (event) => event.preventDefault());
        node.addEventListener('click', press);
        return node;
    }

    /** What the line goes below: the input, or the group that draws it together with others. */
    function hostOf(input) {
        const parent = input.parentElement;
        if (parent.matches('.input-group, .form-floating')) return parent;
        const { display, flexDirection } = getComputedStyle(parent);
        const alone = parent.querySelectorAll('input:not([type="hidden"]), select, textarea').length === 1;
        return display.includes('flex') && flexDirection.startsWith('row') && alone ? parent : input;
    }

    function markOf(input) {
        try {
            return JSON.parse(input.getAttribute('data-dlux-second-labels'));
        } catch (_error) {
            return null;
        }
    }

    async function suggested(mark, language, text, signal) {
        const path = '/sys/api/second-label/';
        const response = await fetch(window.dluxEndpoint ? window.dluxEndpoint('secondLabel', {}, path) : path, {
            method: 'POST', signal,
            headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '' },
            body: new URLSearchParams({ model: mark.model, field: mark.field, language, text }),
        });
        return response.ok ? String((await response.json()).text || '') : '';
    }

    // --- one input ---

    function start(input, scope) {
        const mark = markOf(input);
        if (!mark) return undefined;
        const page = document.documentElement.lang.split('-')[0];
        const codes = Object.keys(mark.languages);
        const nameOf = (code) => mark.languages[code].name;
        // As the page calls it: "Arabic".
        const calledIn = (code, key, fallback) => fill(t(key, fallback), { language: mark.languages[code].said });
        const inLanguage = (code) => calledIn(code, 'second_label_in', 'Text in {language}');
        // '' where whatever stands on top is the original.
        const main = mark.main || '';
        const how = (text) => told(text, main, codes).how;
        const turned = () => how(input.value) === 'turned';

        // `of` is the original that a text was written for, null where the page does not know it. A text that fits goes by
        // what the page was drawn with: the Back button puts what was typed in its place, and says nothing.
        const opened = Object.fromEntries(Object.entries(mark.texts).filter(([code]) => codes.includes(code)).map(([code, one]) => [code, {
            text: one.text, byPerson: one.by_person, stored: one.stored, touched: Boolean(one.touched),
            of: one.fits ? input.defaultValue : one.of ?? null,
        }]));
        let texts = { ...opened };
        let offer = null;
        let chosen = '';
        let code = '';
        let editing = false;
        let shown = '';
        let state = '';
        let typing = false;
        let timer = 0;
        let request = null;
        const dismissed = new Set();
        // The last text in the main language that stood on top, before somebody typed over it.
        const first = mark.was || (how(input.defaultValue) === 'right' ? input.defaultValue : '');
        let before = first;
        let pending = false;  // a text for the main language that was typed here and has not gone up
        let refused = '';     // one that was typed for it and is in another language
        let waiting = '';     // one that waits for somebody to say what language the top is in
        let picked = '';      // and what was said
        let undo = null;      // the places before the last change of them
        let ours = false;

        const host = hostOf(input);
        const rtl = getComputedStyle(host.parentElement).direction === 'rtl';
        const box = make('div', 'dlux-second');
        const line = make('div', 'dlux-second__line');
        const status = make('span', 'visually-hidden');
        status.setAttribute('role', 'status');
        box.append(line, status);
        // A row that a script copied brings the line of the input it was copied from.
        if (host.nextElementSibling?.matches('.dlux-second')) host.nextElementSibling.remove();
        host.after(box);
        if (host !== input) {
            // Directly below the group, with the group's own space under both.
            const { marginBottom } = getComputedStyle(host);
            Object.assign(box.style, { marginTop: `-${marginBottom}`, marginBottom });
        }
        input.classList.add('dlux-second-input');
        box.classList.toggle('is-grouped', host !== input);

        const fits = (one) => one.of !== null && fold(one.of) === fold(input.value);
        const offerNow = () => (offer && offer.code === code && offer.of === input.value ? offer : null);

        /** The languages that the original can have a text in, the one it is likely in itself last. */
        function languages() {
            if (main) {
                const { how: state, its } = told(input.value, main, codes);
                const others = codes.filter((one) => one !== main && !its.includes(one)).sort((a, b) => Number(b === page) - Number(a === page));
                if (state === 'right') return others;
                return state === 'turned' || texts[main]?.text ? [main, ...others] : [...others, main];
            }
            const own = surelyIn(input.value, codes);
            const likely = own || (lettersOf(input.value).length ? likelyIn(input.value, page) : page);
            const place = (one) => (one === likely ? 2 : Number(one !== page));
            return codes.filter((one) => one !== own || texts[one]?.stored).sort((a, b) => place(a) - place(b));
        }

        /** What goes with the form: what somebody gave, and nothing that the server would refuse. */
        function post() {
            box.querySelectorAll('input[type="hidden"]').forEach((field) => field.remove());
            if (!lettersOf(input.value).length) return;
            const hold = (name, value) => {
                const field = make('input', '');
                Object.assign(field, { type: 'hidden', name, value });
                if (input.hasAttribute('form')) field.setAttribute('form', input.getAttribute('form'));
                box.append(field);
            };
            languages().filter((one) => texts[one]?.touched).forEach((one) => {
                const name = `${input.name}--second-${one}`;
                hold(name, texts[one].text);
                // Nobody said that it is still right: it is kept with the original it was given for.
                if (!fits(texts[one])) hold(`${name}-of`, texts[one].of);
            });
        }

        function give(text) {
            const was = opened[code];
            if (was && !was.touched && was.byPerson && was.text === text && fits(was)) texts[code] = was;
            else if (text || was?.stored) texts[code] = { text, byPerson: true, stored: Boolean(was?.stored), touched: true, of: input.value };
            else delete texts[code];
            post();
        }

        const isInside = () => box.contains(document.activeElement);

        function done(inside = isInside()) {
            editing = false;
            if (inside) input.focus({ preventScroll: true });
            draw(true);
        }

        function answer(text) {
            give(text);
            done();
        }

        // --- the places, in a field with a main language ---

        /** The languages that the top may be in. */
        const ofTop = () => (turned() ? told(input.value, main, codes).its : codes.filter((one) => one !== main));

        function languageOfTop() {
            const its = ofTop();
            if (its.includes(picked)) return picked;
            return its.length === 1 ? its[0] : its.find((one) => one === page) || '';
        }

        /** `text` on top, as if it was typed there: for autofill, the unsaved guard and what a project listens to. */
        function put(text) {
            if (how(text) === 'right') before = text;
            input.value = text;
            ours = true;
            ['input', 'change'].forEach((name) => input.dispatchEvent(new Event(name, { bubbles: true })));
            ours = false;
            // A script of the project may have written it another way.
            if (input.value !== text) Object.keys(texts).forEach((one) => { if (texts[one].of === text) texts[one] = { ...texts[one], of: input.value }; });
            post();
        }

        /** `text`, in the main language, goes on top, and what stood there below. False: it stays below, and nothing was changed. */
        function swap(text) {
            if (how(text) === 'turned') { refused = text; return false; }
            const [was, own] = [input.value, languageOfTop()];
            if (!own) { waiting = text; return false; }
            undo = { top: was, text, texts: { ...texts } };
            // Only the places change: a third language stays right.
            Object.keys(texts).forEach((one) => { if (one !== main && fits(texts[one])) texts[one] = { ...texts[one], of: text }; });
            delete texts[main];
            texts[own] = { text: was.trim(), byPerson: true, stored: Boolean(texts[own]?.stored), touched: true, of: text };
            [editing, offer, pending, refused, waiting, picked, chosen] = [false, null, false, '', '', '', own];
            put(text);
            return true;
        }

        function swapBack() {
            const { top, text } = undo;
            texts = { ...undo.texts, [main]: { text, byPerson: true, stored: Boolean(undo.texts[main]?.stored), touched: true, of: top } };
            [undo, chosen] = [null, main];
            put(top);
        }

        /** Somebody accepts `text` for the language that is shown. */
        function accept(text) {
            if (code !== main || !(turned() || picked) || !text) { answer(text); return; }
            const inside = isInside();
            if (swap(text)) { done(inside); return; }
            // It waits for an answer now: the field that goes here must not count as left.
            [editing, pending] = [false, false];
            if (refused) { drop(); post(); } else give(text);
            draw(true);
            if (inside) line.querySelector('.is-choice, .dlux-second__input')?.focus();
        }

        /** What was typed below for the main language is not in it: what was there stays. */
        function drop() {
            pending = false;
            if (opened[main]) texts[main] = opened[main];
            else delete texts[main];
        }

        /** Nobody is in the field any more, or the form goes: what was typed below for the main language goes up. Did it? */
        function leave() {
            const [text, was] = [texts[main]?.text, pending];
            pending = false;
            if (!was || !text) return false;
            if (turned()) {
                const up = swap(text);
                waiting = '';
                return up;
            }
            if (how(input.value) === 'unsure') texts[main] = { ...texts[main], of: input.value };
            post();
            return true;
        }

        const swapButton = (press) => button('swap', t('second_label_on_top', 'Put on top'), press);
        const sameIn = (one) => calledIn(one, 'second_label_same', 'Same in {language}');
        const sameButton = (...words) => {
            const node = button('same', sameIn(main), () => {
                [refused, pending] = ['', false];
                answer(input.value.trim());
            });
            node.append(...words);
            return node;
        };

        /** Beside an accepted text: the way back after a change of places, and up beside a top that nobody can place. */
        function placesOf(one) {
            if (undo && fold(one.text) === fold(undo.top)) return [swapButton(() => { const inside = isInside(); swapBack(); done(inside); })];
            const own = languageOfTop();
            // What stands there already is not written over.
            const free = !own || !texts[own]?.text || !fits(texts[own]);
            return main && code === main && !turned() && free ? [swapButton(() => {
                const inside = isInside();
                if (swap(one.text)) done(inside);
                else draw(true);
            })] : [];
        }

        /** The letter of a language stands only before a text that is in it. */
        function pill(kind, text, ...parts) {
            const node = make('span', `dlux-second__pill is-${kind}`);
            node.setAttribute('role', 'group');
            node.setAttribute('aria-label', inLanguage(code));
            if (text && told(text, code, codes).how !== 'turned') {
                const language = make('b', 'dlux-second__code', SHORT[code] || code.toUpperCase());
                language.setAttribute('aria-hidden', 'true');
                node.append(language);
            }
            node.append(...parts);
            return node;
        }

        function said(text) {
            const node = make('bdi', 'dlux-second__text', text);
            node.lang = code;
            node.title = text;
            return node;
        }

        const note = (text) => Object.assign(make('span', 'dlux-second__note', text), { title: text });
        const notIn = (one) => calledIn(one, 'second_label_not_in', 'This is not {language}');

        /** What is to be said behind an accepted text. */
        function noteOf(one) {
            if (!one.byPerson) return [note(t('second_label_by_itself', 'added automatically'))];
            if (fold(one.text) === fold(input.value)) return [note(sameIn(code))];
            return told(one.text, code, codes).how === 'turned' ? [note(notIn(code))] : [];
        }

        /** As narrow as the cell of a table: see the style sheet. */
        const isNarrow = () => box.clientWidth > 0 && box.clientWidth <= 12.5 * parseFloat(getComputedStyle(document.documentElement).fontSize);

        function editor(kind, text) {
            const back = texts[code];
            const forTop = code === main && turned();
            const field = make('input', 'dlux-second__input');
            const missing = forTop && calledIn(main, 'second_label_missing', '{language} text is missing');
            const hint = missing && isNarrow() ? calledIn(main, 'second_label_missing_short', '{language} missing') : missing;
            Object.assign(field, {
                value: text, dir: text ? 'auto' : mark.languages[code].dir, lang: code, tabIndex: -1,
                maxLength: forTop && input.maxLength > 0 ? input.maxLength : mark.longest,
                autocomplete: 'off', enterKeyHint: 'done', placeholder: hint || nameOf(code),
            });
            field.setAttribute('aria-label', missing || inLanguage(code));
            const cancel = () => {
                if (back) texts[code] = back;
                else delete texts[code];
                [pending, refused] = [false, ''];
                post();
                done();
            };
            field.addEventListener('focus', () => { editing = true; });
            field.addEventListener('input', () => {
                field.dir = field.value ? 'auto' : mark.languages[code].dir;
                const now = field.value.trim();
                if (forTop) {
                    refused = '';
                    if (how(now) === 'turned') { drop(); post(); return; }
                    pending = Boolean(now);
                }
                give(now);  // Typed is given, whatever is pressed next.
            });
            field.addEventListener('keydown', (event) => {
                if (event.isComposing || !['Enter', 'Escape'].includes(event.key)) return;
                event.preventDefault();
                event.stopPropagation();
                if (event.key === 'Enter') accept(field.value.trim());
                else cancel();
            });
            const why = refused && forTop ? [note(notIn(main))] : [];
            // In a cell it stands in place of the text.
            why.forEach((node) => node.addEventListener('click', () => field.focus()));
            return pill(kind, text, field, ...why,
                ...(forTop ? [sameButton(...(why.length ? [] : [make('span', 'dlux-second__same', sameIn(main))]))] : []), button('yes', t('second_label_accept', 'Accept'), () => accept(field.value.trim())),
                button('no', t('cancel', 'Cancel'), cancel));
        }

        function edit(text) {
            line.replaceChildren(editor('edited', text));
            line.querySelector('input').focus();
            line.querySelector('input').select();
        }

        function dismiss() {
            dismissed.add(`${code}\n${offer.text}`);
            offer = null;
            done();
        }

        function kindOf(one, offered) {
            if (!lettersOf(input.value).length) return 'none';
            if (waiting && code === main) return 'ask';
            if (code === main && turned()) {
                if (refused) return 'missing';
                if (one?.text && (pending || fits(one))) return fold(one.text) === fold(input.value) ? 'kept' : 'turned';
                if ((one?.byPerson && one.text) || before) return 'was';
                return offered ? 'offered' : 'missing';
            }
            if (one?.text && fits(one)) return 'kept';
            if (one?.text && one.byPerson) return 'old';
            if (offered) return 'offered';
            if (mark.mode === 'hand') return 'empty';
            return mark.new ? 'none' : 'add';
        }

        function draw(again) {
            if (editing) return;
            const letters = lettersOf(input.value).length > 0;
            const order = languages();
            code = order.includes(chosen) ? chosen : order[0];
            const one = texts[code];
            const offered = offerNow();
            let kind = kindOf(one, offered);
            const few = lettersOf(input.value).length < FEW && how(input.value) === 'unsure';
            if (typing && main && (few || (AMBER.includes(kind) && !AMBER.includes(state)))) kind = 'none';
            state = kind;
            const missing = kind !== 'missing' ? '' : refused ? notIn(main) : calledIn(main, 'second_label_missing', '{language} text is missing');
            if (kind !== 'offered' && status.textContent !== missing) status.textContent = missing;

            const now = JSON.stringify([kind, code, one, offered?.text, before, refused, waiting, undo?.top, letters && order.length, texts[main]?.text]);
            if (now === shown && !again) return;
            shown = now;
            const change = (text) => button('edit', t('btn_edit', 'Edit'), () => edit(text));
            const parts = {
                none: () => [],
                add: () => {
                    const node = button('add', inLanguage(code), () => edit(''));
                    node.textContent = `+ ${nameOf(code)}`;
                    return [node];
                },
                kept: () => [pill(kind, one.text, said(one.text), ...noteOf(one), ...placesOf(one), change(one.text))],
                turned: () => [pill(kind, one.text, said(one.text), ...noteOf(one), swapButton(() => accept(one.text)), change(one.text))],
                was: () => {
                    const text = (one?.byPerson && one.text) || before;
                    return [pill(kind, text, said(text), note(t('second_label_was_here', 'was here before')),
                        swapButton(() => accept(text)), change(text), sameButton())];
                },
                ask: () => {
                    const node = pill(kind, waiting, said(waiting), ...ofTop().map((each) => {
                        const choice = button('choice', nameOf(each), () => {
                            const text = waiting;
                            [picked, waiting] = [each, ''];
                            accept(text);
                        });
                        choice.textContent = nameOf(each);
                        return choice;
                    }));
                    node.setAttribute('aria-label', t('second_label_which', 'Which language is on top?'));
                    node.title = node.getAttribute('aria-label');
                    return [node];
                },
                old: () => {
                    const node = pill(kind, one.text, said(one.text),
                        button('yes', t('second_label_still_right', 'Still right'), () => answer(one.text)),
                        change(one.text), button('no', t('sidebar_remove_entry', 'Remove'), () => answer('')));
                    node.title = t('second_label_old', 'The original has changed since this text was written.');
                    return [node];
                },
                offered: () => [pill(kind, offered.text, said(offered.text),
                    button('yes', t('second_label_accept', 'Accept'), () => accept(offered.text)),
                    change(offered.text), button('no', t('dismiss', 'Dismiss'), dismiss))],
                missing: () => [editor(kind, refused)],
                empty: () => [editor(kind, '')],
            }[kind]();
            if (letters && order.length > 1 && !waiting && kind !== 'none') parts.push(further(order));
            line.replaceChildren(...parts);
        }

        /** "+1": on to the next language. */
        function further(order) {
            const next = order[(order.indexOf(code) + 1) % order.length];
            const node = button('next', inLanguage(next), () => {
                const inside = box.contains(document.activeElement);
                chosen = next;
                draw();
                ask(0);
                if (inside) line.querySelector('.is-next')?.focus();
            });
            node.textContent = `+${order.length - 1}`;
            return node;
        }

        /** Typing has stopped. */
        function settle() {
            typing = false;
            draw();
        }

        /** Does the pill have a text to show in `language`? One that was added for an earlier original is none. */
        const knows = (language) => Boolean((texts[language]?.text && (texts[language].byPerson || fits(texts[language])))
            || (language === main && turned() && before));

        function ask(after) {
            window.clearTimeout(timer);
            request?.abort();
            timer = window.setTimeout(async () => {
                const { value } = input;
                const language = code;
                const asks = (mark.mode === 'suggest' || (mark.mode === 'auto' && language === main && turned())) && window.USER_PREFS?.[PREFERENCE] !== false;
                if (!asks || editing || knows(language) || !lettersOf(value).length || value.trim().length > LONGEST_ASKED) { settle(); return; }
                const mine = new AbortController();
                request = mine;
                const text = await suggested(mark, language, value.trim(), mine.signal).catch(() => '');
                if (mine.signal.aborted) return;
                if (text && text.length <= mark.longest && !editing && !dismissed.has(`${language}\n${text}`)) offer = { code: language, text, of: value };
                settle();
                if (offerNow() && !editing && !knows(language)) {
                    status.textContent = fill(t('second_label_offer', 'Suggestion, {language}: {text}. Arrow Down to answer.'), { language: mark.languages[language].said, text });
                }
            }, after);
        }

        const listen = { signal: scope.signal };
        input.addEventListener('input', () => {
            if (!ours) [undo, refused, waiting, picked] = [null, '', '', ''];
            typing = !ours && document.activeElement === input;
            post();
            draw();
            ask(WAIT);
        }, listen);
        input.addEventListener('focus', () => { if (how(input.value) === 'right') before = input.value; }, listen);
        input.addEventListener('focusout', (event) => {
            // Another window may be in front: then nobody has left.
            if (box.contains(event.relatedTarget) || document.activeElement === input) return;
            const asked = waiting;
            waiting = '';
            settle();
            if (leave() || asked) draw(true);
        }, listen);
        // Before everybody who takes the form in hand.
        window.addEventListener('submit', (event) => {
            if (event.target !== input.form) return;
            const asked = waiting;
            waiting = '';
            if (!leave() && !asked) return;
            editing = false;
            draw(true);
        }, { capture: true, ...listen });
        // The Back button brings back what was typed on top, and knows nothing of the texts below.
        window.addEventListener('pagehide', () => {
            const given = Object.entries(texts).filter(([, one]) => one.touched);
            const { [VISIT]: all, ...others } = window.history.state || {};
            if (!given.length && !all?.[input.name]) return;
            window.history.replaceState({ ...others, [VISIT]: { ...all, [input.name]: { top: input.value, texts: Object.fromEntries(given) } } }, '');
        }, listen);
        window.addEventListener('pageshow', (event) => {
            const left = window.history.state?.[VISIT]?.[input.name];
            if (!event.persisted && left?.top === input.value) texts = { ...texts, ...left.texts };
            post();
            draw();
        }, listen);
        input.addEventListener('keydown', (event) => {
            const busy = event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey;
            if (event.key !== 'ArrowDown' || busy || input.list || input.getAttribute('aria-expanded') === 'true') return;
            if (input.tagName === 'TEXTAREA' && input.selectionEnd < input.value.length) return;
            settle();
            const down = line.querySelector('input, button');
            if (!down) return;
            event.preventDefault();
            down.focus();
        }, listen);
        input.form?.addEventListener('reset', () => window.setTimeout(() => {
            texts = { ...opened };
            [offer, undo, pending, refused, waiting, picked, before] = [null, null, false, '', '', '', first];
            post();
            draw(true);
        }), listen);

        box.addEventListener('keydown', (event) => {
            if (event.target.tagName !== 'BUTTON') return;
            if (event.key === 'Escape' || event.key === 'ArrowUp') {
                event.preventDefault();
                event.stopPropagation();
                input.focus();
            } else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
                event.preventDefault();
                const all = Array.from(line.querySelectorAll('button'));
                all[all.indexOf(event.target) + ((event.key === 'ArrowRight') === rtl ? -1 : 1)]?.focus();
            }
        });
        // The form learns of a text by what goes with it, not by what is typed here.
        ['input', 'change'].forEach((name) => box.addEventListener(name, (event) => event.stopPropagation()));
        box.addEventListener('focusout', (event) => {
            if (box.contains(event.relatedTarget) || isInside()) return;
            const [wrote, left] = [editing, editing && code === main && turned() ? line.querySelector('.dlux-second__input').value.trim() : ''];
            if (left && how(left) === 'turned') refused = left;
            editing = false;
            // Back on top nobody has finished yet.
            const up = event.relatedTarget !== input && leave();
            if (wrote || up) draw(true);
        });

        scope.signal.addEventListener('abort', () => {
            window.clearTimeout(timer);
            request?.abort();
        });
        post();
        draw(true);
        return undefined;
    }

    window.DluxSecondLabels = { fold, surelyIn, likelyIn, told };
    window.DluxDom.component(INPUT, start);
}());
