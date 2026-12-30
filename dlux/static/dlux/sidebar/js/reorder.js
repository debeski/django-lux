/* A person's own order of the sidebar.
 *
 * The button in the sidebar's toolbar turns the reorder mode on: each entry shows a grip
 * in place of its icon, and DluxSortable (helpers/sortable), loaded at that moment, moves
 * entries within a folder and between folders. Links lead nowhere meanwhile, folders open
 * and close as usual. The button, Escape and a click outside the sidebar end the mode.
 * A person with an order of their own also gets a button there that brings the site's back.
 *
 * What is saved is the order alone, `sidebar_tree: {entries: [{kind, id, items}]}`: names,
 * icons and permissions stay those of the site (merge_sidebar_entries in discovery/merge.py).
 */
(function () {
    'use strict';

    const ENTRIES = '[data-entry-kind][data-entry-id]';
    const FOLDERS = '[data-group-dropzone]';
    let leave = null;
    let ordered = false;

    const hasOwnOrder = () => ordered || Boolean(window.USER_PREFS?.sidebar_tree?.entries?.length);
    const isFolder = (entry) => entry.dataset.entryKind === 'group';
    const nameOf = (entry) => {
        const label = entry.querySelector(isFolder(entry) ? '.sidebar-folder-button .text-start' : '.sidebar-tree-label');
        return (label || entry).textContent.trim();
    };

    /* Saving: one request at a time, because two at once could undo each other. */

    const TIME_LIMIT = 10000;
    let unsaved = null;
    let running = null;

    async function send(leaving) {
        const request = { change: unsaved, leaving, controller: new AbortController() };
        const { signal } = request.controller;
        unsaved = null;
        running = request;
        const limit = window.setTimeout(() => {
            request.controller.abort(new DOMException('No answer in time', 'TimeoutError'));
        }, TIME_LIMIT);
        request.answer = window.updatePreferences(request.change, { signal, keepalive: leaving });
        await request.answer;
        window.clearTimeout(limit);
        if (running !== request) return;
        running = null;
        const waiting = Boolean(unsaved);
        // Without an answer in time it goes along with the next change, or when the page is left.
        if (signal.aborted) unsaved = { ...request.change, ...unsaved };
        if (waiting) send(false);
    }

    function save(change) {
        unsaved = { ...unsaved, ...change };
        if (!running) send(false);
    }

    /**
     * Delete the person's own order after what is on its way; true once the server has done it.
     * Without that answer it is not sent again, and an order that was still waiting waits on.
     */
    async function deleteOrder() {
        while (running) await running.answer;
        const waiting = unsaved;
        save({ sidebar_tree: null });
        let done = false;
        while (running) done = await running.answer;
        if (done === true) return true;
        const { sidebar_tree: tree, ...rest } = { ...waiting, ...unsaved };
        const own = tree || waiting?.sidebar_tree;
        if (own) rest.sidebar_tree = own;
        unsaved = Object.keys(rest).length ? rest : null;
        return false;
    }

    /** The page is left, or may be: what has no answer yet goes out at once, and outlives the page. */
    function saveBeforeLeaving() {
        if (!unsaved && (!running || running.leaving)) return;
        if (running) {
            unsaved = { ...running.change, ...unsaved };
            running.controller.abort();
        }
        send(true);
    }
    // `beforeunload` comes before the next page is asked for, which then shows the new order.
    window.addEventListener('beforeunload', saveBeforeLeaving);
    window.addEventListener('pagehide', saveBeforeLeaving);
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') saveBeforeLeaving();
    });

    function read(list) {
        return Array.from(list.children).filter((child) => child.matches(ENTRIES)).map((entry) => {
            const { entryKind: kind, entryId: id } = entry.dataset;
            if (!isFolder(entry)) return { kind, id };
            const folder = entry.querySelector(FOLDERS);
            return { kind, id, items: folder ? read(folder) : [] };
        });
    }

    /** #sidebarTreeData holds the entries of the page in full; keep it in the order shown. */
    function updateTreeData(entries) {
        const data = document.getElementById('sidebarTreeData');
        if (!data) return;
        const known = new Map();
        const learn = (entry) => {
            known.set(`${entry.kind}:${entry.id}`, entry);
            (entry.items || []).forEach(learn);
        };
        JSON.parse(data.textContent).forEach(learn);
        const full = ({ kind, id, items }) => ({ ...known.get(`${kind}:${id}`), kind, id, ...(items && { items: items.map(full) }) });
        data.textContent = JSON.stringify(entries.map(full));
    }

    function gripFor(entry, label) {
        const grip = document.createElement('button');
        grip.type = 'button';
        grip.className = 'sidebar-grip';
        grip.setAttribute('aria-label', `${label}: ${nameOf(entry)}`);
        const icon = document.createElement('i');
        icon.className = 'bi bi-grip-vertical';
        icon.setAttribute('aria-hidden', 'true');
        grip.append(icon);
        return grip;
    }

    /** Ask, and give up the person's own order. The page loads again: only the server draws folders that were emptied. */
    function askForSiteOrder(button) {
        const prompt = document.getElementById('dluxConfirmModal');
        prompt.addEventListener('hidden.bs.modal', () => button.focus(), { once: true });
        window.dluxConfirmPassword({
            title: button.textContent.trim(),
            description: button.dataset.confirmText,
            icon: 'bi-arrow-counterclockwise',
            async onConfirm() {
                // Without a text of its own the window says that no answer came back.
                if (!await deleteOrder()) throw new Error();
                window.location.reload();
            },
        });
    }

    function enter(sidebar, toggle) {
        const root = document.getElementById('sidebarTreeRoot');
        if (!root) return;
        const controller = new AbortController();
        const { signal } = controller;
        const undo = [];
        const each = (selector, change) => root.querySelectorAll(selector).forEach((element) => undo.push(change(element)));

        leave = () => {
            leave = null;
            controller.abort();
            undo.reverse().forEach((step) => step());
            sidebar.classList.remove('reorder-mode');
            toggle.classList.remove('active');
            toggle.setAttribute('aria-pressed', 'false');
        };

        sidebar.classList.add('reorder-mode');
        toggle.classList.add('active');
        toggle.setAttribute('aria-pressed', 'true');
        each('a[href]', (link) => {
            const href = link.getAttribute('href');
            link.removeAttribute('href');
            return () => link.setAttribute('href', href);
        });
        each('.sidebar-folder-button', (button) => {
            button.setAttribute('data-dlux-sortable-open', '');
            return () => button.removeAttribute('data-dlux-sortable-open');
        });
        each(ENTRIES, (entry) => {
            const grip = gripFor(entry, toggle.getAttribute('aria-label'));
            (isFolder(entry) ? entry.querySelector('.accordion-header') : entry).prepend(grip);
            return () => grip.remove();
        });

        const siteOrder = document.getElementById('sidebarSiteOrder');
        siteOrder.hidden = !hasOwnOrder();
        siteOrder.addEventListener('click', () => askForSiteOrder(siteOrder), { signal });
        undo.push(() => { siteOrder.hidden = true; });

        // Outside this mode sidebar/js/main.js saves which folders are open.
        const saveOpenFolders = () => save({ open_accordions: Array.from(root.querySelectorAll('.accordion-collapse.show'), (folder) => folder.id) });
        root.addEventListener('shown.bs.collapse', saveOpenFolders, { signal });
        root.addEventListener('hidden.bs.collapse', saveOpenFolders, { signal });
        document.addEventListener('click', (event) => {
            if (!sidebar.contains(event.target) && !event.target.closest('.modal')) leave();
        }, { signal });
        document.addEventListener('keydown', (event) => {
            if (event.key !== 'Escape' || !(sidebar.contains(event.target) || event.target === document.body)) return;
            leave();
            toggle.focus();
        }, { signal });

        // On a phone, as Back or another menu does.
        sidebar.addEventListener('dlux:sidebar-closed', leave, { signal });

        const started = leave;
        window.DluxAssets.load('sortable').then(() => {
            if (!signal.aborted) sort(root, toggle, undo);
        }).catch(() => {
            if (leave === started) leave();
        });
    }

    function sort(root, toggle, undo) {
        const onChange = ({ item, to }) => {
            item.classList.toggle('sidebar-root-item', !isFolder(item) && to === root);
            item.classList.toggle('sidebar-group-item', to !== root);
            const entries = read(root);
            updateTreeData(entries);
            save({ sidebar_tree: { entries } });
            ordered = true;
            document.getElementById('sidebarSiteOrder').hidden = false;
        };
        const shared = {
            items: ENTRIES,
            handle: '.sidebar-grip',
            key: (entry) => `${entry.dataset.entryKind}:${entry.dataset.entryId}`,
            group: 'dlux-sidebar',
            canDrop: ({ item, to }) => !isFolder(item) || to === root,
            onChange,
        };
        [root, ...root.querySelectorAll(FOLDERS)].forEach((list) => {
            const name = list === root ? toggle.dataset.outsideFolders : nameOf(list.closest('[data-entry-kind="group"]'));
            undo.push(window.DluxSortable.create(list, { ...shared, labels: { item: nameOf, list: name } }).destroy);
        });
    }

    window.DluxDom.component('#sidebar', (sidebar, { signal }) => {
        sidebar.addEventListener('click', (event) => {
            const toggle = event.target.closest('#sidebarReorderToggle');
            if (!toggle) return;
            if (leave) leave();
            else enter(sidebar, toggle);
        }, { signal });
    });
    // The mode ends with the entries it was turned on for.
    window.DluxDom.component('#sidebarTreeRoot', () => () => { if (leave) leave(); });
}());
