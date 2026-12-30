/* A ribbon's row of tools stays under the titlebar while the page scrolls (docs/ribbon.md, "While the
 * page scrolls"). CSS holds it there (ribbon/css/ribbon_sticky.css). This script measures how far up
 * the ribbon goes for that, and notices when it holds: then the open filters are closed until they are
 * asked for, and on a wide screen the buttons beside the title join the row.
 *
 * Nothing is read while the page scrolls: an IntersectionObserver tells when the row begins to hold. */
(function () {
    'use strict';

    if (document.body.dataset.dluxStickyRibbon !== 'on') return;

    const root = document.documentElement;
    const phone = window.matchMedia('(max-width: 767.98px)');
    const wide = window.matchMedia('(min-width: 992px)');
    const PART = 'data-dlux-ribbon-part';
    const HOLDS = 'data-dlux-ribbon-holds';
    // The line of a phone (ribbon.css).
    const LINE = '.dlux-ribbon-search, .dlux-ribbon-filters, .dlux-ribbon-more, .dlux-ribbon-main, .dlux-filter-submit';
    const CONTROLS = 'input:not([type="hidden"]), select, textarea, button, .btn';
    const PAD = 8;
    const HEADER = 48; // The header of a table under it, about.
    const held = new Map(); // ribbon -> what `measure`, `setUp` and `hold` note about it
    const measured = new WeakMap(); // The size of each ribbon, and of its buttons, that the measures go by.

    const sizeOf = (element) => `${element.offsetWidth}x${element.offsetHeight}`;
    const sizes = new ResizeObserver((entries) => entries.forEach(({ target }) => {
        const state = held.get(target);
        if (!target.isConnected) later();
        else if (state?.stuck && target.offsetWidth === state.width) {
            makeRoom(target, state);
            watch(state);
        } else if (!target.closest('.is-stuck') && !target.querySelector('.collapsing') && measured.get(target) !== sizeOf(target)) later();
    }));

    const heightOf = (element, { zoom }) => element.getBoundingClientRect().height / zoom;
    const shows = (element) => element.checkVisibility();
    const put = (element, name, value) => element.style.setProperty(name, `${value}px`);

    /** The boxes around a page outlive its ribbon, and are then as a load leaves them. */
    function unset(element, name) {
        element.style.removeProperty(name);
        if (!element.getAttribute('style')) element.removeAttribute('style');
    }

    /** The outer edges of `elements`, from the top of `ribbon`, in the units of its styles; of the first line of them if asked. */
    function edges(ribbon, elements, zoom, first) {
        const top = ribbon.getBoundingClientRect().top;
        let boxes = elements.filter(shows).map((element) => element.getBoundingClientRect()).filter((box) => box.height);
        if (!boxes.length) return null;
        if (first) {
            const [highest] = boxes.sort((one, other) => one.top - other.top);
            boxes = boxes.filter((box) => box.top < highest.bottom);
        }
        return {
            top: (Math.min(...boxes.map((box) => box.top)) - top) / zoom,
            bottom: (Math.max(...boxes.map((box) => box.bottom)) - top) / zoom,
        };
    }

    function rowOf(ribbon) {
        const row = ribbon.querySelector('form.dlux-filter > .row');
        const actions = ribbon.querySelector('.dlux-ribbon-actions');
        if (phone.matches) {
            const line = Array.from(ribbon.querySelectorAll(LINE)).filter(shows);
            return line.length ? line : Array.from(actions?.children || []); // Written by hand.
        }
        if (row) return Array.from(row.querySelectorAll(CONTROLS));
        return actions?.querySelector('.btn:not(.dlux-ribbon-more)') ? [actions] : [];
    }

    /** The blocks that a ribbon draws one under the other. */
    function blocksOf(element) {
        return Array.from(element.children).flatMap((child) => (
            child.matches('.dlux-ribbon-header-row, .dlux-ribbon-filter, form') || getComputedStyle(child).display === 'contents'
                ? blocksOf(child) : [child]));
    }

    /** What sticks: the ribbon, or the boxes around it that hold nothing else, or it would stay behind in them. */
    function holderOf(ribbon, main) {
        let holder = ribbon;
        while (holder.parentElement !== main && holder.parentElement.childElementCount === 1) holder = holder.parentElement;
        return holder;
    }

    // ── Holding and letting go ─────────────────────────────────────────────

    const openPanels = (ribbon) => Array.from(ribbon.querySelectorAll('.collapse.show'));

    function setOpen(ribbon, panel, open) {
        panel.classList.toggle('show', open);
        ribbon.querySelectorAll(`[data-bs-target="#${CSS.escape(panel.id)}"]`).forEach((button) => button.setAttribute('aria-expanded', String(open)));
    }

    function setFiltering(ribbon, open) {
        ribbon.classList.toggle('is-filtering', open);
        ribbon.querySelector('[data-dlux-ribbon-filters]')?.setAttribute('aria-expanded', String(open));
    }

    const usesFilters = (ribbon) => !!document.activeElement?.closest(`[${PART}="below"], .collapse, .form-group:not(.dlux-ribbon-search)`)
        && ribbon.contains(document.activeElement);

    function hold(ribbon, state, trial) {
        state.rest = heightOf(ribbon, state);
        state.margin = parseFloat(getComputedStyle(ribbon).marginBottom);
        state.stuck = true;
        // Somebody who fills them in goes on.
        state.closed = !trial && usesFilters(ribbon) ? null : { panels: openPanels(ribbon), filtering: ribbon.classList.contains('is-filtering') };
        if (state.closed) {
            state.closed.panels.forEach((panel) => setOpen(ribbon, panel, false));
            if (state.closed.filtering) setFiltering(ribbon, false);
            ribbon.classList.toggle('is-parked', state.closed.filtering);
        }
        // Until there is room the list has another place for a moment: the browser is not to follow it there.
        const scroller = window.DluxDom.scroller();
        scroller.style.overflowAnchor = 'none';
        ribbon.classList.add('is-stuck');
        makeRoom(ribbon, state);
        heightOf(ribbon, state);
        unset(scroller, 'overflow-anchor');
    }

    function letGo(ribbon, state, trial) {
        state.stuck = false;
        ribbon.classList.remove('is-stuck', 'is-tall', 'is-under', 'is-parked');
        if (state.closed && (trial || !usesFilters(ribbon))) {
            openPanels(ribbon).filter((panel) => !state.closed.panels.includes(panel)).forEach((panel) => setOpen(ribbon, panel, false));
            setFiltering(ribbon, state.closed.filtering);
        }
        state.closed?.panels.forEach((panel) => setOpen(ribbon, panel, true));
        state.closed = null;
    }

    /** The list stays where it is, however high the ribbon is now. */
    function makeRoom(ribbon, state) {
        ribbon.classList.remove('is-tall');
        ribbon.classList.toggle('is-tall', heightOf(ribbon, state) > state.most);
        put(ribbon, '--dlux-ribbon-room', state.rest - heightOf(ribbon, state) + state.margin);
    }

    // ── Measuring ──────────────────────────────────────────────────────────

    /** Bring the buttons beside the title into the row, as far as they fit. */
    function join(ribbon, zoom, line) {
        ribbon.classList.remove('is-joined', 'is-folded', 'is-short');
        const actions = ribbon.querySelector('.dlux-ribbon-actions');
        const row = ribbon.querySelector('form.dlux-filter > .row');
        if (phone.matches || !row || !actions || row.contains(actions) || !actions.querySelector('.btn:not(.dlux-ribbon-more)')) return;
        put(ribbon, '--dlux-ribbon-tools', line.top - ribbon.clientTop);
        put(ribbon, '--dlux-ribbon-tools-height', line.bottom - line.top);
        ribbon.style.setProperty('--dlux-ribbon-end', getComputedStyle(ribbon).paddingInlineEnd);
        const search = row.querySelector('.dlux-ribbon-search');
        const others = actions.querySelectorAll(':scope > :not(.dlux-ribbon-main, .dlux-ribbon-more)').length;
        ribbon.classList.add('is-stuck', 'is-joined');
        actions.removeAttribute(PART);
        // All of them, the main one and three dots, or the main one with its short word and a narrower search.
        for (const [folded, short, least] of [[false, false, 180], [true, false, 180], [true, true, 120]]) {
            if (folded && !actions.querySelector('.dlux-ribbon-main')) break;
            ribbon.classList.toggle('is-folded', folded && others > 0);
            ribbon.classList.toggle('is-short', short);
            put(ribbon, '--dlux-ribbon-buttons', actions.offsetWidth);
            const now = edges(ribbon, rowOf(ribbon), zoom);
            if (now.bottom - now.top < line.bottom - line.top + 4 && row.scrollWidth <= row.clientWidth + 1
                && (!search || search.offsetWidth >= least)) {
                ribbon.classList.remove('is-stuck');
                return;
            }
        }
        ribbon.classList.remove('is-stuck', 'is-joined', 'is-folded', 'is-short');
        actions.setAttribute(PART, ribbon.querySelector('.dlux-ribbon-actions-below') ? 'below' : 'above');
    }

    function measure(ribbon, main, most) {
        const zoom = window.DluxDom.zoom();
        let line = edges(ribbon, rowOf(ribbon), zoom);
        if (!line) return null;
        // A main button too long for the line of a phone stands below it.
        if (phone.matches && line.bottom - line.top + 2 * PAD > most) line = edges(ribbon, rowOf(ribbon), zoom, true);
        const holder = holderOf(ribbon, main);
        const scroller = window.DluxDom.scroller();
        const box = scroller === document.scrollingElement ? null : scroller;
        const gap = box ? parseFloat(getComputedStyle(box).paddingTop) : 0; // Sticky parts stay clear of the padding.
        const above = Math.max(0, line.top - PAD) + (ribbon.getBoundingClientRect().top - holder.getBoundingClientRect().top) / zoom;

        const heading = ribbon.querySelector('.dlux-ribbon-header-row');
        put(ribbon, '--dlux-ribbon-heading', heading ? heightOf(heading, { zoom }) : 0);
        const row = ribbon.querySelector('form.dlux-filter > .row') || heading;
        // Without filters the buttons are the row, and the title stays beside them.
        ribbon.classList.toggle('is-titled', !!row && row === heading && !!row.querySelector('.dlux-ribbon-actions') && !phone.matches);
        put(ribbon, '--dlux-ribbon-spare', row && shows(row) ? Math.max(0, edges(ribbon, [row], zoom).bottom - line.bottom) : 0);
        ribbon.querySelectorAll(`[${PART}]`).forEach((block) => block.removeAttribute(PART));
        // The filters that a button opens are shown by that button.
        const byButton = phone.matches && ribbon.querySelector('.dlux-ribbon-filters') ? '.form-group, .m-0' : '.collapse, .collapsing';
        blocksOf(ribbon).filter((block) => !block.matches(byButton)).forEach((block) => {
            const own = edges(ribbon, [block], zoom);
            const middle = own && (own.top + own.bottom) / 2;
            if (own && (middle < line.top || middle > line.bottom)) block.setAttribute(PART, middle < line.top ? 'above' : 'below');
        });
        join(ribbon, zoom, line);

        const state = { holder, above, gap, box, zoom, most: Infinity, stuck: false, width: ribbon.offsetWidth };
        hold(ribbon, state, true);
        state.bar = heightOf(ribbon, state) - Math.max(0, line.top - PAD);
        letGo(ribbon, state, true);
        return state;
    }

    /** Hear about the moment when the row begins to hold, or lets go. How much of the ribbon shows then goes by its height. */
    function watch(state) {
        const { holder, box, zoom, above, cover, look } = state;
        const whole = holder.getBoundingClientRect().height;
        if (whole === state.whole) return;
        state.whole = whole;
        state.seen?.disconnect();
        state.seen = new IntersectionObserver((entries) => look(entries.at(-1).boundingClientRect), {
            // One pixel lower than it holds: a ribbon without anything above its row is in full view otherwise.
            root: box, rootMargin: `${-cover - 1}px 0px 0px 0px`, threshold: [0, Math.max(0, (whole - above * zoom - 0.5) / whole)],
        });
        state.seen.observe(holder);
    }

    const following = ({ nextElementSibling: next }) => (next ? [next, ...following(next)] : []);

    function setUp(ribbon, state) {
        const { holder, box, zoom, above, gap, bar } = state;
        holder.setAttribute(HOLDS, '');
        put(holder, '--dlux-ribbon-above', above + gap);
        const cover = (parseFloat(getComputedStyle(holder).top) + above + gap) * zoom;
        const height = box ? box.clientHeight : root.clientHeight / zoom;
        state.most = above + height - cover / zoom - bar / 2;
        state.cover = cover;
        const edge = (box ? box.getBoundingClientRect().top : 0) + cover - above * zoom + 1;
        put(ribbon, '--dlux-ribbon-most', state.most);
        state.look = ({ height, top }) => {
            const stuck = !!height && top <= edge;
            if (stuck !== state.stuck) (stuck ? hold : letGo)(ribbon, state);
            const now = Array.from(held).filter(([, other]) => other.stuck);
            now.forEach(([other], index) => other.classList.toggle('is-under', index < now.length - 1));
            watch(state);
        };
        state.look(holder.getBoundingClientRect());
        // Beside another ribbon it speaks for what comes after it.
        const shared = Array.from(held.values()).some((other) => other.over?.includes(holder.parentElement));
        state.over = shared ? following(holder) : [holder.parentElement];
        state.over.forEach((element) => put(element, '--dlux-ribbon-over', bar - 1)); // No gap between the two for the rows to show in.
    }

    function forget(ribbon, state) {
        state.seen?.disconnect();
        if (state.stuck) letGo(ribbon, state);
        state.holder.removeAttribute(HOLDS);
        state.over?.forEach((element) => unset(element, '--dlux-ribbon-over'));
    }

    let screen = '';
    let frame = 0;
    let [width, height] = [0, 0];

    /** The keyboard of a phone may make the page lower. What is typed in stays in sight all the same. */
    function heightOfPage(answer) {
        const typing = answer || !!document.activeElement?.closest('.dlux-ribbon-header') && document.activeElement.matches('input, textarea');
        height = typing && width === root.clientWidth ? Math.max(height, root.clientHeight) : root.clientHeight;
        width = root.clientWidth;
        return height;
    }

    /** The filters somebody opened over the list. */
    const openedOver = () => Array.from(held).filter(([, state]) => state.stuck && state.closed)
        .map(([ribbon]) => ({ ribbon, panels: openPanels(ribbon), filtering: ribbon.classList.contains('is-filtering') }))
        .filter(({ panels, filtering }) => panels.length || filtering);

    function openAgain({ ribbon, panels, filtering }) {
        const state = held.get(ribbon);
        if (!state?.stuck || !state.closed) return;
        panels.forEach((panel) => setOpen(ribbon, panel, true));
        if (filtering) setFiltering(ribbon, true);
        makeRoom(ribbon, state);
        watch(state);
    }

    function later() {
        if (!frame) frame = window.requestAnimationFrame(update);
    }

    function update(event) {
        window.cancelAnimationFrame(frame);
        frame = 0;
        screen = `${root.clientWidth}x${root.clientHeight}`;
        const opened = openedOver();
        held.forEach((state, ribbon) => forget(ribbon, state));
        held.clear();
        sizes.disconnect();
        const main = document.getElementById('mainContent');
        const ribbons = main ? Array.from(main.querySelectorAll('.dlux-ribbon-header'))
            .filter((ribbon) => !ribbon.closest('.modal, .offcanvas, dialog')) : [];
        const zoom = window.DluxDom.zoom();
        const titlebar = document.querySelector('.titlebar')?.offsetHeight || 0;
        const most = heightOfPage(event?.type === 'dlux:page-content-loaded') * (wide.matches ? 0.3 : 0.35) / zoom - titlebar - HEADER;
        let line = 0;
        ribbons.forEach((ribbon) => {
            [ribbon, ribbon.querySelector('.dlux-ribbon-actions')].filter(Boolean).forEach((part) => {
                measured.set(part, sizeOf(part));
                sizes.observe(part);
            });
            const state = measure(ribbon, main, most);
            if (!state) return;
            held.set(ribbon, state);
            if (state.bar > most) return;
            setUp(ribbon, state);
            line = Math.max(line, state.bar);
        });
        opened.forEach(openAgain);
        if (line) put(root, '--dlux-ribbon-cover', line);
        else unset(root, '--dlux-ribbon-cover');
    }

    // A field of the ribbon that has gone with the page gets the focus: the page goes back to it.
    document.addEventListener('focusin', (event) => {
        const ribbon = event.target.closest?.(`[${PART}="above"]`)?.closest('.is-stuck');
        if (ribbon) window.DluxRibbonSticky.toStart(ribbon);
    });

    // Later, as the button that takes the focus is to be there still when the finger leaves it.
    document.addEventListener('focusout', (event) => {
        if (height !== root.clientHeight && event.target.closest?.('.dlux-ribbon-header')) window.setTimeout(later, 500);
    });

    window.DluxRibbonSticky = {
        /** Show `ribbon` in its place in the page. */
        toStart(ribbon) {
            const state = held.get(ribbon);
            if (!state?.stuck) return;
            const { holder, box, zoom, cover } = state;
            holder.style.position = 'static'; // Where it would be if it had not stayed.
            const start = ribbon.getBoundingClientRect().top - (box ? box.getBoundingClientRect().top : 0);
            holder.style.position = '';
            window.DluxDom.scroller().scrollTop += (start - cover) / (box ? zoom : 1) - 2 * PAD;
            state.look(holder.getBoundingClientRect());
        },
    };

    window.DluxDom.ready(update);
    window.DluxDom.onAdded('.dlux-ribbon-header', later);
    document.addEventListener('dlux:page-content-loaded', update);
    document.addEventListener('dlux:page-part-loaded', later);
    // While it opens it has no height to go by.
    ['shown.bs.collapse', 'hidden.bs.collapse'].forEach((name) => document.addEventListener(name, (event) => {
        if (event.target.closest('.dlux-ribbon-header:not(.is-stuck)')) later();
    }));
    // The bars of a phone's browser come and go without a change of these.
    window.addEventListener('resize', () => {
        if (screen !== `${root.clientWidth}x${root.clientHeight}`) later();
    });
}());
