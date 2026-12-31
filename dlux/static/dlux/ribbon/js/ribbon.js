document.addEventListener('change', function (event) {
    const target = event.target;
    if (!(target instanceof HTMLSelectElement)) {
        return;
    }

    const form = target.closest('form.dlux-ribbon[data-dlux-ribbon-autosubmit="true"]');
    if (!form) {
        return;
    }
    if (target.multiple || target.disabled || target.dataset.dluxNoAutosubmit === 'true') {
        return;
    }

    window.DluxRibbonTyped.sent(form);
    if (!window.DluxInplace || !window.DluxInplace.submit(form, null, target)) form.submit();
});

// The answer to a choice in the filters brings a new form. What was typed in the old one since it was
// sent goes on in it.
window.DluxRibbonTyped = (function () {
    let waiting = null; // The form whose answer is on its way: { form, place, address, states }.

    const forms = () => Array.from(document.querySelectorAll('form.dlux-ribbon'));
    const fieldsOf = (form) => Array.from(form.querySelectorAll('input[name]:not([type="file"]), select[name], textarea[name]'));
    const isCheck = (field) => field.type === 'checkbox' || field.type === 'radio';

    function stateOf(field) {
        if (isCheck(field)) return String(field.checked);
        return field.multiple && field.options ? JSON.stringify(Array.from(field.selectedOptions, (option) => option.value)) : field.value;
    }

    function sent(form) {
        const { pathname } = new URL(form.getAttribute('action') || window.location.href, window.location.href);
        waiting = {
            form,
            place: forms().indexOf(form),
            address: `${pathname}?${new URLSearchParams(new FormData(form))}`,
            states: new Map(fieldsOf(form).map((field) => [field, stateOf(field)])),
        };
    }

    function carryOver({ form: old, place, address, states }) {
        const form = forms()[place];
        if (!form || address !== window.location.pathname + window.location.search) return;
        const like = (field, all) => all.filter((other) => other.name === field.name && other.type === field.type
            && (!isCheck(field) || other.value === field.value));
        const [before, now] = [fieldsOf(old), fieldsOf(form)];
        before.filter((field) => stateOf(field) !== states.get(field)).forEach((field) => {
            const twin = like(field, now)[like(field, before).indexOf(field)];
            if (!twin) return;
            if (isCheck(field)) twin.checked = field.checked;
            else if (field.multiple && field.options) {
                const chosen = Array.from(field.selectedOptions, (option) => option.value);
                Array.from(twin.options).forEach((option) => { option.selected = chosen.includes(option.value); });
            } else twin.value = field.value;
        });
    }

    document.addEventListener('dlux:page-content-loaded', () => {
        if (waiting) carryOver(waiting);
        waiting = null;
    });
    document.addEventListener('dlux:page-stays', () => { waiting = null; });
    return { sent };
})();

