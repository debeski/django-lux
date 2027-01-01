/* The pins of a person: the icon that pins a unit of Options to their Overview
 * (`{% dlux_option_pin %}`), and the list of pins there, put in order by hand.
 * The server keeps the list (dlux/option_pins.py); the page sends changes, never the list.
 */
(function () {
    'use strict';

    const component = window.DluxDom.component;
    const text = (key, fallback) => window.DLUX_STRINGS?.[key] || fallback;
    const LEFT = 'dlux-pins-left';
    const LEFT_FOR_MS = 30000;
    const ANSWER_WITHIN_MS = 20000;
    const waiting = [];
    let sending = null;
    // Markup made while a change was under way may not show it: `known` is what the server said last.
    let behind = false;
    let known = null;

    async function post({ change, ids }) {
        const notSaved = text('pins_not_saved', 'The change was not saved.');
        const response = await fetch(window.dluxEndpoint('pinsUpdate', null, '/sys/api/preferences/pins/'), {
            method: 'POST',
            keepalive: true,
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '',
            },
            body: JSON.stringify({ change, ids }),
            signal: AbortSignal.timeout(ANSWER_WITHIN_MS),
        }).catch(() => { throw new Error(notSaved); }); // The browser's own words are not for the page.
        const answer = await response.json().catch(() => ({}));
        if (!response.ok || !answer.success) throw new Error(answer.message || notSaved);
        return answer;
    }

    async function settle(entry) {
        try {
            const answer = await post(entry);
            known = answer.pins;
            entry.callers.forEach((caller) => caller.resolve(answer));
        } catch (error) {
            entry.callers.forEach((caller) => caller.reject(error));
        }
    }

    async function sendNext() {
        if (sending || !waiting.length) return;
        sending = waiting.shift();
        await settle(sending);
        sending = null;
        sendNext();
        // After those who waited for the answer have changed the page.
        if (behind) window.setTimeout(catchUp);
    }

    // One request at a time, in the order of the clicks; what waits meanwhile goes together.
    function send(change, ids) {
        return new Promise((resolve, reject) => {
            const last = waiting[waiting.length - 1];
            if (last && last.change === change && (change === 'add' || change === 'remove')) {
                last.ids.push(...ids);
                last.callers.push({ resolve, reject });
            } else waiting.push({ change, ids: [...ids], callers: [{ resolve, reject }] });
            sendNext();
        });
    }

    function catchUp() {
        if (!behind || sending || waiting.length) return;
        behind = false;
        if (!known) return;
        const pins = document.querySelector('[data-dlux-pins]');
        if (!pins) document.querySelectorAll('[data-dlux-pin]').forEach((button) => show(button, stateOf(button)));
        else if (pinsIn(pins).join(' ') !== known.join(' ')) {
            // Another pin may need files and windows of its own, around the list.
            if (window.DluxInplace) window.DluxInplace.refresh();
            else window.location.reload();
        }
    }

    const pinsIn = (section) => Array.from(section.querySelectorAll('.dlux-pin'), (pin) => pin.getAttribute('data-dlux-sortable-item'));

    function stateOf(button) {
        const ids = button.dataset.dluxPin.split(' ');
        const found = ids.filter((id) => known.includes(id)).length;
        return !found ? 'false' : found === ids.length ? 'true' : 'mixed';
    }

    function show(button, state) {
        button.setAttribute('aria-pressed', state);
        button.title = state === 'true' ? text('pins_unpin', 'Remove from Overview') : text('pins_pin', 'Pin to Overview');
    }

    const owner = () => sessionStorage.getItem('dlux:entry-clipboard-owner');

    // The next page may be drawn before these are saved, so it hears of them and sends them again:
    // a change that is made already changes nothing.
    window.addEventListener('pagehide', () => {
        const open = [...(sending ? [sending] : []), ...waiting];
        if (!open.length) return;
        try {
            sessionStorage.setItem(LEFT, JSON.stringify({
                at: Date.now(), owner: owner(), changes: open.map(({ change, ids }) => ({ change, ids })),
            }));
        } catch (_error) { /* no storage */ }
        waiting.splice(0).forEach(settle);
    });

    function sendWhatWasLeft() {
        let left = null;
        try {
            left = JSON.parse(sessionStorage.getItem(LEFT));
            sessionStorage.removeItem(LEFT);
            if (!left || left.owner !== owner() || Date.now() - left.at > LEFT_FOR_MS) return;
        } catch (_error) { return; }
        left.changes.forEach(({ change, ids }) => send(change, ids).catch(say));
    }

    // Back to a page the browser kept as it was: its pins may have changed since.
    window.addEventListener('pageshow', (event) => {
        if (event.persisted && document.querySelector('[data-dlux-pins], [data-dlux-pin]')) window.location.reload();
    });

    function say(error) {
        document.querySelector('.dlux-pin-note')?.remove();
        const note = document.createElement('div');
        note.className = 'dlux-pin-note';
        note.setAttribute('role', 'alert');
        document.body.append(note);
        note.textContent = error.message;
        window.setTimeout(() => note.remove(), 6000);
    }

    sendWhatWasLeft();

    component('[data-dlux-pin]', (button) => {
        behind = behind || !!sending;
        button.addEventListener('click', async () => {
            if (button.hasAttribute('aria-busy')) return;
            const before = button.getAttribute('aria-pressed');
            const pinned = before !== 'true';
            show(button, String(pinned));
            button.setAttribute('aria-busy', 'true');
            try {
                await send(pinned ? 'add' : 'remove', button.dataset.dluxPin.split(' '));
                if (!pinned) button.dispatchEvent(new CustomEvent('dlux:unpinned', { bubbles: true }));
            } catch (error) {
                show(button, before);
                say(error);
            } finally {
                button.removeAttribute('aria-busy');
            }
        });
    });

    component('[data-dlux-pins]', (section) => {
        behind = behind || !!sending;
        const list = section.querySelector('.dlux-pins');
        const empty = section.querySelector('[data-dlux-pins-empty]');
        const clear = section.querySelector('[data-dlux-pins-clear]');
        if (!list) return;
        const order = () => pinsIn(list);
        let saved = order();

        function showNone() {
            list.remove();
            clear.hidden = true;
            empty.hidden = false;
            empty.querySelector('a').focus({ preventScroll: true });
        }

        list.addEventListener('dlux:unpinned', (event) => {
            const pin = event.target.closest('.dlux-pin');
            const next = pin.nextElementSibling || pin.previousElementSibling;
            pin.remove();
            saved = order();
            if (next) next.querySelector(':scope > [data-dlux-pin]').focus({ preventScroll: true });
            else showNone();
        });

        list.addEventListener('dlux:sorted', async () => {
            const wanted = order();
            try {
                await send('order', wanted);
                saved = wanted;
            } catch (error) {
                // A later change may have been saved, or an entry unpinned, meanwhile.
                window.DluxSortable.get(list)?.order(saved);
                say(error);
            }
        });

        clear.addEventListener('click', () => window.dluxConfirmPassword({
            title: clear.textContent.trim(),
            description: clear.dataset.confirmText,
            icon: 'bi-pin-angle',
            async onConfirm() {
                await send('clear', []);
                showNone();
            },
        }));
    });
})();
