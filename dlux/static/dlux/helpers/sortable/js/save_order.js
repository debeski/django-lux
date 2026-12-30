/* A list of DluxSortable whose new order waits for "Save order" (`data-dlux-sortable-save`).
 *
 * Once something was moved, a bar with "Save order" and "Cancel" stands under the list and
 * stays in view. Nothing is sent before Save; Cancel puts the entries back. While an order
 * waits, leaving the page, showing another one in its place or closing the window around the
 * list asks first (system/js/unsaved_guard.js).
 *
 * Save posts `order`, once per entry, and `before`, the sequence before the first move as a
 * JSON list. Any answer from 200 to 299 is a yes, unless it is a page, came by a redirect or
 * says `success: false`. A refusal may bring a `message`, and with 409 the `order` that
 * somebody else saved meanwhile. Any other 403 may come from the form token, which a new
 * sign-in replaces: the save is sent once more with the one the page has now.
 * Contract: docs/ui-integration.md, "Save order".
 */
(function (root) {
    'use strict';

    const document = root.document;
    if (!document || root.DluxSaveOrder) return;

    const TIME_LIMIT = 20000;
    const CARRIED_FOR = 10000;
    // The lists with an order that is not saved.
    const waiting = new Set();
    // Such orders of lists that were just taken away, for the ones drawn in their place.
    let carried = [];

    const same = (one, other) => one.length === other.length && one.every((key, index) => key === other[index]);

    /** `keys` in the sequence of `order`; a key that `order` does not know keeps its place. */
    function inOrderOf(order, keys) {
        const present = new Set(keys);
        const next = order.filter((key) => present.has(key));
        const known = new Set(next);
        return keys.map((key) => (known.has(key) ? next.shift() : key));
    }

    const userOf = (page) => page.querySelector('script[data-clipboard-user]')?.getAttribute('data-clipboard-user');

    /** Take over the form token that this page has now, unless somebody else is signed in by now. */
    async function renewToken(signal) {
        const own = document.querySelector('meta[name="csrf-token"]');
        if (!own) return { renewed: false };
        const response = await root.fetch(root.location.href, { headers: { Accept: 'text/html' }, credentials: 'same-origin', cache: 'no-store', signal });
        const page = new DOMParser().parseFromString(await response.text(), 'text/html');
        const token = page.querySelector('meta[name="csrf-token"]');
        if (response.redirected || (token && userOf(page) !== userOf(document))) return { signedOut: true };
        if (!response.ok || !token) return { renewed: false };
        own.content = token.content;
        // The server has handed over the notices of that page.
        if (root.DluxTables) root.DluxTables.keepNotices(page);
        return { renewed: true };
    }

    async function post(address, order, before) {
        const body = new URLSearchParams(order.map((key) => ['order', key]));
        body.append('before', JSON.stringify(before));
        const controller = new AbortController();
        const limit = root.setTimeout(() => controller.abort(), TIME_LIMIT);
        try {
            const send = async () => {
                const token = document.querySelector('meta[name="csrf-token"]');
                const response = await root.fetch(address, {
                    method: 'POST',
                    mode: 'same-origin',
                    credentials: 'same-origin',
                    headers: {
                        Accept: 'application/json',
                        'X-CSRFToken': token ? token.content : '',
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                    body,
                    signal: controller.signal,
                });
                const isPage = (response.headers.get('Content-Type') || '').startsWith('text/html');
                const text = isPage ? '' : await response.text();
                return { response, isPage, data: (root.dluxParseJson ? root.dluxParseJson(text, null) : null) || {} };
            };
            let answer = await send();
            if (answer.response.status === 403 && answer.data.success !== false && !answer.data.message) {
                const { renewed, signedOut } = await renewToken(controller.signal);
                if (signedOut) return { saved: false, signedOut };
                if (renewed) answer = await send();
            }
            const { response, isPage, data } = answer;
            return {
                saved: response.ok && !response.redirected && !isPage && data.success !== false,
                signedOut: response.redirected,
                message: typeof data.message === 'string' ? data.message : '',
                order: response.status === 409 && Array.isArray(data.order) ? data.order.map(String) : null,
            };
        } catch (_error) {
            return { saved: false, noAnswer: true };
        } finally {
            root.clearTimeout(limit);
        }
    }

    /** Where the bar goes: after the list, outside every box that cuts it off or sets it beside the list. */
    function spotAfter(list) {
        const around = list.closest('#mainContent, .modal-content, .offcanvas, dialog, [popover]') || document.body;
        let spot = list.closest('table') || list;
        for (let box = spot.parentElement; box && box !== around; box = box.parentElement) {
            const style = root.getComputedStyle(box);
            const cuts = `${style.overflowX} ${style.overflowY}`.trim() !== 'visible visible';
            const beside = /grid/.test(style.display) || (/flex/.test(style.display) && !style.flexDirection.startsWith('column'));
            if (cuts || beside) spot = box;
        }
        return spot;
    }

    function button(className, label, onClick) {
        const element = document.createElement('button');
        element.type = 'button';
        element.className = `btn btn-sm rounded-pill ${className}`;
        element.textContent = label;
        element.addEventListener('click', onClick);
        return element;
    }

    /**
     * `list` is what main.js knows about one list: `address`, `keys()`, `put(keys)`,
     * `focus(key, step, reveal)`, `say(message)` and `text(key)`.
     */
    root.DluxSaveOrder = function start(list) {
        let saved = list.keys();
        let last = null; // The control that made the last move: { key, step }.
        let bar = null;
        let sending = null;
        // Orders whose save brought no yes. The server may have one of them nevertheless.
        let tried = [];
        // Whether the bar says that somebody else saved another order.
        let theirs = false;

        const wasTried = (keys) => tried.some((one) => same(inOrderOf(one, keys), keys));
        const tell = (type) => list.list.dispatchEvent(new CustomEvent(type, { bubbles: true, detail: { order: list.keys() } }));

        function show() {
            if (!bar) {
                const words = document.createElement('span');
                words.className = 'dlux-sortable-bar-text';
                const element = document.createElement('div');
                element.className = 'dlux-sortable-bar';
                element.setAttribute('role', 'group');
                element.setAttribute('aria-label', list.text('sortable_save'));
                const buttons = document.createElement('span');
                buttons.className = 'dlux-sortable-bar-buttons';
                const cancelButton = button('btn-outline-secondary', list.text('cancel'), () => cancel());
                const saveButton = button('btn-primary', list.text('sortable_save'), () => save());
                buttons.append(cancelButton, saveButton);
                element.append(words, buttons);
                bar = { element, words, buttons: [cancelButton, saveButton] };
                spotAfter(list.list).after(element);
                list.list.classList.add('dlux-sortable-waiting');
                watch(me);
            }
            write('');
        }

        function hide() {
            if (!bar) return;
            const focused = bar.element.contains(document.activeElement);
            bar.element.remove();
            bar = null;
            list.list.classList.remove('dlux-sortable-waiting');
            list.list.style.removeProperty('--dlux-sortable-bar');
            unwatch(me);
            if (!focused) return;
            const keys = list.keys();
            const known = last && keys.includes(last.key);
            list.focus(known ? last.key : keys[0], known ? last.step : '', false);
        }

        function write(problem, byOthers) {
            theirs = Boolean(byOthers);
            bar.words.textContent = problem || list.text('sortable_unsaved');
            bar.element.classList.toggle('is-refused', Boolean(problem));
            // It takes two lines or more on a phone: an entry moved by the keys has to clear all of it.
            list.list.style.setProperty('--dlux-sortable-bar', `${bar.element.offsetHeight}px`);
        }

        function compare() {
            if (same(list.keys(), saved)) hide();
            else show();
        }

        function busy(on) {
            if (!bar) return;
            bar.element.setAttribute('aria-busy', String(on));
            bar.buttons.forEach((element) => element.setAttribute('aria-disabled', String(on)));
        }

        async function send() {
            const order = list.keys();
            busy(true);
            const answer = await post(list.address, order, inOrderOf(saved, order));
            busy(false);
            if (answer.saved) {
                tried = [];
                saved = inOrderOf(order, list.keys());
                if (!bar) return true;
                compare();
                list.say([list.text('sortable_saved'), bar && list.text('sortable_unsaved')].filter(Boolean).join(' '));
                tell('dlux:order-saved');
                return true;
            }
            if (!bar) return false;
            if (answer.order) {
                saved = inOrderOf(answer.order, list.keys());
                const own = wasTried(answer.order);
                tried = [];
                if (own) return send();
            } else {
                tried.push(order);
            }
            const reason = (answer.noAnswer && 'sortable_no_answer') || (answer.signedOut && 'sortable_signed_out') || 'sortable_not_saved';
            const problem = answer.message || list.text(reason);
            write(problem, answer.order);
            list.say(problem);
            return false;
        }

        /** Resolves to true once the server has the order that is on the page. */
        function save() {
            if (!bar) return Promise.resolve(true);
            sending = sending || send().finally(() => { sending = null; });
            return sending;
        }

        /** `leaving`: the page or the window goes, so there is nothing to say and no focus to give. */
        function cancel(leaving) {
            if (!bar || (sending && !leaving)) return;
            list.put(saved);
            if (!leaving) {
                const known = last && saved.includes(last.key);
                list.focus(known ? last.key : saved[0], known ? last.step : '', true);
                list.say(list.text('sortable_put_back'));
            }
            hide();
            tell('dlux:order-cancelled');
        }

        /** Entries were drawn anew, came or went: that is no order of the person's. */
        function follow() {
            const keys = list.keys();
            if (!bar) {
                saved = keys;
                return;
            }
            if (!keys.length) return;
            const before = saved;
            saved = inOrderOf(saved, keys);
            if (!same(before, saved)) compare();
        }

        const me = {
            element: list.list,
            save,
            cancel,
            moved(key, step) {
                last = { key, step };
                compare();
            },
            /** To try again, after a question that took the focus. */
            focusSave() {
                const active = document.activeElement;
                // The question's own button keeps the focus until the browser draws the page again.
                if (bar && (!active || active.matches('body, .modal') || !active.getClientRects().length)) bar.buttons[1].focus({ preventScroll: true });
            },
            note: () => (bar ? list.text('sortable_unsaved') : ''),
            follow,
            settle() {
                tried = [];
                saved = list.keys();
                hide();
            },
            end() {
                if (!bar) return;
                carried.push({ list: list.list, address: list.address, order: list.keys(), saved, last, tried, theirs, at: Date.now() });
                hide();
            },
        };

        carried = carried.filter((one) => Date.now() - one.at < CARRIED_FOR);
        const mine = carried.find((one) => one.address === list.address
            && (one.list === list.list || (!one.list.isConnected && one.order.some((key) => saved.includes(key)))));
        if (mine) {
            carried.splice(carried.indexOf(mine), 1);
            ({ last, tried } = mine);
            const before = inOrderOf(mine.saved, saved);
            const drawnAnew = mine.list !== list.list;
            // The page brings the order that the server has now.
            const byOthers = mine.theirs || (drawnAnew && !same(before, saved) && !wasTried(saved));
            if (drawnAnew) list.put(inOrderOf(mine.order, saved));
            else saved = before;
            compare();
            if (bar && byOthers) {
                write(list.text('sortable_changed'), true);
                if (!mine.theirs) list.say(list.text('sortable_changed'));
            }
        }
        return me;
    };

    /* Leaving with an order that is not saved */

    let watching = null;

    function watch(me) {
        waiting.add(me);
        if (watching) return;
        watching = new AbortController();
        const { signal } = watching;
        root.addEventListener('beforeunload', (event) => {
            if (skipped() || !open().length) return;
            event.preventDefault();
            event.returnValue = '';
        }, { signal });
        document.addEventListener('dlux:page-leave', onPageLeave, { signal });
        // On the window: every script of the page that wants the click has had it.
        root.addEventListener('click', onLink, { signal });
        document.addEventListener('hide.bs.modal', onWindowCloses, { signal });
        document.addEventListener('dlux:dynamic_modal:leave', onWindowMovesOn, { signal, capture: true });
    }

    function unwatch(me) {
        waiting.delete(me);
        if (waiting.size || !watching) return;
        watching.abort();
        watching = null;
    }

    const guard = () => root.dluxUnsavedGuard;
    /** "Don't ask again, always discard" was chosen in the question. */
    const skipped = () => Boolean(guard() && guard().skipPrompt());
    const open = () => Array.from(waiting).filter((one) => one.element.isConnected);
    const within = (box) => open().filter((one) => box.contains(one.element));

    function ask(lists, leave, stay = () => {}) {
        let closed;
        const question = new Promise((resolve) => { closed = resolve; });
        const shown = guard().prompt({
            onSave: async () => {
                const saved = await Promise.all(lists.map((one) => one.save()));
                if (saved.every(Boolean)) {
                    leave();
                    return;
                }
                stay();
                await question;
                lists[saved.indexOf(false)].focusSave();
            },
            onClosed: closed,
            onDiscard: () => {
                lists.forEach((one) => one.cancel(true));
                leave();
            },
            onStay: stay,
        });
        // Another question is open: this way out is not taken.
        if (shown === false) stay();
    }

    function onPageLeave(event) {
        const { detail } = event;
        // The same page comes again: the list in it takes the order over.
        const lists = open();
        if (event.defaultPrevented || detail.again || !lists.length) return;
        if (skipped()) {
            lists.forEach((one) => one.cancel(true));
        } else if (guard()) {
            const { leave, stay } = detail.hold();
            ask(lists, leave, stay);
        } else {
            event.preventDefault();
        }
    }

    function onLink(event) {
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey
            || !guard() || skipped() || !open().length) return;
        const link = event.target.closest ? event.target.closest('a[href]') : null;
        if (!link || link.hasAttribute('download') || (link.target && link.target !== '_self')
            || link.matches('[data-bs-toggle], [data-dynamic-modal]')) return;
        const url = new URL(link.href, root.location.href);
        const inPage = url.href.includes('#') && url.href.split('#')[0] === root.location.href.split('#')[0];
        if (!/^https?:$/.test(url.protocol) || inPage) return;
        event.preventDefault();
        ask(open(), () => root.location.assign(url.href));
    }

    function onWindowCloses(event) {
        const lists = within(event.target);
        if (event.defaultPrevented || !lists.length || !guard()) return;
        if (skipped()) {
            lists.forEach((one) => one.cancel(true));
            return;
        }
        event.preventDefault();
        ask(lists, () => root.bootstrap.Modal.getOrCreateInstance(event.target).hide());
    }

    /** Back, or another view in the dynamic modal. After the listeners of the window itself, which may ask too. */
    function onWindowMovesOn(event) {
        const lists = within(event.target);
        if (!lists.length || !guard()) return;
        event.target.addEventListener(event.type, () => {
            if (event.defaultPrevented) return;
            if (skipped()) {
                lists.forEach((one) => one.cancel(true));
                return;
            }
            event.preventDefault();
            ask(lists, event.detail.proceed);
        }, { once: true });
    }
}(typeof window === 'undefined' ? globalThis : window));
