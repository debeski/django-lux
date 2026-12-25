/* Links in the public header (the `nav` block of dlux/public_base.html).
 *
 * They stand in a row while they fit on one line beside the site's name, and go
 * behind a menu button when they do not. The project names the links and the
 * administrator names the site, so this is measured: no fixed width can decide it.
 * It measures again when the room, the name or a link changes and after fonts load.
 *
 * The file loads before the header. The browser calls it at `<dlux-public-nav-end>`,
 * the element behind the links, while it still reads the page: the header is right
 * the first time it is painted, however late the file or the rest of the page is.
 *
 * It runs under `script-src 'self'; style-src 'self'`: no globals, no inline style.
 */
(function () {
    'use strict';

    const END = 'dlux-public-nav-end';

    function start(nav) {
        const header = nav.closest('header');
        const toggle = nav.querySelector('[data-dlux-public-nav-toggle]');
        const links = nav.querySelector('[data-dlux-public-nav-links]');
        let queued = false;

        const isOpen = () => header.classList.contains('is-open');

        function setOpen(open) {
            if (open === isOpen()) {
                return;
            }
            header.classList.toggle('is-open', open);
            toggle.setAttribute('aria-expanded', String(open));
            toggle.firstElementChild.className = open ? 'bi bi-x-lg' : 'bi bi-list';
        }

        function fit() {
            const focused = document.activeElement;
            header.classList.remove('is-collapsed');
            const collapsed = links.getBoundingClientRect().width > nav.getBoundingClientRect().width + 0.5;
            header.classList.toggle('is-collapsed', collapsed);
            toggle.hidden = !collapsed;
            if (!collapsed) {
                setOpen(false);
            }
            // Zooming in or out hides the link or the button that has the focus.
            if (collapsed && !isOpen() && links.contains(focused)) {
                toggle.focus({ preventScroll: true });
            } else if (!collapsed && focused === toggle) {
                const first = links.querySelector('a[href], button');
                if (first) {
                    first.focus({ preventScroll: true });
                }
            }
        }

        function fitSoon() {
            if (!queued) {
                queued = true;
                requestAnimationFrame(() => {
                    queued = false;
                    fit();
                });
            }
        }

        toggle.addEventListener('click', () => setOpen(!isOpen()));
        // Before the page's own listeners: a dialog that one of them opens gives the
        // focus back to what has it now, and the chosen button is about to be hidden.
        links.addEventListener('click', (event) => {
            if (isOpen() && event.target.closest('a, button')) {
                const held = links.contains(document.activeElement);
                setOpen(false);
                if (held) {
                    toggle.focus({ preventScroll: true });
                }
            }
        }, true);
        // Not click, which Safari on a phone keeps from plain text. A scroll by touch ends
        // in pointercancel; letting go of the page's scrollbar is a pointerup on <html>.
        document.addEventListener('pointerup', (event) => {
            if (event.target !== document.documentElement && !toggle.contains(event.target) && !links.contains(event.target)) {
                setOpen(false);
            }
        });
        document.addEventListener('focusin', (event) => {
            if (!nav.contains(event.target)) {
                setOpen(false);
            }
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && isOpen()) {
                setOpen(false);
                toggle.focus();
            }
        });

        header.classList.add('is-measured');
        fit();
        if (typeof window.ResizeObserver === 'function') {
            const watch = new ResizeObserver(fitSoon);
            [nav.parentElement, nav.previousElementSibling, links].filter(Boolean).forEach((element) => watch.observe(element));
        } else {
            window.addEventListener('resize', fitSoon);
        }
        // The links behind the button have no size to watch.
        new MutationObserver(fitSoon).observe(links, {
            attributeFilter: ['class', 'hidden', 'style'], characterData: true, childList: true, subtree: true,
        });
        if (document.fonts) {
            document.fonts.ready.then(fitSoon);
            document.fonts.addEventListener('loadingdone', fitSoon);
        }
    }

    if (!customElements.get(END)) {
        let started = false;
        customElements.define(END, class extends HTMLElement {
            connectedCallback() {
                const nav = this.closest('header [data-dlux-public-nav]');
                if (nav && !started) {
                    started = true;
                    start(nav);
                }
            }
        });
    }
}());
