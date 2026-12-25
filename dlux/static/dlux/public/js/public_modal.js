/* DjangoLux public modal (dlux/public/modal.html).
 *
 * Opens links marked `data-dlux-public-modal` in a native dialog: it fetches the
 * link's own page and shows that page's `data-dlux-public-modal-body` fragment.
 * The address bar follows the item (pushState), Back closes the modal, and a direct
 * visit renders the full page. Anything it cannot handle (another origin, a failed
 * request, a download, a page without the fragment) falls back to plain navigation.
 *
 * The item page includes dlux/public/modal.html too. After a reload with the modal
 * open, the browser takes the list's history entry for part of the item page and
 * only fires popstate on Back, so the item page has to load the list itself.
 *
 * It runs under `script-src 'self'; style-src 'self'`: no globals, no eval, no
 * inline style. Fetched markup is stripped of scripts, inline styles and event
 * handlers before it is shown. Forms inside the modal submit as full pages.
 */
(function () {
    'use strict';

    const dialog = document.querySelector('[data-dlux-public-modal-dialog]');
    if (
        !dialog || typeof dialog.showModal !== 'function' || typeof window.fetch !== 'function'
        || typeof window.DOMParser !== 'function' || !window.history || typeof history.pushState !== 'function'
    ) {
        return;
    }

    const heading = dialog.querySelector('[data-dlux-public-modal-heading]');
    const content = dialog.querySelector('[data-dlux-public-modal-content]');
    const loadingTemplate = dialog.querySelector('template[data-dlux-public-modal-loading]');
    const STATE_KEY = 'dluxPublicModal';
    const TOP_KEY = 'dluxPublicModalTop';
    const ID_PREFIX = 'dlux-public-modal-';
    const TRIES = 3;
    const RETRY_AFTER_MS = 300;
    const DROPPED = 'script, style, link, meta, base, noscript, template, embed, animate, set';
    const URL_ATTRIBUTES = new Set(['href', 'src', 'action', 'formaction', 'xlink:href', 'srcdoc']);
    const ID_REFERENCES = [
        'for', 'form', 'list', 'headers', 'popovertarget', 'commandfor', 'aria-labelledby', 'aria-describedby',
        'aria-controls', 'aria-details', 'aria-errormessage', 'aria-owns', 'aria-flowto', 'aria-activedescendant',
    ];
    // A form control named `attributes` hides the form's own property.
    const attributesOf = Object.getOwnPropertyDescriptor(Element.prototype, 'attributes').get;

    let opener = null;
    let openedAt = 0;
    let depth = 0;
    let controller = null;
    let pageTitle = null;
    let pressedOutside = false;
    let leaving = false;
    let byKeyboard = false;

    const withoutHash = (href) => href.split('#')[0];
    let pageUrl = withoutHash(location.href);
    // Reloaded while an item was loading: this is still the page, not the item.
    if (history.state && history.state[STATE_KEY] && history.state.page === pageUrl
        && withoutHash(history.state[STATE_KEY]) !== pageUrl) {
        history.replaceState(null, '', location.href);
    }
    // Set when this page was loaded on an entry the modal had pushed over another page.
    const loadedState = history.state && history.state[STATE_KEY] ? history.state : null;
    // Entries the modal had pushed below this page. A state's depth counts from the first page.
    const below = loadedState ? Number(loadedState.depth) || 0 : 0;
    let pageTop = 0;

    // Loaded again by Back from a reloaded item: return to where the visitor was.
    if (history.state && typeof history.state[TOP_KEY] === 'number') {
        const { [TOP_KEY]: top, ...rest } = history.state;
        history.replaceState(Object.keys(rest).length ? rest : null, '', location.href);
        // Safari may restore the item's own place after this.
        history.scrollRestoration = 'manual';
        const scroll = () => requestAnimationFrame(() => {
            window.scrollTo({ top, behavior: 'instant' });
            history.scrollRestoration = 'auto';
        });
        if (document.readyState === 'complete') {
            scroll();
        } else {
            window.addEventListener('load', scroll, { once: true });
        }
    }

    function sameOrigin(url) {
        return url.origin === location.origin;
    }

    function plainClick(event) {
        return !event.defaultPrevented && event.button === 0
            && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
    }

    /** Safari on a phone draws the focus outline after a tap too, wanted only on a field. */
    function moveFocus(element) {
        const usual = byKeyboard || element.matches('input, select, textarea');
        element.focus(usual ? { preventScroll: true } : { preventScroll: true, focusVisible: false });
    }

    /** The link that opened the item, or the button of the closed menu it stands in. */
    function returnFocus(link) {
        moveFocus(link);
        for (let box = link; box && document.activeElement !== link; box = box.parentElement) {
            const id = box.getAttribute('id');
            const button = id && document.querySelector(`[aria-controls="${CSS.escape(id)}"]`);
            if (button) {
                moveFocus(button);
                return;
            }
        }
    }

    /** The page behind may use the same ids (a filter form, the item's own page), and a
     *  label would then act on it. Only those ids are renamed, with their references. */
    function renameTakenIds(node) {
        const inUrl = /url\(\s*(["']?)#([^"')\s]+)\1\s*\)/g;
        const taken = new Set(Array.from(document.querySelectorAll('[id]'))
            .filter((element) => !content.contains(element)).map((element) => element.getAttribute('id')));
        const elements = [node, ...node.querySelectorAll('*')];
        const renamed = new Map();
        elements.forEach((element) => {
            const id = element.getAttribute('id');
            if (id && taken.has(id)) {
                renamed.set(id, ID_PREFIX + id);
                element.setAttribute('id', ID_PREFIX + id);
            }
        });
        if (!renamed.size) {
            return;
        }
        elements.forEach((element) => {
            ID_REFERENCES.forEach((name) => {
                const value = element.getAttribute(name);
                if (value) {
                    element.setAttribute(name, value.split(/\s+/).map((id) => renamed.get(id) || id).join(' '));
                }
            });
            ['href', 'xlink:href'].forEach((name) => {
                const value = element.getAttribute(name);
                if (value && value.startsWith('#') && renamed.has(value.slice(1))) {
                    element.setAttribute(name, `#${renamed.get(value.slice(1))}`);
                }
            });
            Array.from(attributesOf.call(element)).filter((attribute) => attribute.value.includes('url(')).forEach((attribute) => {
                element.setAttribute(attribute.name, attribute.value.replace(
                    inUrl, (whole, _quote, id) => (renamed.has(id) ? `url(#${renamed.get(id)})` : whole),
                ));
            });
        });
    }

    /** Radios outside a form, <details> and image maps are grouped by name across the whole page. */
    function renameGroups(node) {
        node.querySelectorAll('map[name], details[name], input[type="radio"][name]').forEach((element) => {
            if (!element.form) {
                element.setAttribute('name', ID_PREFIX + element.getAttribute('name'));
            }
        });
        node.querySelectorAll('[usemap^="#"]').forEach((element) => {
            element.setAttribute('usemap', `#${ID_PREFIX}${element.getAttribute('usemap').slice(1)}`);
        });
    }

    // Cleans inside the parsed document, which has no policy, before importing:
    // an inline style attribute imported into this page is checked at once.
    function clean(source) {
        const node = source;
        // Policies usually block <object>; what a visitor sees is the link inside it.
        node.querySelectorAll('object').forEach((element) => element.replaceWith(...element.childNodes));
        node.querySelectorAll(DROPPED).forEach((element) => element.remove());
        [node, ...node.querySelectorAll('*')].forEach((element) => {
            Array.from(attributesOf.call(element)).forEach((attribute) => {
                const name = attribute.name.toLowerCase();
                const value = attribute.value.replace(/[\u0000- ]/g, '').toLowerCase();
                if (
                    name.startsWith('on') || name === 'style'
                    || (URL_ATTRIBUTES.has(name) && (name === 'srcdoc' || value.startsWith('javascript:')))
                ) {
                    Element.prototype.removeAttribute.call(element, attribute.name);
                }
            });
        });
        node.removeAttribute('data-dlux-public-modal-body');
        renameTakenIds(node);
        renameGroups(node);
        return document.importNode(node, true);
    }

    /** Take the title out of the fragment on screen: only there does a line break read as a space. */
    function takeTitle(fragment) {
        const marked = fragment.querySelector('[data-dlux-public-modal-title]') || fragment.querySelector('h1');
        if (!marked) {
            return '';
        }
        const text = marked.innerText.replace(/\s+/g, ' ').trim();
        marked.remove();
        return text;
    }

    function showLoading() {
        content.setAttribute('aria-busy', 'true');
        heading.textContent = heading.dataset.dluxPublicModalLoadingLabel || '';
        content.replaceChildren(loadingTemplate ? loadingTemplate.content.cloneNode(true) : '');
        // Not the close button, which a second Enter would press. The focus moves on to the
        // heading with the item's title, so the title is announced.
        moveFocus(content);
    }

    /** Scroll the content to the element a #hash names, or to its top. */
    function scrollToHash(hash) {
        let id = hash.slice(1);
        try {
            id = decodeURIComponent(id);
        } catch (_error) {
            // Not an encoded address: use it as written.
        }
        const target = id
            ? content.querySelector(`#${CSS.escape(id)}`) || content.querySelector(`#${CSS.escape(ID_PREFIX + id)}`)
                || content.querySelector(`a[name="${CSS.escape(id)}"]`)
            : null;
        for (let box = target && target.parentElement; box && content.contains(box); box = box.parentElement) {
            if (box.localName === 'details') {
                box.open = true;
            }
        }
        content.scrollTop = target
            ? content.scrollTop + target.getBoundingClientRect().top - content.getBoundingClientRect().top
            : 0;
        return target;
    }

    function stateFor(href) {
        return { [STATE_KEY]: href, depth: below + depth, page: pageUrl, top: pageTop };
    }

    /** Open `href` as a page. The modal's own entry goes first, so that Back from there
     *  finds the page as it was, and a download leaves nothing open. */
    function leave(href) {
        window.addEventListener('popstate', () => {
            leaving = true;
            location.assign(href);
        }, { once: true });
        history.back();
    }

    /** The item's page, without `text` when the response is not one the modal can show. */
    async function fetchPage(href, signal) {
        const response = await fetch(href, {
            credentials: 'same-origin',
            headers: { Accept: 'text/html' },
            signal,
        });
        const type = response.headers.get('Content-Type') || '';
        const download = /^\s*attachment/i.test(response.headers.get('Content-Disposition') || '');
        const url = response.redirected ? response.url : href;
        const usable = response.ok && !download && type.includes('text/html') && sameOrigin(new URL(url));
        return { url, text: usable ? await response.text() : null };
    }

    /** Safari drops a running request as soon as the visitor reloads or leaves the page, well
     *  before the page hears of it. A broken connection is a failure only after a few tries. */
    async function fetchPagePatiently(href, signal) {
        for (let tries = 1; ; tries += 1) {
            try {
                return await fetchPage(href, signal);
            } catch (error) {
                if (signal.aborted || tries === TRIES) {
                    throw error;
                }
            }
            await new Promise((resolve) => { setTimeout(resolve, RETRY_AFTER_MS); });
        }
    }

    async function show(href, push) {
        if (controller) {
            controller.abort();
        }
        controller = new AbortController();
        const { signal } = controller;
        if (!dialog.open) {
            if (pageTitle === null) {
                pageTitle = document.title;
            }
            pageTop = window.scrollY;
            if (push) {
                // The page may have changed its own address since it loaded.
                pageUrl = withoutHash(location.href);
            }
            dialog.showModal();
            document.documentElement.classList.add('dlux-public-modal-open');
        }
        showLoading();
        // The entry exists from the start, so Back closes a modal that is still loading.
        if (push) {
            if (leaving) {
                // The page of an earlier link is still on its way: the last click wins.
                window.stop();
                leaving = false;
            }
            depth += 1;
            history.pushState(stateFor(href), '', location.href);
        }

        let fragment;
        let finalUrl = href;
        let documentTitle;
        try {
            const page = await fetchPagePatiently(href, signal);
            if (page.text === null) {
                throw new Error('unusable response');
            }
            finalUrl = page.url;
            const doc = new DOMParser().parseFromString(page.text, 'text/html');
            const source = doc.querySelector('[data-dlux-public-modal-body]');
            if (!source || !doc.querySelector('[data-dlux-public-modal-dialog]')) {
                throw new Error('not a modal page');
            }
            fragment = clean(source);
            documentTitle = (doc.title || '').trim();
        } catch (_error) {
            // Leaving stops a request too; that is not a failure to act on.
            if (!signal.aborted && !leaving) {
                leave(href);
            }
            return;
        }
        if (signal.aborted) {
            return;
        }

        history.replaceState(stateFor(finalUrl), '', finalUrl);
        content.replaceChildren(fragment);
        heading.textContent = takeTitle(fragment) || documentTitle;
        scrollToHash(new URL(finalUrl).hash || new URL(href).hash);
        content.removeAttribute('aria-busy');
        if (documentTitle) {
            document.title = documentTitle;
        }
        moveFocus(heading);
    }

    function close() {
        if (controller) {
            controller.abort();
            controller = null;
        }
        if (dialog.open) {
            dialog.close();
            tidy();
        }
    }

    /** Put the page back after the dialog closed. The close event, the only sign of Escape,
     *  can come a frame late: by then this is done, or the dialog shows the next item. */
    function tidy() {
        if (dialog.open || pageTitle === null) {
            return;
        }
        if (controller) {
            controller.abort();
            controller = null;
        }
        // First, because an element named `documentElement` hides the document's own.
        content.replaceChildren();
        content.removeAttribute('aria-busy');
        document.documentElement.classList.remove('dlux-public-modal-open');
        heading.textContent = '';
        document.title = pageTitle;
        pageTitle = null;
        const target = opener;
        opener = null;
        const left = window.scrollX;
        const top = window.scrollY;
        const putBack = () => {
            if (dialog.open) {
                return;
            }
            window.scrollTo({ left, top, behavior: 'instant' });
            if (target && target.isConnected) {
                returnFocus(target);
            }
        };
        putBack();
        // Back to an address with a #hash, the browser jumps there and drops the focus.
        const putBackLater = () => requestAnimationFrame(putBack);
        if (depth > 0) {
            const steps = depth;
            depth = 0;
            window.addEventListener('popstate', putBackLater, { once: true });
            goBack(steps);
        } else {
            putBackLater();
        }
    }

    /** Go back over the modal's entries. A frame in the item adds entries of its own, which
     *  history.go() would count; the Navigation API lists only this page's. */
    function goBack(steps) {
        const { navigation } = window;
        const entry = navigation && navigation.currentEntry
            ? navigation.entries()[navigation.currentEntry.index - steps] : null;
        if (!entry) {
            history.go(-steps);
            return;
        }
        const { committed, finished } = navigation.traverseTo(entry.key);
        committed.catch(() => {});
        finished.catch(() => {});
    }

    dialog.addEventListener('close', tidy);

    document.addEventListener('keydown', () => { byKeyboard = true; }, true);
    document.addEventListener('pointerdown', () => { byKeyboard = false; }, true);

    document.addEventListener('click', (event) => {
        const link = plainClick(event) && event.target instanceof Element
            ? event.target.closest('a[data-dlux-public-modal][href]') : null;
        if (!(link instanceof HTMLAnchorElement) || link.hasAttribute('download') || (link.target && link.target !== '_self')) {
            return;
        }
        const url = new URL(link.href, location.href);
        if (!sameOrigin(url) || (url.hash && url.pathname === location.pathname && url.search === location.search)) {
            return;
        }
        event.preventDefault();
        openedAt = event.timeStamp;
        if (!dialog.open) {
            opener = link;
        }
        show(url.href, true);
    });

    function onBackdrop(event) {
        const box = dialog.getBoundingClientRect();
        return event.target === dialog && (event.clientX < box.left || event.clientX > box.right
            || event.clientY < box.top || event.clientY > box.bottom);
    }

    // A text selection dragged out of the dialog also ends in a click on the backdrop.
    dialog.addEventListener('mousedown', (event) => {
        pressedOutside = onBackdrop(event);
    });

    // The second click of a double-click on the link lands in the modal, or on its backdrop.
    dialog.addEventListener('click', (event) => {
        if (event.detail > 1 && event.timeStamp - openedAt < 600) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    }, true);

    dialog.addEventListener('click', (event) => {
        if (event.target.closest('[data-dlux-public-modal-close]')) {
            close();
            return;
        }
        // A #hash link would add a history entry that the browser takes for the page behind.
        // Read as attributes: a link in a drawing has no link properties.
        const link = plainClick(event) ? event.target.closest('a, area') : null;
        const address = link && (link.getAttribute('href') || link.getAttribute('xlink:href'));
        const url = address && address.includes('#') && (link.getAttribute('target') || '_self') === '_self'
            ? new URL(address, location.href) : null;
        if (url && withoutHash(url.href) === withoutHash(location.href)) {
            event.preventDefault();
            const target = scrollToHash(url.hash);
            if (target) {
                moveFocus(target);
                // Not for a field or a link, which this would take out of the Tab order.
                if (document.activeElement !== target && !target.hasAttribute('tabindex')) {
                    target.setAttribute('tabindex', '-1');
                    moveFocus(target);
                }
            }
            return;
        }
        if (pressedOutside && event.detail < 2 && onBackdrop(event)) {
            close();
        }
    });

    window.addEventListener('popstate', (event) => {
        leaving = false;
        const elsewhere = withoutHash(location.href) !== pageUrl;
        // A #hash entry of an item page: a reload there must still find what lies below.
        if (loadedState && !event.state && location.hash && !elsewhere) {
            history.replaceState(loadedState, '', location.href);
        }
        const state = event.state && event.state[STATE_KEY] ? event.state : null;
        const ownEntry = state && (!loadedState || (state.page === pageUrl && state.depth > below));
        if (loadedState && !ownEntry && elsewhere) {
            if (!state && typeof loadedState.top === 'number' && (!event.state || typeof event.state === 'object')) {
                history.replaceState({ ...event.state, [TOP_KEY]: loadedState.top }, '', location.href);
            }
            // The item still loading must not touch the entry of the page that comes now.
            if (controller) {
                controller.abort();
            }
            depth = 0;
            location.reload();
            return;
        }
        if (ownEntry) {
            depth = Math.max(1, (Number(state.depth) || 1) - below);
            show(state[STATE_KEY], false);
            return;
        }
        if (dialog.open) {
            depth = 0;
            close();
        }
    });

    // The browser may bring this page back as it was left, in the middle of loading an item.
    window.addEventListener('pageshow', (event) => {
        leaving = false;
        if (!event.persisted || !dialog.open || !content.hasAttribute('aria-busy')) {
            return;
        }
        const state = history.state;
        if (state && state[STATE_KEY]) {
            show(state[STATE_KEY], false);
        } else {
            depth = 0;
            close();
        }
    });
}());
