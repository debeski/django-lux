/* What lies over the page on a phone: the sidebar, the user menu, the grouped titlebar
 * buttons, the notifications, and what else registers here (docs/phone-overlays.md).
 *
 *     const overlay = DluxPhoneOverlays.register({
 *         element: panel,              // what lies over the page
 *         trigger: button,             // gets the focus back; may be a function
 *         isOpen: () => !panel.hidden,
 *         close: (reason) => { panel.hidden = true; },
 *         below: 768,                  // from this width on it is no overlay (768 when left out)
 *     });
 *     overlay.changed();               // after every opening and closing
 *     overlay.remove();
 *
 * Opening one closes the others; one inside another belongs to it. Back, Escape, a window
 * and a page switched in place (base/js/inplace.js) close what is open. `reason` is 'other',
 * 'back', 'escape', 'window' or 'page'.
 *
 * Back needs a history entry of its own, at the address the page has. It is added with the
 * first overlay and stepped back from with the last (Forward still knows it, and nothing that
 * it reached before); a page that is opened meanwhile takes its place.
 * One that is left under a page all the same (a script opened it) is passed by on the way back.
 */
(function () {
    'use strict';

    const MARK = 'dluxOverlay';
    const PHONE = 768;
    const RETURN_MS = 1000;
    const SETTLE_MS = 50;
    const root = document.documentElement;
    const overlays = [];

    let entered = ''; // The address with the entry of an overlay on top, or nothing.
    let count = window.history.length; // When the entry was added, or a step in the history arrived.
    let place = 0;
    let returning = null; // Called when the history.back() of this script has arrived.
    let leaving = false; // A page load was asked for, so the entry is not touched any more.
    let jumping = false; // A link to a place in the page is followed.
    let covered = null; // The window that closed an overlay, and what gets the focus after it.

    const address = () => window.location.pathname + window.location.search;
    const scroller = () => window.DluxDom.scroller();

    function ownState() {
        const { state } = window.history;
        return state && typeof state === 'object' ? state : {};
    }

    /** The browser's name for the entry, or nothing in one that names none. */
    function entryKey() {
        return window.navigation?.currentEntry?.key || '';
    }

    /** Whether the history stands on the entry of an overlay. A page that adds a step of its own
     *  may copy the state into it, mark and all. */
    function onEntry() {
        const mark = ownState()[MARK];
        return !!mark && mark.address === address()
            && (mark.key ? mark.key === entryKey() : window.history.length === count);
    }

    function shown() {
        return overlays.filter((overlay) => overlay.media.matches && overlay.isOpen());
    }

    function triggerOf(overlay) {
        return typeof overlay.trigger === 'function' ? overlay.trigger() : overlay.trigger;
    }

    /** Close `list`, what lies inside another first. Returns the outermost, where the focus was if it was in one. */
    function close(reason, list = shown()) {
        const focused = document.activeElement;
        const depth = (overlay) => list.filter((other) => other.element.contains(overlay.element)).length;
        const outer = list.filter((overlay) => depth(overlay) === 1);
        const host = outer.find((overlay) => overlay.element.contains(focused));
        list.slice().sort((one, other) => depth(other) - depth(one)).forEach((overlay) => overlay.close(reason));
        if (host && !host.isOpen() && (reason === 'back' || reason === 'escape')) {
            triggerOf(host)?.focus({ preventScroll: true });
        }
        return host || outer[0];
    }

    // ── The history entry ──────────────────────────────────────────────────

    function notePlace() {
        place = scroller().scrollTop;
    }

    function enter() {
        const state = { ...ownState(), [MARK]: { address: address(), key: '' } };
        window.history.pushState(state, '');
        state[MARK].key = entryKey();
        window.history.replaceState(state, '');
        count = window.history.length;
        entered = window.location.href;
        notePlace();
        document.addEventListener('scroll', notePlace, { capture: true, passive: true });
        window.addEventListener('beforeunload', pageOpens);
    }

    function left() {
        entered = '';
        document.removeEventListener('scroll', notePlace, { capture: true });
        window.removeEventListener('beforeunload', pageOpens);
    }

    /** The browser would take the page back to where it stood when the overlay opened. */
    function holdPlace() {
        const top = place;
        const kept = window.history.scrollRestoration;
        window.history.scrollRestoration = 'manual';
        window.requestAnimationFrame(() => {
            if (scroller().scrollTop !== top) scroller().scrollTop = top;
            window.history.scrollRestoration = kept;
        });
    }

    function goBack(arrived) {
        let timer = 0;
        returning = () => {
            window.clearTimeout(timer);
            returning = null;
            left();
            if (arrived) arrived();
            settle();
        };
        timer = window.setTimeout(() => {
            // Nothing below it, as in a tab that was restored without its history.
            const { [MARK]: _mark, ...rest } = ownState();
            window.history.replaceState(rest, '');
            returning();
        }, RETURN_MS);
        window.history.back();
    }

    /** One entry while something is open, none when nothing is. */
    function settle() {
        if (returning) return;
        jumping = false;
        if (entered && !onEntry()) left();
        if (shown().length) {
            if (!onEntry() && !leaving) enter();
        } else if (onEntry() && !leaving && !root.hasAttribute('data-dlux-inplace-busy')) {
            goBack(entered && holdPlace);
        }
    }

    // Not at once: the click that closed the overlay may be opening a page too, and a step back
    // would call that off. A script's way of doing it is known by `beforeunload`.
    function settleLater() {
        window.setTimeout(settle, SETTLE_MS);
    }

    function pageOpens() {
        leaving = true;
    }

    // Before every other listener: these steps are no change of page for another script.
    window.addEventListener('popstate', (event) => {
        count = window.history.length;
        const samePage = !!entered && window.location.href === entered;
        if (returning) {
            if (samePage) event.stopImmediatePropagation();
            returning();
            return;
        }
        if (onEntry()) {
            if (samePage && shown().length) return; // Back from a step that the page had added over it.
            event.stopImmediatePropagation();
            goBack();
            return;
        }
        left();
        if (jumping) {
            jumping = false;
            if (window.location.hash) close('page');
        } else if (shown().length) {
            if (samePage) {
                holdPlace();
                // Back also gives up a page that is on its way in place (base/js/inplace.js).
                if (!root.hasAttribute('data-dlux-inplace-busy')) event.stopImmediatePropagation();
            }
            close('back');
            settleLater();
        } else if (samePage) {
            // The entry had stayed with nothing to close: a link to a file, or a window made wider.
            window.history.back();
        }
        leaving = false;
    }, true);

    window.addEventListener('pageshow', (event) => {
        leaving = false;
        if (event.persisted) close('page');
        settle();
    });

    /** Load `href`, in the place of an overlay's entry if there is one. */
    function leaveTo(href) {
        if (returning) {
            const arrive = returning;
            returning = () => {
                leaving = true;
                arrive();
                window.location.assign(href);
            };
            return;
        }
        if (!onEntry()) {
            window.location.assign(href);
            return;
        }
        const url = new URL(href, window.location.href);
        const samePage = url.origin === window.location.origin && url.pathname + url.search === address();
        // `url.hash` is empty for a bare "#" too, which scripts put on links of their own.
        const anchor = samePage && url.href.includes('#');
        if (!anchor) {
            leaving = true;
            if (samePage) window.location.reload();
            else window.location.replace(url.href);
        } else if (url.href !== window.location.href) {
            jumping = true;
            window.location.replace(url.href);
        } else { // The browser adds no step for the place it is at.
            (url.hash ? document.querySelector(':target') : root)?.scrollIntoView();
            if (url.hash) close('page');
        }
        settleLater();
    }

    // On the window, after base/js/inplace.js: a link and a form that nobody took.
    window.addEventListener('click', (event) => {
        if (event.defaultPrevented || event.button !== 0 || !onEntry()
            || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        const link = event.target.closest ? event.target.closest('a[href]') : null;
        if (!(link instanceof HTMLAnchorElement) || link.hasAttribute('download') || link.relList.contains('noreferrer')
            || (link.target && link.target !== '_self') || !/^https?:$/.test(link.protocol)) return;
        event.preventDefault();
        leaveTo(link.href);
    });

    window.addEventListener('submit', (event) => {
        const { target: form, submitter } = event;
        const own = (name) => (submitter && submitter.getAttribute(`form${name}`)) || form.getAttribute(name) || '';
        if (event.defaultPrevented || !onEntry() || returning || (own('target') || '_self') !== '_self'
            || own('method').toLowerCase() === 'dialog'
            || (submitter && ['formaction', 'formenctype', 'formmethod'].some((name) => submitter.hasAttribute(name)))) return;
        event.preventDefault();
        goBack(() => {
            // The answer may be a file, and what stayed open would have no entry then.
            const closed = close('page');
            if (closed?.element.contains(form)) triggerOf(closed)?.focus({ preventScroll: true });
            leaving = true;
            const pressed = document.createElement('input');
            if (submitter && submitter.name) {
                Object.assign(pressed, { type: 'hidden', name: submitter.name, value: submitter.value });
                form.append(pressed);
            }
            HTMLFormElement.prototype.submit.call(form);
            pressed.remove();
        });
    });

    // ── What closes an overlay ─────────────────────────────────────────────

    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !event.defaultPrevented && !document.querySelector('.modal.show, dialog[open]')
            && shown().length) close('escape');
    });

    function windowOpens(element) {
        if (overlays.some((overlay) => overlay.element === element)) return;
        const list = shown().filter((overlay) => !overlay.element.contains(element) && !element.contains(overlay.element));
        if (list.length) covered = { element, trigger: triggerOf(close('window', list)) };
    }

    function windowClosed(element) {
        if (!covered || covered.element !== element) return;
        const { trigger } = covered;
        covered = null;
        // What opened the window went away with its overlay and cannot take the focus back.
        window.setTimeout(() => {
            const focused = document.activeElement;
            const lost = focused === document.body || element.contains(focused) || !focused.checkVisibility({ visibilityProperty: true });
            if (trigger && lost) trigger.focus({ preventScroll: true });
        });
    }

    document.addEventListener('show.bs.modal', (event) => {
        if (!event.defaultPrevented) windowOpens(event.target);
    });
    document.addEventListener('hidden.bs.modal', (event) => windowClosed(event.target));
    document.addEventListener('beforetoggle', ({ target, newState }) => {
        if (target.localName === 'dialog') (newState === 'open' ? windowOpens : windowClosed)(target);
    }, true);

    document.addEventListener('dlux:page-content-loaded', () => {
        if (!onEntry()) left();
        close('page', shown());
        settleLater();
    });

    // ── Registering ────────────────────────────────────────────────────────

    function register({ element, trigger = null, isOpen, close: closeIt, below = PHONE }) {
        const media = window.matchMedia(`(max-width: ${below - 0.02}px)`);
        const overlay = { element, trigger, isOpen, close: closeIt, media };
        overlays.push(overlay);
        const turned = () => { if (shown().length) settle(); };
        media.addEventListener('change', turned);
        return {
            changed() {
                const opened = media.matches && isOpen();
                // What lies inside goes with it; beside it nothing else stays.
                close('other', shown().filter((other) => other !== overlay && (opened
                    ? !other.element.contains(element) && !element.contains(other.element)
                    : element.contains(other.element))));
                if (opened) {
                    if (!onEntry()) leaving = false; // What was asked for was a file.
                    settle();
                } else {
                    settleLater();
                }
            },
            remove() {
                media.removeEventListener('change', turned);
                if (overlays.includes(overlay)) overlays.splice(overlays.indexOf(overlay), 1);
                settleLater();
            },
        };
    }

    window.DluxPhoneOverlays = { register, onEntry, leaveTo };
}());
