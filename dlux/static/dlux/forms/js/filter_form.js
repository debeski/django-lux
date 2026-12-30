document.addEventListener('change', function (event) {
    const target = event.target;
    if (!(target instanceof HTMLSelectElement)) {
        return;
    }

    const form = target.closest('form.dlux-filter[data-dlux-filter-autosubmit="true"]');
    if (!form) {
        return;
    }
    if (target.multiple || target.disabled || target.dataset.dluxNoAutosubmit === 'true') {
        return;
    }

    if (!window.DluxInplace || !window.DluxInplace.submit(form, null, target)) form.submit();
});

// The advanced panel remembers whether it was left open, per list page, so
// paginating or re-applying a filter does not collapse it again.
(function () {
    const STORAGE_PREFIX = 'dluxFilterAdvanced:';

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
            // Private-browsing quota failures must not break the filter.
        }
    }

    function syncToggles(panel, expanded) {
        const selector = `[data-bs-toggle="collapse"][data-bs-target="#${CSS.escape(panel.id)}"]`;
        document.querySelectorAll(selector).forEach(function (toggle) {
            toggle.setAttribute('aria-expanded', expanded ? 'true' : 'false');
        });
    }

    function prepare(root) {
        const panels = new Set();
        root.querySelectorAll('button.dlux-filter-toggle[data-bs-target]').forEach(function (toggle) {
            const panel = document.querySelector(toggle.getAttribute('data-bs-target'));
            if (panel && panel.id) {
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

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () { prepare(document); });
    } else {
        prepare(document);
    }
    ['dlux:page-content-loaded', 'dlux:page-part-loaded'].forEach(function (name) {
        document.addEventListener(name, function (event) { event.detail.parts.forEach(prepare); });
    });
})();
