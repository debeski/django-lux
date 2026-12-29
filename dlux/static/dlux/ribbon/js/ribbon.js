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

    if (!window.DluxInplace || !window.DluxInplace.submit(form)) form.submit();
});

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

// On a phone: the other filters behind Filters, the other buttons behind the three dots. The menu
// names what the buttons of the page are and clicks them, so a button works as it does anywhere.
(function () {
    const MORE = '[data-dlux-ribbon-more]';
    let menu = null;

    function closeMenu(refocus) {
        if (!menu) return;
        const opener = menu.opener;
        menu.element.remove();
        menu = null;
        opener.setAttribute('aria-expanded', 'false');
        if (refocus) opener.focus();
    }

    function nameOf(button) {
        const long = button.querySelector('.dlux-long-word');
        return (long || button).textContent.trim() || button.getAttribute('aria-label') || button.title || '';
    }

    function openMenu(opener) {
        const element = document.createElement('div');
        element.className = 'dlux-ribbon-menu';
        element.setAttribute('role', 'menu');
        opener.closest('.dlux-ribbon-actions').querySelectorAll(`:scope > .btn:not(.dlux-ribbon-main, ${MORE})`).forEach((button) => {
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
            item.append(nameOf(button));
            item.addEventListener('click', () => {
                closeMenu(false);
                button.click();
            });
            element.append(item);
        });
        opener.closest('.dlux-ribbon-header').append(element);
        opener.setAttribute('aria-expanded', 'true');
        menu = { element, opener };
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
        const open = Array.from(document.querySelectorAll(FILTERS), (button) => button.getAttribute('aria-expanded') === 'true');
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
            if (!active || strip.scrollWidth <= strip.clientWidth) return;
            const box = active.getBoundingClientRect();
            const room = strip.getBoundingClientRect();
            strip.scrollLeft += box.left + box.width / 2 - room.left - room.width / 2;
        });
    }

    document.addEventListener('dlux:page-content-loaded', () => {
        menu = null;
        reopenFilters();
        showActiveTabs();
    });
    reopenFilters();
    showActiveTabs();
})();
