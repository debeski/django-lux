/* Redraws a model's tables after a save, without a page load.
 *
 * DluxTables.refresh('app.model') asks for the page as it is now and puts its
 * tables of that model ([data-dlux-table-model]) in place of the ones shown, with
 * the notices the save left. It resolves to true when that was enough, and each
 * new table then announces itself with a bubbling `dlux:table-refreshed`.
 *
 * It resolves to false when only a page load shows the save correctly: no such
 * table, a control inside one that a script may have been bound to, or anything
 * else on the page that the save changed (a total, a filter's choices, another
 * table, a chart). The caller then reloads, and notices already taken from the
 * server are kept for that load.
 */
(function () {
    'use strict';

    if (window.DluxTables) return;

    const TIMEOUT_MS = 15000;
    const NOTICES_KEY = 'dlux.keptNotices';
    const NOTICES = '.dlux-flash-container, .dlux-page-alert-container';
    // Parts of the page that scripts rewrite, or that are compared on their own.
    const APART = `${NOTICES}, .modal, [data-dlux-navbar], noscript, style, template`;
    // Row and header controls DjangoLux handles from the document. Any other
    // control may have a listener of its own, which a new table would not have.
    const CONTROLS = 'button, input, select, textarea, form, a:not([href]), a[href^="#"], [data-bs-toggle], [contenteditable]';
    const HANDLED = '.dlux-row-actions-trigger, [data-dynamic-modal]';

    function mainOf(doc) {
        return doc.getElementById('mainContent');
    }

    function tablesOf(main, model) {
        return Array.from(main.querySelectorAll('.dlux-table-shell[data-dlux-table-model]'))
            .filter((shell) => shell.dataset.dluxTableModel === model && !shell.closest('.modal'));
    }

    function replaceable(shell) {
        const table = shell.querySelector('table');
        return !!table && !shell.querySelector('script')
            && Array.from(table.querySelectorAll(CONTROLS)).every((control) => control.matches(HANDLED));
    }

    /** The texts and JSON data under `root` in order, without the elements `skip` names. */
    function textsOf(root, skip) {
        const texts = [];
        (function walk(node) {
            node.childNodes.forEach((child) => {
                if (child.nodeType === Node.TEXT_NODE) {
                    const text = child.nodeValue.replace(/\s+/g, ' ').trim();
                    if (text) texts.push(text);
                } else if (child.nodeType === Node.ELEMENT_NODE && !skip(child)
                    && !(child.localName === 'script' && !/json$/.test(child.type))) {
                    walk(child);
                }
            });
        }(root));
        return texts;
    }

    /** Whether the save changed nothing outside `shells`: every text the server
     *  sends is on the page, in the same order. Scripts may have added others. */
    function restUnchanged(main, shells, nextMain, nextShells) {
        const skipping = (tables) => (element) => tables.includes(element) || element.matches(APART);
        const shown = textsOf(main, skipping(shells));
        let at = 0;
        const inOrder = textsOf(nextMain, skipping(nextShells)).every((text) => {
            at = shown.indexOf(text, at) + 1;
            return at > 0;
        });
        if (!inOrder) return false;
        // A script may have moved a modal to the end of the body.
        const nothing = () => false;
        const inModals = new Set(Array.from(document.querySelectorAll('.modal')).flatMap((modal) => textsOf(modal, nothing)));
        return Array.from(nextMain.querySelectorAll('.modal'))
            .every((modal) => textsOf(modal, nothing).every((text) => inModals.has(text)));
    }

    function showNotices(notices) {
        const main = mainOf(document);
        if (!notices || !main) return;
        main.querySelectorAll(NOTICES).forEach((old) => old.remove());
        const added = document.importNode(notices, true);
        const navbar = main.querySelector(':scope > [data-dlux-navbar]');
        if (navbar) navbar.after(added);
        else main.prepend(added);
    }

    function keepNotices(notices) {
        if (!notices) return;
        try {
            window.sessionStorage.setItem(NOTICES_KEY, notices.outerHTML);
        } catch (_error) {
            // The save stands; only its notice is lost.
        }
    }

    function showKeptNotices() {
        let kept = '';
        try {
            kept = window.sessionStorage.getItem(NOTICES_KEY) || '';
            window.sessionStorage.removeItem(NOTICES_KEY);
        } catch (_error) {
            return;
        }
        if (kept) showNotices(new DOMParser().parseFromString(kept, 'text/html').querySelector(NOTICES));
    }

    async function fetchPage() {
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), TIMEOUT_MS);
        try {
            const response = await window.fetch(window.location.pathname + window.location.search, {
                headers: { Accept: 'text/html' },
                credentials: 'same-origin',
                cache: 'no-store',
                redirect: 'manual',
                signal: controller.signal,
            });
            if (!response.ok || !(response.headers.get('Content-Type') || '').startsWith('text/html')) return null;
            return new DOMParser().parseFromString(await response.text(), 'text/html');
        } finally {
            window.clearTimeout(timeout);
        }
    }

    async function refresh(model) {
        const main = mainOf(document);
        const shells = main && model ? tablesOf(main, model) : [];
        if (!shells.length || !shells.every(replaceable) || main.querySelector('canvas')) return false;
        shells.forEach((shell) => shell.setAttribute('aria-busy', 'true'));
        let notices = null;
        let done = false;
        try {
            const next = await fetchPage();
            const nextMain = next && mainOf(next);
            if (!nextMain) return false;
            notices = nextMain.querySelector(NOTICES);
            const nextShells = tablesOf(nextMain, model);
            if (nextShells.length !== shells.length || !nextShells.every(replaceable)
                || !shells.every((shell) => shell.isConnected)
                || next.documentElement.getAttribute('data-dlux') !== document.documentElement.getAttribute('data-dlux')
                || !restUnchanged(main, shells, nextMain, nextShells)) return false;
            shells.forEach((shell, index) => {
                const added = document.importNode(nextShells[index], true);
                const scrolled = shell.querySelector('.dlux-table-scroll')?.scrollLeft || 0;
                shell.replaceWith(added);
                const scroller = added.querySelector('.dlux-table-scroll');
                if (scroller && scrolled) scroller.scrollLeft = scrolled;
                added.dispatchEvent(new CustomEvent('dlux:table-refreshed', { bubbles: true, detail: { model } }));
            });
            showNotices(notices);
            done = true;
            return true;
        } catch (_error) {
            return done;
        } finally {
            if (!done) {
                keepNotices(notices);
                shells.forEach((shell) => shell.removeAttribute('aria-busy'));
            }
        }
    }

    window.DluxTables = {
        refresh,
        /** Show the notices of a fetched page after the load that follows. */
        keepNotices(doc) {
            const main = mainOf(doc);
            keepNotices(main && main.querySelector(NOTICES));
        },
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', showKeptNotices);
    else showKeptNotices();
}());