// The advanced panel remembers whether it was left open, per list page, so
// paginating or re-applying a filter does not collapse it again.
(function () {
    const STORAGE_PREFIX = 'dluxRibbonAdvanced:';

    function storageKey(panel) {
        return `${STORAGE_PREFIX}${window.location.pathname}#${panel.id}`;
    }

    function read(key) {
        try {
            return localStorage.getItem(key);
        } catch (_error) {
            return null;
        }
    }

    function write(key, value) {
        try {
            localStorage.setItem(key, value);
        } catch (_error) {
            // Private-browsing quota failures must not break the ribbon.
        }
    }

    function syncToggles(panel, expanded) {
        const selector = `[data-bs-toggle="collapse"][data-bs-target="#${CSS.escape(panel.id)}"]`;
        document.querySelectorAll(selector).forEach(function (toggle) {
            toggle.setAttribute('aria-expanded', expanded ? 'true' : 'false');
        });
    }

    function init() {
        const panels = new Set();
        document.querySelectorAll('button.dlux-ribbon-toggle[data-bs-target]').forEach(function (toggle) {
            const panel = document.querySelector(toggle.getAttribute('data-bs-target'));
            if (panel && panel.id && !panel.dataset.dluxRibbonBound) {
                panel.dataset.dluxRibbonBound = 'true';
                panels.add(panel);
            }
        });

        panels.forEach(function (panel) {
            // A server-rendered `show` means an advanced field is actually
            // filtering; that outranks a stored "collapsed", which would
            // otherwise hide a filter that is in effect. The stored preference
            // is left untouched so it still applies once the filter is cleared.
            if (!panel.classList.contains('show') && read(storageKey(panel)) === 'true') {
                panel.classList.add('show');
                syncToggles(panel, true);
            }

            panel.addEventListener('shown.bs.collapse', function () {
                write(storageKey(panel), 'true');
                syncToggles(panel, true);
            });
            panel.addEventListener('hidden.bs.collapse', function () {
                write(storageKey(panel), 'false');
                syncToggles(panel, false);
            });
        });
    }

    // A page switched in place (base/js/inplace.js) brings its own ribbon.
    document.addEventListener('dlux:page-content-loaded', init);
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();

// "Words / Exact text" beside the search field (docs/search.md). The form always says which of the two it is.
(function () {
    const KEY = 'dlux_match';
    const FOCUS = 'dluxSearchMatchFocus';
    let takeBack = null; // Undoes the choice that was sent last, until its page is there.

    function say(button) {
        const match = button.dataset.dluxMatch;
        button.querySelectorAll('[data-match]').forEach(function (part) {
            part.hidden = part.dataset.match !== match;
            if (!part.hidden) button.setAttribute('aria-label', part.dataset.name);
        });
        button.form?.querySelectorAll(`input[type="hidden"][name="${KEY}"]`).forEach(function (input) {
            input.value = match;
        });
    }

    /** The choice is remembered for somebody signed in. */
    function keep(match, from) {
        if (!('dluxMatchKeep' in from.dataset)) return;
        window.updatePreferences?.({ search_match: match }, { keepalive: true });
        document.dispatchEvent(new CustomEvent('dlux:search-match', { detail: { match, from } }));
    }

    function take(button, match) {
        button.dataset.dluxMatch = match;
        say(button);
        if (!searches(button)) rename(match);
    }

    function choose(button, match) {
        take(button, match);
        keep(match, button);
    }

    function send(button, byKey, before) {
        const form = button.form;
        window.DluxRibbonTyped.sent(form);
        takeBack = () => choose(button, before);
        // A page that loads anew would begin at its top for somebody with a keyboard.
        if (byKey) store((storage) => storage.setItem(FOCUS, window.location.pathname + '#' + button.id));
        if (!window.DluxInplace || !window.DluxInplace.submit(form)) form.requestSubmit();
    }

    function store(use) {
        try {
            return use(window.sessionStorage);
        } catch (_error) {
            return null;
        }
    }

    function giveFocusBack() {
        const place = store((storage) => storage.getItem(FOCUS));
        store((storage) => storage.removeItem(FOCUS));
        const [path, id] = (place || '').split('#');
        if (id && path === window.location.pathname && document.activeElement === document.body) {
            document.getElementById(id)?.focus({ preventScroll: true });
        }
    }

    /** Is there a text in the box, or was the list searched for one? */
    function searches(button) {
        const field = button.closest('.dlux-search-field')?.querySelector('input:not([type="hidden"])');
        return !!(field?.value.trim() || field?.defaultValue.trim());
    }

    /** Without a search the rows are the same. Only the address and the links of the page say the new choice. */
    function rename(match) {
        const said = (address) => {
            const url = new URL(address, window.location.href);
            if (url.origin !== window.location.origin || !url.searchParams.has(KEY)) return null;
            url.searchParams.set(KEY, match);
            return url;
        };
        const here = said(window.location.href);
        if (here && window.DluxInplace) window.DluxInplace.renamed(here);
        else if (here) window.history.replaceState(window.history.state, '', here);
        document.querySelectorAll(`a[href*="${KEY}="]:not([data-dlux-match-link])`).forEach(function (link) {
            const url = said(link.href);
            if (url && (url.pathname === window.location.pathname || link.closest('.dlux-ribbon-header, .dlux-table-shell'))) {
                link.setAttribute('href', url.pathname + url.search + url.hash);
            }
        });
    }

    document.addEventListener('click', function (event) {
        const link = event.target.closest?.('a[data-dlux-match-link]');
        if (link) keep(link.dataset.dluxMatchLink, link);
        const button = event.target.closest?.('[data-dlux-match]');
        if (!button || !button.form) return;
        const before = button.dataset.dluxMatch;
        choose(button, before === 'exact' ? 'words' : 'exact');
        if (searches(button)) send(button, !event.detail, before);
    });

    // The field keeps the focus: on a phone the button is there only while it has it, or a text.
    document.addEventListener('mousedown', function (event) {
        if (event.target.closest('[data-dlux-match]') && document.activeElement?.closest('.dlux-search-field')) event.preventDefault();
    });

    document.addEventListener('dlux:page-stays', function () {
        takeBack?.();
        takeBack = null;
    });

    // The choice made in the search at the top of the page. What this page was searched with stays as it is.
    document.addEventListener('dlux:search-match', function (event) {
        document.querySelectorAll('[data-dlux-match]').forEach(function (button) {
            if (button !== event.detail.from && !searches(button)) take(button, event.detail.match);
        });
    });

    document.addEventListener('dlux:page-content-loaded', function () {
        store((storage) => storage.removeItem(FOCUS));
        takeBack = null;
    });
    // Going back, a browser may put an older value into the form than the button shows.
    window.addEventListener('pageshow', function () {
        document.querySelectorAll('[data-dlux-match]').forEach(say);
        giveFocusBack();
    });
})();

// On a phone: the other filters behind Filters, the other buttons behind the three dots. The menu
// names what the buttons of the page are and clicks them, so a button works as it does anywhere.
(function () {
    const MORE = '[data-dlux-ribbon-more]';
    const OTHERS = `:scope > :is(.btn:not(.dlux-ribbon-main, ${MORE}), [data-dlux-downloads])`;
    let menu = null;

    function closeMenu(refocus) {
        if (!menu) return;
        const opener = menu.opener;
        const { element, overlay } = menu;
        menu = null;
        element.remove();
        overlay?.remove();
        opener.setAttribute('aria-expanded', 'false');
        if (refocus) opener.focus();
    }

    function nameOf(button) {
        // What it shows is the name of its table only.
        if ('personalColumnsLaunch' in button.dataset && button.hasAttribute('aria-label')) return button.getAttribute('aria-label');
        const long = button.querySelector('.dlux-long-word, .dlux-downloads__label');
        return (long || button).textContent.trim() || button.getAttribute('aria-label') || button.title || '';
    }

    /** The buttons that the menu names, with the files of Download in its place. `table` says whose they are. */
    function others(actions) {
        const found = Array.from(actions.querySelectorAll(OTHERS));
        const several = found.filter((tool) => 'dluxDownloads' in tool.dataset).length > 1;
        return found.flatMap((tool) => {
            if (!('dluxDownloads' in tool.dataset)) return [{ button: tool }];
            const table = several ? tool.querySelector('.dlux-downloads__name').textContent : '';
            const files = tool.querySelectorAll('.dropdown-item');
            return Array.from(files.length ? files : tool.querySelectorAll('.btn'), (button) => (
                { button, table, note: button.querySelector('.dlux-downloads__note')?.textContent }));
        });
    }

    function openMenu(opener) {
        const element = document.createElement('div');
        element.className = 'dlux-ribbon-menu';
        element.setAttribute('role', 'menu');
        others(opener.closest('.dlux-ribbon-actions')).forEach(({ button, table, note }) => {
            const item = document.createElement('button');
            item.type = 'button';
            item.setAttribute('role', 'menuitem');
            item.disabled = !!button.disabled;
            const icon = button.querySelector('i');
            if (icon) {
                const copy = document.createElement('i');
                copy.className = icon.className.replace(/\bm[es]-\d\b/g, '');
                copy.setAttribute('aria-hidden', 'true');
                item.append(copy);
            }
            const text = document.createElement('span');
            text.append(nameOf(button), table || '');
            if (note) text.append(Object.assign(document.createElement('small'), { textContent: note }));
            item.append(text);
            if (button.getAttribute('aria-disabled') === 'true') item.setAttribute('aria-disabled', 'true');
            item.addEventListener('click', () => {
                if (item.hasAttribute('aria-disabled')) return;
                closeMenu(false);
                button.click();
            });
            element.append(item);
        });
        opener.closest('.dlux-ribbon-header').append(element);
        opener.setAttribute('aria-expanded', 'true');
        menu = { element, opener };
        menu.overlay = window.DluxPhoneOverlays?.register({
            element, trigger: opener, isOpen: () => menu?.element === element, close: () => closeMenu(false),
        });
        menu.overlay?.changed();
        element.scrollIntoView({ block: 'nearest' });
        element.querySelector('button')?.focus({ preventScroll: true });
    }

    const FILTERS = '[data-dlux-ribbon-filters]';
    const OPENED = 'dluxRibbonFiltersOpen';

    function toggleFilters(button) {
        const open = button.closest('.dlux-ribbon-header').classList.toggle('is-filtering');
        button.setAttribute('aria-expanded', String(open));
    }

    /** A choice in the filters draws the page again. What is open there opens again, before the focus returns to it. */
    function noteFilters() {
        const open = Array.from(document.querySelectorAll(FILTERS), (button) => (
            button.getAttribute('aria-expanded') === 'true' || !!button.closest('.is-parked'))); // Closed only while the row sticks.
        try {
            if (open.includes(true)) window.sessionStorage.setItem(OPENED, JSON.stringify([window.location.pathname, open]));
            else window.sessionStorage.removeItem(OPENED);
        } catch (_error) {
            // Without storage they are closed again.
        }
    }

    function reopenFilters() {
        let kept = null;
        try {
            kept = JSON.parse(window.sessionStorage.getItem(OPENED));
            window.sessionStorage.removeItem(OPENED);
        } catch (_error) {
            return;
        }
        if (!kept || kept[0] !== window.location.pathname) return;
        document.querySelectorAll(FILTERS).forEach((button, index) => {
            if (kept[1][index] && button.getAttribute('aria-expanded') !== 'true') toggleFilters(button);
        });
    }

    document.addEventListener('dlux:page-leave', noteFilters);
    window.addEventListener('pagehide', noteFilters);

    document.addEventListener('click', (event) => {
        const filters = event.target.closest(FILTERS);
        if (filters) toggleFilters(filters);
        const opener = event.target.closest(MORE);
        if (!opener) return;
        if (menu && opener === menu.opener) closeMenu(false);
        else openMenu(opener);
    });
    // Not on click: Safari on a phone sends none for a press on plain content.
    document.addEventListener('pointerdown', (event) => {
        if (menu && !menu.element.contains(event.target) && !menu.opener.contains(event.target)) closeMenu(false);
    });
    document.addEventListener('keydown', (event) => {
        if (!menu) return;
        if (event.key === 'Escape') closeMenu(true);
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        const items = Array.from(menu.element.querySelectorAll('button:not(:disabled)'));
        const next = items.indexOf(document.activeElement) + (event.key === 'ArrowDown' ? 1 : -1);
        event.preventDefault();
        items.at(next % items.length)?.focus();
    });
    /** Tabs slide on a phone: the chosen one starts in sight. */
    function showActiveTabs() {
        document.querySelectorAll('.dlux-ribbon-tabs').forEach((strip) => {
            const active = strip.querySelector('.active');
            if (active && strip.scrollWidth > strip.clientWidth) window.DluxDom.centerIn(strip, active);
        });
    }

    document.addEventListener('dlux:page-content-loaded', () => {
        closeMenu(false);
        reopenFilters();
        showActiveTabs();
    });
    // A table that is drawn anew brings its own buttons.
    document.addEventListener('dlux:table-refreshed', () => closeMenu(false));
    reopenFilters();
    showActiveTabs();
})();

// On a phone the search takes the whole line while somebody types in it: the buttons beside it step
// aside and come back with the end of it. The line keeps its height, so nothing on the page moves.
(function () {
    const FIELD = '.dlux-ribbon-header .dlux-ribbon-search';
    const ENOUGH = 16; // rem: a field this wide shows what is typed.
    const phone = window.matchMedia('screen and (max-width: 767.98px)');
    let grown = null;
    let pressed = 0;

    function steppingAside(ribbon, search) {
        const line = search.getBoundingClientRect();
        return Array.from(ribbon.querySelectorAll('.dlux-ribbon-filters, .dlux-ribbon-actions > *')).filter((one) => {
            const { top, bottom, width } = one.getBoundingClientRect();
            return width && top < line.bottom && bottom > line.top;
        });
    }

    function grow(search) {
        const ribbon = search.closest('.dlux-ribbon-header');
        if (grown === ribbon && ribbon.classList.contains('is-searching')) return;
        shrink();
        const width = search.offsetWidth;
        if (!phone.matches || width >= ENOUGH * parseFloat(getComputedStyle(document.documentElement).fontSize)) return;
        const beside = steppingAside(ribbon, search);
        if (!beside.length) return;
        beside.forEach((one) => one.setAttribute('data-dlux-steps-aside', ''));
        ribbon.classList.add('is-searching');
        grown = ribbon;
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.classList.contains('accessibility-no-animations')) return;
        search.animate([{ maxWidth: `${width}px` }, { maxWidth: `${search.offsetWidth}px` }], { duration: 160, easing: 'ease-out' });
    }

    function shrink() {
        if (!grown) return;
        grown.classList.remove('is-searching');
        grown.querySelectorAll('[data-dlux-steps-aside]').forEach((one) => one.removeAttribute('data-dlux-steps-aside'));
        grown = null;
    }

    function settle() {
        const search = document.activeElement?.closest(FIELD);
        if (!search) shrink();
        else if (document.activeElement.matches('input')) grow(search);
    }

    document.addEventListener('focusin', (event) => { if (event.target.matches?.(`${FIELD} input`)) grow(event.target.closest(FIELD)); });
    // A press on Search or Clear takes the focus before it counts as a click: they stay where they are until it has.
    document.addEventListener('focusout', () => { if (grown && !pressed) setTimeout(settle); });
    document.addEventListener('pointerdown', (event) => {
        clearTimeout(pressed);
        pressed = grown && event.target.closest?.('.is-searching .dlux-filter-controls') ? setTimeout(released, 1000) : 0;
    }, true);
    document.addEventListener('click', () => { if (pressed) setTimeout(released); });

    function released() {
        clearTimeout(pressed);
        pressed = 0;
        settle();
    }

    // A search that is sent is done with: the keyboard of the phone makes room for what was found.
    document.addEventListener('submit', (event) => {
        const field = document.activeElement;
        if (phone.matches && window.matchMedia('(pointer: coarse)').matches && field.matches(`${FIELD} input`) && event.target.contains(field)) field.blur();
    }, true);

    phone.addEventListener('change', () => { shrink(); settle(); });
    document.addEventListener('dlux:page-content-loaded', settle);
})();
