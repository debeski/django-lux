/* In-place navigation, private to DjangoLux (dlux/inplace.py).
 *
 * Loaded only on a page that may be left in place. A click on a link to another such
 * page, in the page itself or in [data-dlux-inplace-links] around it, fetches that page
 * as it is and puts its #mainContent and [data-dlux-inplace-region] parts into this one.
 * The parts' scripts start and stop with their markup (DluxDom.component). Tabs, sorting,
 * paging and filter forms (method="get") lead to the page itself: then the place on the
 * page and the focus stay. A page that names its `part` (dlux/inplace.py) starts at the top
 * when another part is shown.
 *
 * Anything that is not certain is a full load of the same address: a redirect, an
 * error, a page without the mark, inline script, another version, language, user,
 * menu or setting than this page was made with, an open window, or a listener that
 * refuses `dlux:page-leave`. Nothing on the page has changed at that point. A listener that
 * asks the person itself calls `detail.hold()` instead, and then `leave()` or `stay()`, which
 * `dlux:page-stays` follows.
 *
 * `dlux:page-content-loaded` follows on the document once the new page is in, with
 * the parts that were filled in `detail.parts`. Shared scripts that prepare markup
 * at load prepare those parts again.
 *
 * DluxInplace.refresh() shows the current address as it is now, for a change that
 * may also have altered the page around the parts: then it loads the page. The
 * system name, logo, icon, footer text and home screen links ([data-dlux-inplace-label])
 * are only text and addresses, so they follow without a load. DluxInplace.refresh('.my-card') replaces only
 * that element, and says whether it could; `dlux:page-part-loaded` follows.
 */
