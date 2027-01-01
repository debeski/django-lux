/* Redraws a model's tables after a save, without a page load.
 *
 * DluxTables.refresh('app.model') asks for the page as it is now and puts its
 * tables of that model ([data-dlux-table-model]) in place of the ones shown, with
 * the notices the save left. It resolves to true when that was enough, and each
 * new table then announces itself with a bubbling `dlux:table-refreshed`.
 *
 * It resolves to false when only the whole page shows the save correctly: no such
 * table, a control inside one that a script may have been bound to, a chart, or
 * anything else the server sends differently after the save (a total, a filter's
 * choices, an attribute, another table, data for a script). The caller then
 * shows the page again, and notices already taken from the server are kept for that;
 * one that leaves the page as it is calls DluxTables.showKeptNotices() instead.
 *
 * base.html loads this file straight after the page's content and not deferred: it
 * notes that content as the server sent it, before other scripts change it.
 */
(function () {
    'use strict';

    if (window.DluxTables) return;

    const TIMEOUT_MS = 15000;
    const NOTICES_KEY = 'dlux.keptNotices';
    const NOTICES = '.dlux-flash-container, .dlux-page-alert-container';
    const COLUMNS = '[data-personal-columns-launch]';
    const TOOLS = `${COLUMNS}, [data-dlux-downloads]`;
    // Not compared: the notices, what a table brings for the ribbon (it follows the records, and an
    // address in it is signed with the time), and what is parsed in two ways.
    const APART = `${NOTICES}, ${TOOLS}, noscript`;
    const TABLES = '.dlux-table-shell[data-dlux-table-model]';
    const OWN_TAG = 'script[data-dlux-table-refresh]';
    // Django masks its CSRF token anew in every answer. (A SHA-256 is as long, in hex.)
    const CSRF_TOKEN = /\b(?![0-9a-f]{64}\b)[A-Za-z0-9]{64}\b/g;
    // Row and header controls DjangoLux handles from the document. Any other
    // control may have a listener of its own, which a new table would not have.
    const CONTROLS = 'button, input, select, textarea, form, a:not([href]), a[href^="#"], [data-bs-toggle], [contenteditable]';
    const HANDLED = '.dlux-row-actions-trigger, [data-dynamic-modal]';

    /** The page's content as the server sent it, by the model whose tables are left out. */
    let sent = new Map();
    /** The names of its buttons for the ribbon, and its ribbons as they are shown: a script may have added others. */
    let sentTools = new Set();
    let sentRibbons = [];

    function mainOf(doc) {
        return doc.getElementById('mainContent');
    }

    function tablesOf(main, model) {
        return Array.from(main.querySelectorAll(TABLES))
            .filter((shell) => shell.dataset.dluxTableModel === model && !shell.closest('.modal'));
    }

    function replaceable(shell) {
        const table = shell.querySelector('table');
        return !!table && !shell.querySelector('script')
            && Array.from(table.querySelectorAll(CONTROLS)).every((control) => control.matches(HANDLED));
    }

    /** Every element, attribute and text under `node`, except the elements in `tables`. */
    function write(node, tables, parts) {
        if (node.nodeType === Node.TEXT_NODE) {
            const text = node.nodeValue.replace(/\s+/g, ' ').trim();
            if (text) parts.push(text);
        } else if (node.nodeType === Node.ELEMENT_NODE && !node.matches(APART)) {
            parts.push(`<${node.localName}>`);
            if (tables.includes(node)) return;
            Array.from(node.attributes).forEach(({ name, value }) => {
                if (name !== 'nonce') parts.push(`${name}=${value}`);
            });
            (node.localName === 'template' ? node.content : node).childNodes
                .forEach((child) => write(child, tables, parts));
        }
    }

    function follows(element, other) {
        return !!(other.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING);
    }

    /** The content of `doc` up to this file's tag: the main part and the modals beside it. */
    function contentOf(doc, model) {
        const main = mainOf(doc);
        const own = doc.querySelector(OWN_TAG);
        const parts = [];
        write(main, tablesOf(main, model), parts);
        doc.querySelectorAll('.modal').forEach((modal) => {
            if (!main.contains(modal) && follows(own, modal)) write(modal, [], parts);
        });
        return parts.join('\n').replace(CSRF_TOKEN, '');
    }

    /** What the page hands its scripts after that content: JSON data and inline scripts,
     *  without those of the form in the dynamic modal. */
    function scriptDataOf(doc) {
        const own = doc.querySelector(OWN_TAG);
        return Array.from(doc.querySelectorAll('body script:not([src])'))
            .filter((script) => follows(script, own) && !script.closest('#universalDynamicModal'))
            .map((script) => script.textContent).join('\n').replace(CSRF_TOKEN, '');
    }

    function ribbonsOf(doc) {
        return Array.from(mainOf(doc)?.querySelectorAll('.dlux-ribbon-header') || []).filter((ribbon) => !ribbon.closest('.modal'));
    }

    function nameOf(tool) {
        return tool.matches(COLUMNS) ? `columns ${tool.dataset.personalColumnsLaunch}` : `download ${tool.dataset.dluxDownloads}`;
    }

    /** Take `doc` as the page now shown. Its scripts must not have changed it yet. */
    function remember(doc) {
        const main = mainOf(doc);
        const models = main && doc.querySelector(OWN_TAG)
            ? Array.from(main.querySelectorAll(TABLES), (shell) => shell.dataset.dluxTableModel) : [];
        sent = new Map(Array.from(new Set(models), (model) => [model, contentOf(doc, model)]));
        sentTools = new Set(Array.from(doc.querySelectorAll(TOOLS), nameOf));
    }

    /** Whether the server sends the same page as before, but for the tables of `model`. */
    function restUnchanged(next, model) {
        return !!next.querySelector(OWN_TAG) && sent.get(model) === contentOf(next, model)
            && scriptDataOf(document) === scriptDataOf(next);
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

    /** The buttons that the tables of `next` bring, in the ribbons and at the tables that stay: other records
     *  may have another download, and the address of a columns button lasts an hour. `parts` have come from `next`. */
    function renewTools(next, parts = []) {
        const fresh = new Map(Array.from(next.querySelectorAll(TOOLS), (tool) => [nameOf(tool), tool]));
        document.querySelectorAll(TOOLS).forEach((tool) => {
            const source = fresh.get(nameOf(tool));
            if (!source) {
                if (sentTools.has(nameOf(tool)) && tool.closest('.dlux-ribbon-header') && !tool.closest('.modal')) tool.remove();
            } else if (tool.matches(COLUMNS)) tool.dataset.dynamicModal = source.dataset.dynamicModal;
            else if (!tool.isEqualNode(source)) tool.replaceWith(document.importNode(source, true));
        });
        const ribbons = ribbonsOf(document).filter((ribbon) => sentRibbons.includes(ribbon) || parts.some((part) => part.contains(ribbon)));
        sentRibbons = ribbons;
        const nextRibbons = ribbonsOf(next);
        if (nextRibbons.length !== ribbons.length) return;
        nextRibbons.forEach((from, index) => {
            const source = from.querySelector('.dlux-ribbon-actions');
            if (!source) return;
            const own = new Map(Array.from(ribbons[index].querySelectorAll(TOOLS), (tool) => [nameOf(tool), tool]));
            const tools = Array.from(source.querySelectorAll(TOOLS));
            if (tools.every((tool) => own.has(nameOf(tool)))) return;
            let host = ribbons[index].querySelector('.dlux-ribbon-actions');
            if (!host) {
                host = document.importNode(source, false);
                ribbons[index].append(host);
            }
            host.append(...tools.map((tool) => own.get(nameOf(tool)) || document.importNode(tool, true)));
        });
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
                || !restUnchanged(next, model)) return false;
            shells.forEach((shell, index) => {
                const added = document.importNode(nextShells[index], true);
                const scrolled = shell.querySelector('.dlux-table-scroll')?.scrollLeft || 0;
                shell.replaceWith(added);
                const scroller = added.querySelector('.dlux-table-scroll');
                if (scroller && scrolled) scroller.scrollLeft = scrolled;
                added.dispatchEvent(new CustomEvent('dlux:table-refreshed', { bubbles: true, detail: { model } }));
            });
            renewTools(next);
            showNotices(notices);
            remember(next);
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
        remember,
        renewTools,
        showKeptNotices,
        /** Show the notices of a fetched page after the load that follows. */
        keepNotices(doc) {
            const main = mainOf(doc);
            keepNotices(main && main.querySelector(NOTICES));
        },
    };

    remember(document);
    sentRibbons = ribbonsOf(document);
    document.addEventListener('dlux:page-content-loaded', () => { sentRibbons = ribbonsOf(document); });
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', showKeptNotices);
    else showKeptNotices();
    document.addEventListener('dlux:page-content-loaded', showKeptNotices);
}());
