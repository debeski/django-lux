/* DjangoLux public modal (dlux/public/modal.html).
 *
 * Opens links marked `data-dlux-public-modal` in a native dialog: it fetches the
 * link's own page and shows that page's `data-dlux-public-modal-body` fragment.
 * The address bar follows the item (pushState), Back closes the modal, and a direct
 * visit renders the full page. Anything it cannot handle (another origin, a failed
 * request, a page without the fragment) falls back to plain navigation.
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
    const DROPPED = 'script, style, link, meta, base, noscript, template, object, embed';
    const URL_ATTRIBUTES = new Set(['href', 'src', 'action', 'formaction', 'xlink:href', 'srcdoc']);
    const FOCUSABLE = 'a[href], area[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), '
        + 'select:not([disabled]), textarea:not([disabled]), iframe, [tabindex]:not([tabindex="-1"]), '
        + '[contenteditable="true"]';

    let opener = null;
    let depth = 0;
    let controller = null;
    let pageTitle = null;

    if (history.state && history.state[STATE_KEY]) {
        history.replaceState(null, '', location.href);
    }

    function sameOrigin(url) {
        return url.origin === location.origin;
    }

    // Cleans inside the parsed document, which has no policy, before importing:
    // an inline style attribute imported into this page is checked at once.
    function clean(source) {
        const node = source;
        node.querySelectorAll(DROPPED).forEach((element) => element.remove());
        [node, ...node.querySelectorAll('*')].forEach((element) => {
            Array.from(element.attributes).forEach((attribute) => {
                const name = attribute.name.toLowerCase();
                const value = attribute.value.replace(/[\u0000- ]/g, '').toLowerCase();
                if (
                    name.startsWith('on') || name === 'style'
                    || (URL_ATTRIBUTES.has(name) && (name === 'srcdoc' || value.startsWith('javascript:')))
                ) {
                    element.removeAttribute(attribute.name);
                }
            });
        });
        node.removeAttribute('data-dlux-public-modal-body');
        return document.importNode(node, true);
    }

    function titleFrom(fragment, doc) {
        const marked = fragment.querySelector('[data-dlux-public-modal-title]') || fragment.querySelector('h1');
        if (marked) {
            const text = marked.textContent.trim();
            marked.remove();
            if (text) {
                return text;
            }
        }
        return (doc.title || '').trim();
    }

    function showLoading() {
        dialog.setAttribute('aria-busy', 'true');
        heading.textContent = '';
        content.replaceChildren(loadingTemplate ? loadingTemplate.content.cloneNode(true) : document.createTextNode(''));
    }

    async function show(href, push) {
        if (controller) {
            controller.abort();
        }
        controller = new AbortController();
        const { signal } = controller;
        if (!dialog.open) {
            pageTitle = document.title;
            dialog.showModal();
            document.documentElement.classList.add('dlux-public-modal-open');
        }
        showLoading();

        let fragment;
        let title;
        let finalUrl = href;
        let documentTitle;
        try {
            const response = await fetch(href, {
                credentials: 'same-origin',
                headers: { Accept: 'text/html' },
                signal,
            });
            const type = response.headers.get('Content-Type') || '';
            if (response.redirected) {
                finalUrl = response.url;
            }
            if (!response.ok || !type.includes('text/html') || !sameOrigin(new URL(finalUrl))) {
                throw new Error('unusable response');
            }
            const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
            const source = doc.querySelector('[data-dlux-public-modal-body]');
            if (!source) {
                throw new Error('no modal fragment');
            }
            fragment = clean(source);
            title = titleFrom(fragment, doc);
            documentTitle = (doc.title || '').trim();
        } catch (error) {
            if (signal.aborted) {
                return;
            }
            window.location.assign(href);
            return;
        }
        if (signal.aborted) {
            return;
        }

        if (push) {
            depth += 1;
            history.pushState({ [STATE_KEY]: finalUrl, depth }, '', finalUrl);
        }
        heading.textContent = title;
        content.replaceChildren(fragment);
        content.scrollTop = 0;
        dialog.removeAttribute('aria-busy');
        if (documentTitle) {
            document.title = documentTitle;
        }
        heading.focus();
    }

    function close() {
        if (controller) {
            controller.abort();
            controller = null;
        }
        if (dialog.open) {
            dialog.close();
        }
    }

    dialog.addEventListener('close', () => {
        if (controller) {
            controller.abort();
            controller = null;
        }
        document.documentElement.classList.remove('dlux-public-modal-open');
        dialog.removeAttribute('aria-busy');
        content.replaceChildren();
        heading.textContent = '';
        if (pageTitle !== null) {
            document.title = pageTitle;
            pageTitle = null;
        }
        if (depth > 0) {
            const steps = depth;
            depth = 0;
            history.go(-steps);
        }
        const target = opener;
        opener = null;
        if (target && target.isConnected) {
            target.focus();
        }
    });

    document.addEventListener('click', (event) => {
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
            return;
        }
        const link = event.target instanceof Element ? event.target.closest('a[data-dlux-public-modal][href]') : null;
        if (!link || link.hasAttribute('download') || (link.target && link.target !== '_self')) {
            return;
        }
        const url = new URL(link.href, location.href);
        if (!sameOrigin(url) || (url.hash && url.pathname === location.pathname && url.search === location.search)) {
            return;
        }
        event.preventDefault();
        if (!dialog.open) {
            opener = link;
        }
        show(url.href, true);
    });

    dialog.addEventListener('click', (event) => {
        if (event.target.closest('[data-dlux-public-modal-close]')) {
            close();
            return;
        }
        if (event.target !== dialog) {
            return;
        }
        const box = dialog.getBoundingClientRect();
        const inside = event.clientX >= box.left && event.clientX <= box.right
            && event.clientY >= box.top && event.clientY <= box.bottom;
        if (!inside) {
            close();
        }
    });

    dialog.addEventListener('keydown', (event) => {
        if (event.key !== 'Tab') {
            return;
        }
        const focusable = Array.from(dialog.querySelectorAll(FOCUSABLE))
            .filter((element) => element.getClientRects().length > 0);
        if (!focusable.length) {
            event.preventDefault();
            return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        const active = document.activeElement;
        if (event.shiftKey && (active === first || active === heading || !dialog.contains(active))) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && (active === last || !dialog.contains(active))) {
            event.preventDefault();
            first.focus();
        }
    });

    window.addEventListener('popstate', (event) => {
        const state = event.state;
        if (state && state[STATE_KEY]) {
            depth = Number(state.depth) || 1;
            show(state[STATE_KEY], false);
            return;
        }
        if (dialog.open) {
            depth = 0;
            close();
        }
    });
}());