(function () {
    'use strict';

    const TIMEOUT_MS = 15000;
    const LINKS = '[data-dlux-inplace-links]';
    const REGION = 'data-dlux-inplace-region';
    const LABEL = 'data-dlux-inplace-label';
    const PAGE_DATA = 'dlux-inplace-page';
    const PLACES = 'dlux-inplace-places';
    const LOADS = 'dlux-inplace-loads';
    const TOKEN = 'input[name="csrfmiddlewaretoken"]';
    const USER_INPUT = ['wheel', 'touchstart', 'pointerdown', 'keydown'];

    const pageData = document.getElementById(PAGE_DATA);
    if (!pageData || !window.DluxAssets || !window.DluxDom || window !== window.top) return;

    const root = document.documentElement;
    // Before any other script has touched the page.
    let frame = frameOf(document);
    let addresses = addressesIn(pageData);
    let bodyMark = attributesOf(document.body);
    let shown = addressOf(window.location);
    let visit = null;
    let chosen = null; // The select whose choice asked for another page last.
    let entryCount = 0;
    let entry = (window.history.state && window.history.state.dluxInplace) || newEntry();
    // Where each history entry was left. Kept for the tab, as a reload ends this page.
    const scrolled = new Map(stored(PLACES));
    let placesKept = false;
    let placeNow = 0;

    const status = document.createElement('div');
    status.className = 'visually-hidden';
    status.setAttribute('role', 'status');
    document.body.appendChild(status);
    window.history.replaceState({ ...window.history.state, dluxInplace: entry }, '');
    // A script tag goes with the part it sits in. Its file has still run.
    executableScripts(document).forEach((script) => {
        if (script.src) window.DluxAssets.script(script.src);
    });

    function stored(name) {
        try {
            return JSON.parse(window.sessionStorage.getItem(name)) || [];
        } catch (_error) {
            return [];
        }
    }

    function storePlaces() {
        scrolled.set(entry, window.DluxDom.scroller().scrollTop);
        try {
            window.sessionStorage.setItem(PLACES, JSON.stringify(Array.from(scrolled).slice(-100)));
        } catch (_error) {
            // Without storage a reload starts at the top.
        }
    }

    /** A link that leads to a file, or to a page with other bars, needs a load each time. After
     *  two such answers it is followed as usual, so the server does not draw each one twice. */
    function countLoad(url, needed) {
        const loads = new Map(stored(LOADS));
        const kind = kindOf(url);
        if (!needed && !loads.has(kind)) return;
        if (needed) loads.set(kind, (loads.get(kind) || 0) + 1);
        else loads.delete(kind);
        try {
            window.sessionStorage.setItem(LOADS, JSON.stringify(Array.from(loads).slice(-100)));
        } catch (_error) {
            // Without storage it is asked for again.
        }
    }

    function kindOf(url) {
        return `${url.pathname}?${Array.from(new Set(url.searchParams.keys())).sort().join('&')}`;
    }

    function newEntry() {
        entryCount += 1;
        return `${Date.now().toString(36)}-${entryCount}`;
    }

    /** The pages worth asking for in place: DjangoLux's by address, a project's by pattern.
     *  And the part of its address that this page shows. */
    function addressesIn(data) {
        const { paths = [], patterns = [], part = '' } = window.dluxParseJson(data.textContent, {});
        return {
            part,
            paths,
            patterns: patterns.flatMap((pattern) => {
                try {
                    return [new RegExp(pattern)];
                } catch (_error) {
                    return []; // A converter of a project's own that only Python reads.
                }
            }),
        };
    }

    function addressOf(url) {
        return url.pathname + url.search;
    }

    function attributesOf(element) {
        return Array.from(element.attributes)
            .filter((attr) => attr.name.startsWith('data-dlux-'))
            .map((attr) => `${attr.name}=${attr.value}`)
            .sort()
            .join('\n');
    }

    function mainOf(doc) {
        return doc.getElementById('mainContent');
    }

    function regionsOf(doc) {
        const regions = new Map([['main', mainOf(doc)]]);
        doc.querySelectorAll(`[${REGION}]`).forEach((element) => regions.set(element.getAttribute(REGION), element));
        return regions;
    }

    function shellLinks(doc) {
        const main = mainOf(doc);
        return Array.from(doc.querySelectorAll(LINKS))
            .filter((zone) => !main || !main.contains(zone))
            .flatMap((zone) => Array.from(zone.querySelectorAll('a[href]')));
    }

    /** The windows around the parts. One that only the next page has would be missing after
     *  the switch: a page that closes one tag too many leaves its own there. */
    function shellWindows(doc) {
        return Array.from(doc.querySelectorAll('.modal[id], dialog[id]'))
            .filter((element) => !inPart(element)).map((element) => element.id);
    }

    /** The menus' addresses. Scripts move menu items about, so their order is free. */
    function hrefs(links) {
        return links.map((link) => link.getAttribute('href')).sort().join('\n');
    }

    function labelsOf(doc) {
        return new Map(Array.from(doc.querySelectorAll(`[${LABEL}]`), (element) => [element.getAttribute(LABEL), element]));
    }

    /** Where a label keeps what it shows: a picture in an address, the rest in its content. */
    function addressIn(label) {
        return { IMG: 'src', LINK: 'href' }[label.tagName];
    }

    function showLabels(next) {
        const nextLabels = labelsOf(next);
        labelsOf(document).forEach((label, name) => {
            const source = nextLabels.get(name);
            if (!source || source.tagName !== label.tagName) return;
            const address = addressIn(label);
            if (!address) {
                label.replaceChildren(...Array.from(source.childNodes, (node) => document.importNode(node, true)));
            } else if (label.getAttribute(address) !== source.getAttribute(address)) {
                label.setAttribute(address, source.getAttribute(address));
            }
        });
    }

    /** Everything around the parts, as the server sent it, without what the labels show. */
    function frameOf(doc) {
        return [doc.head, doc.body].map((half) => {
            const copy = half.cloneNode(true);
            // The last one is a stand-in that base_head.js adds for old project scripts.
            copy.querySelectorAll(`#mainContent, [${REGION}], #${PAGE_DATA}, ${TOKEN}, meta[name="csrf-token"], title, noscript, #dlux-strings-data:empty`)
                .forEach((element) => element.remove());
            // The files of a list or a tool on the page, which may have been fetched already.
            copy.querySelectorAll('link[rel="stylesheet"][href], script[src]').forEach((element) => {
                if (window.DluxAssets.bundled(element.getAttribute('href') || element.getAttribute('src'))) element.remove();
            });
            copy.querySelectorAll('[nonce]').forEach((element) => element.removeAttribute('nonce'));
            copy.querySelectorAll(`[${LABEL}]`).forEach((label) => {
                if (addressIn(label)) label.removeAttribute(addressIn(label));
                else label.replaceChildren();
            });
            return copy.innerHTML;
        }).join('\n');
    }

    function headUser(doc) {
        const script = doc.querySelector('script[data-clipboard-user]');
        return script ? script.getAttribute('data-clipboard-user') : null;
    }

    /** Whether everything around the parts is what this page already has. */
    function sameShell(next) {
        const nextRoot = next.documentElement;
        return ['lang', 'dir', 'data-dlux'].every((name) => nextRoot.getAttribute(name) === root.getAttribute(name))
            && headUser(next) === headUser(document)
            && attributesOf(next.body) === bodyMark
            && shellWindows(next).every((id) => document.getElementById(id))
            && hrefs(shellLinks(next)) === hrefs(shellLinks(document))
            && Array.from(next.querySelectorAll('head script[type="application/json"]')).every((data) => {
                if (data.id === PAGE_DATA) return true;
                const own = document.getElementById(data.id);
                return own && settingsIn(own) === settingsIn(data);
            });
    }

    /** The menu saves its open folders and its width as they are changed, and shows
     *  them already. The number of rows and the kind of search only matter to the server. What a
     *  project's own controls saved is in USER_PREFS at once. Any other difference in the settings needs a load. */
    function settingsIn(data) {
        if (data.id !== 'user-prefs-data') return data.textContent;
        const { open_accordions: _open, sidebar_collapsed: _collapsed, table_page_size: _rows, search_match: _match, app, ...rest } = window.dluxParseJson(data.textContent, {});
        const own = data.ownerDocument === document && window.USER_PREFS ? window.USER_PREFS.app : app;
        return JSON.stringify([rest, inOrder(own || {})]);
    }

    /** The database gives the keys back in an order of its own. */
    function inOrder(value) {
        if (Array.isArray(value)) return value.map(inOrder);
        if (!value || typeof value !== 'object') return value;
        return Object.keys(value).sort().map((key) => [key, inOrder(value[key])]);
    }

    function inPart(element) {
        return !!element.closest(`#mainContent, [${REGION}]`);
    }

    function stylesheets(doc) {
        return Array.from(doc.querySelectorAll('link[rel="stylesheet"][href]'))
            .filter((link) => !link.matches('[data-dlux-theme-css], [data-dlux-theme-components]'));
    }

    function fileOf(element, name) {
        return addressOf(new URL(element.getAttribute(name), window.location.href));
    }

    /** Fetch the next page's stylesheets without applying them yet. Those inside
     *  its parts go beside the parts, so they are ready when the parts arrive. */
    function prepareStyles(next) {
        const present = new Map(stylesheets(document).filter((link) => !inPart(link)).map((link) => [fileOf(link, 'href'), link]));
        const wanted = new Set();
        const added = [];
        const loads = [];
        let anchor = null;
        stylesheets(next).reverse().forEach((source) => {
            const file = fileOf(source, 'href');
            wanted.add(file);
            const own = present.get(file);
            if (own) {
                anchor = own;
                return;
            }
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.media = 'not all';
            loads.push(new Promise((resolve, reject) => {
                link.addEventListener('load', resolve, { once: true });
                link.addEventListener('error', () => reject(new Error(`Failed to load ${file}`)), { once: true });
            }));
            link.href = source.getAttribute('href');
            if (anchor) anchor.parentNode.insertBefore(link, anchor);
            else document.body.appendChild(link);
            added.push({ link, media: source.getAttribute('media') });
            anchor = link;
        });
        return {
            loaded: Promise.all(loads),
            apply() {
                added.forEach(({ link, media }) => {
                    if (media) link.media = media;
                    else link.removeAttribute('media');
                });
                present.forEach((link, file) => {
                    if (!wanted.has(file) && !window.DluxAssets.bundled(link.href)) link.remove();
                });
            },
            drop() {
                added.forEach(({ link }) => link.remove());
            },
        };
    }

    function executableScripts(doc) {
        return Array.from(doc.querySelectorAll('script')).filter((script) => window.DluxDom.executable(script));
    }

    async function loadScripts(next) {
        await Promise.all(executableScripts(next).map((script) => window.DluxAssets.script(script.src)));
    }

    function showCurrentLink(next) {
        // Two menus may mark another link each for the same page, so a named one is read by itself.
        const nameOf = (link) => `${link.closest(LINKS).getAttribute('data-dlux-inplace-links')} ${link.getAttribute('href')}`;
        const nextLinks = new Map(shellLinks(next).flatMap((link) => [[link.getAttribute('href'), link], [nameOf(link), link]]));
        shellLinks(document).forEach((link) => {
            const source = nextLinks.get(nameOf(link)) || nextLinks.get(link.getAttribute('href'));
            link.classList.toggle('active', source.classList.contains('active'));
            const current = source.getAttribute('aria-current');
            if (current) link.setAttribute('aria-current', current);
            else link.removeAttribute('aria-current');
        });
    }

    /** Also while one fades in or out: `modal-open` is on the body from the first moment to the last. */
    const windowOpen = () => Boolean(document.querySelector('.modal-open, .modal.show, .offcanvas:is(.show, .showing, .hiding)'));

    /** End what libraries keep for the elements of a part: Bootstrap remembers each
     *  element it was used on, and a date picker listens on the document. */
    function release(part) {
        const kinds = ['Modal', 'Collapse', 'Dropdown', 'Tab', 'Tooltip', 'Popover', 'Offcanvas', 'Alert', 'Toast', 'Button']
            .map((name) => window.bootstrap && window.bootstrap[name]).filter(Boolean);
        part.querySelectorAll('*').forEach((element) => {
            kinds.forEach((kind) => {
                const instance = kind.getInstance(element);
                if (!instance) return;
                // Bootstrap still has to end the movement, and cannot without the instance.
                if (element.classList.contains('collapsing')) {
                    ['shown', 'hidden'].forEach((end) => element.addEventListener(`${end}.bs.collapse`, (event) => {
                        if (event.target === element) instance.dispose();
                    }));
                } else instance.dispose();
            });
            if (element.datepicker && typeof element.datepicker.destroy === 'function') element.datepicker.destroy();
        });
    }

    /** The form token goes with the sign-in, which another tab may have renewed. */
    function renewToken(next) {
        const meta = next.querySelector('meta[name="csrf-token"]');
        const own = document.querySelector('meta[name="csrf-token"]');
        if (!meta || !own) return;
        own.content = meta.content;
        document.querySelectorAll(TOKEN).forEach((input) => {
            if (!inPart(input)) input.value = meta.content;
        });
    }

    function putIn(next) {
        const own = regionsOf(document);
        regionsOf(next).forEach((source, name) => {
            executableScripts(source).forEach((script) => script.remove());
            stylesheets(source).forEach((link) => link.remove());
            const part = own.get(name);
            release(part);
            part.replaceChildren(...Array.from(source.childNodes, (node) => document.importNode(node, true)));
        });
        showCurrentLink(next);
        showLabels(next);
        renewToken(next);
        document.title = next.title;
    }

    /** A page's scripts fill it in right after the switch. The browser would take that
     *  for content growing above the place, and move it further on every Back. */
    function holdPlace(held) {
        root.toggleAttribute('data-dlux-inplace-place', held);
        USER_INPUT.forEach((name) => {
            if (held) document.addEventListener(name, letPlaceGo, { capture: true, passive: true });
            else document.removeEventListener(name, letPlaceGo, { capture: true });
        });
    }

    /** Back and Forward between pages shown in place: the place is ours to restore, before
     *  that the browser would move the page that is still there. */
    function keepPlaces(ours) {
        placesKept = placesKept || ours;
        window.history.scrollRestoration = ours ? 'manual' : 'auto';
    }

    function letPlaceGo() {
        holdPlace(false);
    }

    function settle(url, scrollTop) {
        const main = mainOf(document);
        let target = null;
        if (scrollTop === null && url.hash) {
            try {
                target = document.getElementById(decodeURIComponent(url.hash.slice(1)));
            } catch (_error) {
                target = null;
            }
        }
        holdPlace(scrollTop !== null);
        main.tabIndex = -1;
        (main.querySelector('[autofocus]') || main).focus({ preventScroll: true });
        if (target) target.scrollIntoView();
        else window.DluxDom.scroller().scrollTop = scrollTop || 0;
        status.textContent = document.title;
    }

    /** Where to look for the new rows, after a control whose own place says nothing about it: the buttons
     *  under a long table, and a ribbon that has stayed in view far down the list. */
    function startOf(from) {
        const kind = from && ['.dlux-table-footer', '.dlux-ribbon-header.is-stuck'].find((one) => from.closest(one));
        if (!kind) return null;
        if (kind === '.dlux-table-footer') return { selector: '.dlux-table-shell', index: 0 };
        const selector = '.dlux-ribbon-header';
        return { selector, index: Array.from(mainOf(document).querySelectorAll(selector)).indexOf(from.closest(selector)) };
    }

    /** What stays when a page is shown again with other rows: the place, and the focus on
     *  the control that was used, or on its like. */
    function keepPlace(from) {
        const main = mainOf(document);
        const element = document.activeElement;
        const kept = { top: window.DluxDom.scroller().scrollTop, start: startOf(from), selector: '', caret: null };
        if (!element || element === main || !main.contains(element)) return kept;
        const column = element.matches('.dlux-table-sort-link') && element.closest('[data-dlux-table-col]');
        const step = element.closest('.dlux-page-prev, .dlux-page-next');
        if (column) {
            // The next press is on the same header, which a phone may have scrolled to.
            const box = element.closest('.dlux-table-scroll');
            if (box) kept.table = { index: Array.from(main.querySelectorAll('.dlux-table-scroll')).indexOf(box), left: box.scrollLeft };
            kept.selector = `[data-dlux-table-col="${CSS.escape(column.dataset.dluxTableCol)}"] .dlux-table-sort-link`;
        } else if (step) {
            kept.selector = `.${step.classList.contains('dlux-page-next') ? 'dlux-page-next' : 'dlux-page-prev'} a`;
        } else if (element.id) {
            kept.selector = `#${CSS.escape(element.id)}`;
        } else if (element.name) {
            kept.selector = `[name="${CSS.escape(element.name)}"]`;
        } else if (element.matches('a[href]')) {
            kept.selector = `a[href="${CSS.escape(element.getAttribute('href'))}"]`;
        }
        if (typeof element.selectionStart === 'number') kept.caret = [element.selectionStart, element.selectionEnd];
        return kept;
    }

    /** Where the rows start to show: under the titlebar when the page itself scrolls. */
    function topEdge() {
        const scroller = window.DluxDom.scroller();
        return (scroller === document.scrollingElement ? 0 : scroller.getBoundingClientRect().top)
            + (parseFloat(getComputedStyle(scroller).scrollPaddingTop) || 0) * window.DluxDom.zoom();
    }

    function returnTo(kept) {
        const main = mainOf(document);
        const start = kept.start && main.querySelectorAll(kept.start.selector)[kept.start.index];
        if (start && start.matches('.dlux-ribbon-header')) window.DluxRibbonSticky.toStart(start);
        else if (start && start.getBoundingClientRect().top < topEdge()) start.scrollIntoView({ block: 'start' });
        const box = kept.table && main.querySelectorAll('.dlux-table-scroll')[kept.table.index];
        if (box) box.scrollLeft = kept.table.left;
        const element = kept.selector && (box || main).querySelector(kept.selector);
        if (!element) return;
        element.focus({ preventScroll: true });
        if (kept.caret && typeof element.setSelectionRange === 'function') {
            try {
                element.setSelectionRange(...kept.caret);
            } catch (_error) {
                // A number or a date field has no caret to set.
            }
        }
    }

    /** What the visitor has unfolded in the page: a <details> with an id, and the part of a
     *  button marked `data-dlux-keep-open`. */
    function unfolded() {
        return Array.from(mainOf(document).querySelectorAll(
            'details[id][open], [data-dlux-keep-open][aria-controls][aria-expanded="true"]'), (element) => (
            element.localName === 'details' ? `details#${CSS.escape(element.id)}`
                : `[data-dlux-keep-open][aria-controls="${CSS.escape(element.getAttribute('aria-controls'))}"]`));
    }

    function unfold(selectors) {
        selectors.forEach((selector) => {
            const element = mainOf(document).querySelector(selector);
            if (!element) return;
            if (element.localName === 'details') element.open = true;
            else if (element.getAttribute('aria-expanded') !== 'true') element.click();
        });
    }

    async function fetchPage(url, signal, fresh) {
        const response = await window.fetch(addressOf(url), {
            headers: { Accept: 'text/html' },
            credentials: 'same-origin',
            redirect: 'manual',
            cache: fresh ? 'no-store' : 'default',
            signal,
        });
        if (!usable(response)) {
            if (response.ok) countLoad(url, true);
            throw new Error('The answer is not a page.');
        }
        return new DOMParser().parseFromString(await response.text(), 'text/html');
    }

    function usable(response) {
        return response.ok
            && response.type === 'basic'
            && (response.headers.get('Content-Type') || '').startsWith('text/html')
            && !response.headers.has('Content-Disposition');
    }

    function readable(next) {
        const own = regionsOf(document);
        const parts = regionsOf(next);
        return next.getElementById(PAGE_DATA)
            && parts.get('main')
            && parts.size === own.size
            && Array.from(parts.keys()).every((name) => own.has(name))
            && executableScripts(next).every((script) => script.hasAttribute('src')
                && new URL(script.getAttribute('src'), window.location.href).origin === window.location.origin)
            && !next.querySelector('style')
            && sameShell(next);
    }

    function fullLoad(url, moved) {
        const overlays = window.DluxPhoneOverlays;
        if (moved) window.location.reload();
        else if (overlays) overlays.leaveTo(url.href);
        else window.location.assign(url.href);
    }

    /** Back and Forward have changed the address already: the page that stays gets its own again. */
    function keepAddress() {
        if (visit || addressOf(window.location) === shown) return;
        entry = newEntry();
        window.history.pushState({ dluxInplace: entry }, '', shown);
    }

    /** Show `url`. `moved` names the history entry to go to when the address is
     *  already the right one (Back, Forward, a refresh). `whole` asks for everything
     *  around the parts to be as it was too, not only what the next page relies on.
     *  `from` is the link or the form that asks. */
    async function go(url, moved, whole, from) {
        if (visit) visit.abort();
        const controller = new AbortController();
        visit = controller;
        let held = false;
        const event = new CustomEvent('dlux:page-leave', {
            cancelable: true,
            detail: {
                url: url.href,
                // The page itself, as the server has it now.
                again: addressOf(url) === shown,
                /** For a listener that asks the person: nothing happens until it calls one of these. */
                hold() {
                    held = true;
                    visit = null;
                    return {
                        leave() {
                            // Back or Forward again meanwhile: the address is another one by now.
                            const there = addressOf(window.location) === addressOf(url);
                            return go(url, there ? moved : null, whole, from);
                        },
                        stay() {
                            keepAddress();
                            if (chosen) Array.from(chosen.options).forEach((option) => { option.selected = option.defaultSelected; });
                            chosen = null;
                            document.dispatchEvent(new Event('dlux:page-stays'));
                        },
                    };
                },
            },
        });
        const allowed = document.dispatchEvent(event);
        if (held) {
            if (!visit) root.removeAttribute('data-dlux-inplace-busy');
            return;
        }
        if (!allowed || windowOpen()) {
            fullLoad(url, moved);
            return;
        }
        const timeout = window.setTimeout(() => controller.abort(new Error('timeout')), TIMEOUT_MS);
        // A link the browser follows itself meanwhile: a full load here would take its place.
        let leaving = false;
        const left = () => { leaving = true; };
        window.addEventListener('beforeunload', left);
        let styles = null;
        let next = null;
        root.setAttribute('data-dlux-inplace-busy', '');
        try {
            next = await fetchPage(url, controller.signal, whole);
            if (visit !== controller) return;
            const nextFrame = frameOf(next);
            const fits = readable(next);
            countLoad(url, !fits);
            if (!fits || (whole && nextFrame !== frame)) throw new Error('The page needs a full load.');
            styles = prepareStyles(next);
            await Promise.all([styles.loaded, loadScripts(next)]);
            if (visit !== controller) {
                styles.drop();
                return;
            }
            if (controller.signal.aborted || windowOpen()) {
                throw new Error('The page can no longer be left in place.');
            }
            scrolled.set(entry, window.DluxDom.scroller().scrollTop);
            keepPlaces(true);
            if (window.DluxTables) window.DluxTables.remember(next);
            const parts = Array.from(regionsOf(document).values());
            const nextAddresses = addressesIn(next.getElementById(PAGE_DATA));
            const samePage = url.pathname === shown.split('?')[0] && nextAddresses.part === addresses.part;
            const kept = !moved && !url.hash && samePage ? keepPlace(from) : null;
            const open = samePage ? unfolded() : [];
            putIn(next);
            styles.apply();
            frame = nextFrame;
            entry = moved || newEntry();
            if (!moved) {
                const step = window.DluxPhoneOverlays?.onEntry() ? 'replaceState' : 'pushState';
                window.history[step]({ dluxInplace: entry }, '', url.href);
            }
            shown = addressOf(url);
            chosen = null;
            addresses = nextAddresses;
            bodyMark = attributesOf(next.body);
            const place = moved ? scrolled.get(moved) || 0 : kept && kept.top;
            settle(url, place);
            window.DluxAssets.ensure(document).catch(() => {});
            document.dispatchEvent(new CustomEvent('dlux:page-content-loaded', { detail: { url: url.href, parts } }));
            // Out of reach until the scripts had filled the page in.
            if (place !== null) window.DluxDom.scroller().scrollTop = place;
            if (kept) returnTo(kept);
            if (open.length) {
                // The page's scripts start with the next task.
                window.setTimeout(() => {
                    if (shown !== addressOf(url)) return;
                    unfold(open);
                    if (place !== null && root.hasAttribute('data-dlux-inplace-place')) window.DluxDom.scroller().scrollTop = place;
                });
            }
        } catch (_error) {
            if (styles) styles.drop();
            if (visit === controller) {
                // The server has already handed over this page's notices.
                if (next && window.DluxTables) window.DluxTables.keepNotices(next);
                if (!leaving) fullLoad(url, moved);
            }
        } finally {
            window.removeEventListener('beforeunload', left);
            window.clearTimeout(timeout);
            if (visit === controller) {
                visit = null;
                root.removeAttribute('data-dlux-inplace-busy');
            }
        }
    }

    /** Replace the elements of `selector` in #mainContent by what the server sends for them now.
     *  Resolves to false, with nothing changed, when that is not certain. */
    async function redraw(selector) {
        const elements = () => Array.from(mainOf(document).querySelectorAll(selector));
        const address = shown;
        const own = elements();
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), TIMEOUT_MS);
        let styles = null;
        try {
            const next = await fetchPage(new URL(window.location.href), controller.signal, true);
            const fresh = readable(next) ? Array.from(mainOf(next).querySelectorAll(selector)) : [];
            if (!own.length || fresh.length !== own.length) return false;
            styles = prepareStyles(next);
            await Promise.all([styles.loaded, loadScripts(next)]);
            const now = elements();
            if (visit || shown !== address || now.length !== own.length || now.some((element, index) => element !== own[index])) {
                styles.drop();
                return false;
            }
            const parts = own.map((element, index) => {
                executableScripts(fresh[index]).forEach((script) => script.remove());
                stylesheets(fresh[index]).forEach((link) => link.remove());
                release(element);
                const part = document.importNode(fresh[index], true);
                element.replaceWith(part);
                return part;
            });
            styles.apply();
            renewToken(next);
            if (window.DluxTables) {
                window.DluxTables.renewTools(next, parts);
                window.DluxTables.remember(next);
            }
            window.DluxAssets.ensure(document).catch(() => {});
            document.dispatchEvent(new CustomEvent('dlux:page-part-loaded', { detail: { parts } }));
            return true;
        } catch (_error) {
            if (styles) styles.drop();
            return false;
        } finally {
            window.clearTimeout(timeout);
        }
    }

    /** Whether the click or form leads to a page that may be shown in place. */
    function leadsHere(url) {
        if (url.origin !== window.location.origin) return false;
        let path = url.pathname;
        try {
            path = decodeURIComponent(path); // As Django matches it.
        } catch (_error) {
            return false;
        }
        return (addresses.paths.includes(url.pathname) || addresses.patterns.some((pattern) => pattern.test(path)))
            && (new Map(stored(LOADS)).get(kindOf(url)) || 0) < 2;
    }

    /** Send a filter form (method="get") in place. False when it has to be sent as usual. `select` is the one
     *  whose choice sends it: it says again what the page shows if the person stays with unsaved work. */
    function submit(form, submitter, select) {
        const own = (name) => (submitter && submitter.getAttribute(`form${name}`)) || form.getAttribute(name) || '';
        if ((own('method') || 'get').toLowerCase() !== 'get' || (own('target') || '_self') !== '_self'
            || !mainOf(document).contains(form)) return false;
        const url = new URL(own('action') || window.location.href, window.location.href);
        const values = Array.from(new FormData(form, submitter || null));
        if (!leadsHere(url) || values.some(([, value]) => typeof value !== 'string')) return false;
        url.search = new URLSearchParams(values).toString();
        url.hash = '';
        if (select) chosen = select;
        go(url, null, false, form);
        return true;
    }

    window.DluxInplace = {
        refresh: (selector) => (selector ? redraw(selector) : go(new URL(window.location.href), entry, true)),
        submit,
        /** The page that is shown has another address by now, without being asked for again. */
        renamed(url) {
            window.history.replaceState(window.history.state, '', url);
            shown = addressOf(window.location);
        },
    };

    // On the window: every script of the page that wants the click has had it.
    window.addEventListener('submit', (event) => {
        if (!event.defaultPrevented && submit(event.target, event.submitter)) event.preventDefault();
    });

    window.addEventListener('click', (event) => {
        if (event.defaultPrevented || event.button !== 0
            || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        const link = event.target.closest ? event.target.closest('a[href]') : null;
        if (!link || !(link.closest(LINKS) || mainOf(document).contains(link)) || link.hasAttribute('download')
            || (link.target && link.target !== '_self')
            || link.matches('[data-bs-toggle], [data-dynamic-modal]')) return;
        const url = new URL(link.href, window.location.href);
        if (!leadsHere(url) || addressOf(url) === shown) return;
        event.preventDefault();
        go(url, null, false, link);
    });

    // A page that is loaded again is the browser's to restore.
    window.addEventListener('pagehide', () => {
        storePlaces();
        keepPlaces(false);
    });
    window.addEventListener('pageshow', () => {
        if (placesKept) keepPlaces(true);
    });

    // An anchor has already moved the page when `popstate` comes, and this event has not.
    document.addEventListener('scroll', () => {
        placeNow = window.DluxDom.scroller().scrollTop;
    }, { capture: true, passive: true });

    window.addEventListener('popstate', (event) => {
        const target = event.state && event.state.dluxInplace;
        if (addressOf(window.location) === shown) {
            // A jump inside the page, or back to it while another page was coming.
            if (visit) visit.abort();
            visit = null;
            root.removeAttribute('data-dlux-inplace-busy');
            scrolled.set(entry, placeNow);
            entry = target || newEntry();
            if (target && placesKept && scrolled.has(target)) window.DluxDom.scroller().scrollTop = scrolled.get(target);
            if (!target) window.history.replaceState({ ...event.state, dluxInplace: entry }, '');
            return;
        }
        if (target) go(new URL(window.location.href), target);
        else window.location.reload();
    });
}());
