/*
 * Dlux global search (titlebar). DSRP-1: external asset, no inline JS, reads its
 * config from data-* attributes on the [data-global-search] root.
 *
 * Modes (data-global-search-mode): 'always' (field shown), 'icon' (icon expands
 * to a field on focus), 'disabled' (the root is not rendered server-side).
 * Debounced fetch to the JSON endpoint, grouped dropdown, full keyboard nav,
 * RTL/theme aware. Component results (pages/settings/actions) resolve to a link
 * or a dynamic-modal deep-link; data results navigate to the record when a URL
 * is known. Ctrl/Cmd-K focuses the box from anywhere. The switch "Words / Exact
 * text" in the last line is the one of the lists (docs/search.md) and is kept
 * with it.
 */
(function () {
    'use strict';

    var DEBOUNCE_MS = 200;
    var MIN_LEN = 2;
    var ANSWER_WITHIN_MS = 60000;
    var WITH_ANOTHER_WAITING_MS = 5000;

    function strings() { return window.DLUX_STRINGS || {}; }
    function s(key, fallback) {
        var v = strings()[key];
        return (typeof v === 'string' && v.length) ? v : fallback;
    }

    var GROUP_LABELS = {
        page: function () { return s('search_group_pages', 'Pages'); },
        setting: function () { return s('search_group_settings', 'Settings'); },
        option: function () { return s('search_group_options', 'Options'); },
        action: function () { return s('search_group_actions', 'Actions'); },
        data: function () { return s('search_group_data', 'Data'); },
        near: function () { return s('search_missing_one', 'Missing one word'); },
    };

    function init(root) {
        if (root.dataset.globalSearchBound === 'true') { return; }
        root.dataset.globalSearchBound = 'true';

        var mode = root.getAttribute('data-global-search-mode') || 'icon';
        var endpoint = root.getAttribute('data-global-search-url') || (
            window.dluxEndpoint
                ? window.dluxEndpoint('globalSearch', null, '/search/')
                : (window.dluxUrl ? window.dluxUrl('/search/') : '/search/')
        );
        var includeData = root.getAttribute('data-global-search-include-data') === '1';
        var input = root.querySelector('[data-global-search-input]');
        var results = root.querySelector('[data-global-search-results]');
        // A titlebar of a project's own may still have the list alone.
        var list = root.querySelector('[data-global-search-list]') || results;
        var note = root.querySelector('[data-global-search-note]');
        var match = root.querySelector('[data-global-search-match]');
        var toggle = root.querySelector('[data-global-search-toggle]');
        var mobileQuery = window.matchMedia('(max-width: 767.98px)');
        if (!input || !results) { return; }

        var flatItems = [];      // flattened, in render order, for keyboard nav
        var activeIndex = -1;
        var debounceTimer = null;
        var lastQuery = '';
        var asking = '';         // address of the search under way
        var next = '';           // text to search for after it
        var giveUp = null;       // ends the search under way: stop(), due (when, with a text waiting), timer

        function openBox() {
            root.classList.add('dlux-global-search--open');
        }
        function usesIconInteraction() {
            return mode === 'icon' || (mode === 'always' && mobileQuery.matches);
        }
        // Dismissing search puts it back the way it was found: the query goes with
        // it, so reopening never resumes someone else's half-typed search.
        function closeBox() {
            input.value = '';
            lastQuery = '';
            closeResults();
            if (usesIconInteraction()) {
                root.classList.remove('dlux-global-search--open');
            }
        }
        /** Under the row of grouped buttons the answer starts lower than the stylesheet knows. */
        function showResults() {
            results.hidden = false;
            results.style.maxHeight = '';
            // Large Text zooms the page: a height counts in its pixels, the window in those of the screen.
            var drawn = results.getBoundingClientRect();
            var room = (window.innerHeight - drawn.top - 8) * results.offsetWidth / drawn.width;
            results.style.maxHeight = Math.min(parseFloat(getComputedStyle(results).maxHeight), room) + 'px';
        }
        window.addEventListener('resize', function () {
            if (!results.hidden) { showResults(); }
        });

        function closeResults() {
            results.hidden = true;
            list.innerHTML = '';
            flatItems = [];
            activeIndex = -1;
            input.setAttribute('aria-expanded', 'false');
        }

        function openPage(url) {
            if (window.DluxPhoneOverlays) { window.DluxPhoneOverlays.leaveTo(url); }
            else { window.location.href = url; }
        }

        function activate(item) {
            if (!item) { return; }
            var url = item.url;
            var modeAttr = item.mode;
            if (modeAttr === 'modal' && url) {
                // Dispatch on document.body with bubbles:true so this reaches a
                // listener bound to either body or document — the modal helper is
                // a separately cached asset and may be an older copy.
                if (document.getElementById('universalDynamicModal')) {
                    document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
                        bubbles: true,
                        detail: { data: { url: url, title: item.label } },
                    }));
                    clear();
                } else if (item.fallback_url) {
                    // No modal host on this page (a bare or non-dlux layout).
                    // Land on the page that owns the setting instead of doing
                    // nothing at all, which is indistinguishable from a dead UI.
                    openPage(item.fallback_url);
                }
            } else if (modeAttr === 'link' && url) {
                openPage(url);
            }
            // mode 'none' (unresolved data URL) is intentionally inert.
        }

        function clear() {
            closeBox();
        }

        function setActive(next) {
            var nodes = list.querySelectorAll('[data-search-item]');
            if (!nodes.length) { return; }
            if (activeIndex >= 0 && nodes[activeIndex]) {
                nodes[activeIndex].classList.remove('is-active');
            }
            activeIndex = (next + nodes.length) % nodes.length;
            var node = nodes[activeIndex];
            node.classList.add('is-active');
            node.scrollIntoView({ block: 'nearest' });
            input.setAttribute('aria-activedescendant', node.id);
        }

        function render(groups, about) {
            list.innerHTML = '';
            flatItems = [];
            activeIndex = -1;
            input.removeAttribute('aria-activedescendant');
            if (note) { note.textContent = about || ''; }

            if (!groups || !groups.length) {
                var empty = document.createElement('div');
                empty.className = 'dlux-global-search__empty';
                empty.textContent = s('search_no_results', 'No matches found.');
                list.appendChild(empty);
                showResults();
                input.setAttribute('aria-expanded', 'true');
                return;
            }

            groups.forEach(function (group) {
                var heading = document.createElement('div');
                heading.className = 'dlux-global-search__group';
                heading.textContent = (GROUP_LABELS[group.type] ? GROUP_LABELS[group.type]() : group.type);
                list.appendChild(heading);

                group.items.forEach(function (item) {
                    var idx = flatItems.length;
                    flatItems.push(item);
                    var row = document.createElement(item.url && item.mode === 'link' ? 'a' : 'div');
                    row.className = 'dlux-global-search__item';
                    if (item.mode === 'none' || !item.url) { row.classList.add('is-inert'); }
                    row.id = 'dlux-search-item-' + idx;
                    row.setAttribute('data-search-item', '');
                    row.setAttribute('role', 'option');
                    if (row.tagName === 'A') { row.href = item.url; }

                    var icon = document.createElement('i');
                    icon.className = 'bi ' + (item.icon || 'bi-dot') + ' dlux-global-search__item-icon';
                    row.appendChild(icon);

                    var text = document.createElement('span');
                    text.className = 'dlux-global-search__item-text';
                    var label = document.createElement('span');
                    label.className = 'dlux-global-search__item-label';
                    label.textContent = item.label;
                    label.setAttribute('dir', 'auto');
                    text.appendChild(label);
                    if (item.sublabel) {
                        var sub = document.createElement('span');
                        sub.className = 'dlux-global-search__item-sub';
                        sub.textContent = item.sublabel;
                        sub.setAttribute('dir', 'auto');
                        text.appendChild(sub);
                    }
                    if (item.missing) { text.appendChild(without(item.missing)); }
                    row.appendChild(text);

                    row.addEventListener('mouseenter', function () { setActive(idx); });
                    row.addEventListener('click', function (e) {
                        e.preventDefault();
                        activate(item);
                    });
                    list.appendChild(row);
                });
            });

            showResults();
            input.setAttribute('aria-expanded', 'true');
        }

        /** "without: bridge", the word in its own direction. */
        function without(word) {
            var line = document.createElement('span');
            line.className = 'dlux-global-search__item-sub dlux-global-search__item-near';
            var parts = s('search_without', 'without: {word}').split('{word}');
            var bdi = document.createElement('bdi');
            bdi.textContent = word;
            line.append(parts[0], bdi, parts[1] || '');
            return line;
        }

        function addressOf(query) {
            return endpoint + '?q=' + encodeURIComponent(query) + (includeData ? '&data=1' : '')
                + (match ? '&match=' + match.dataset.globalSearchMatch : '');
        }

        /** One search at a time: the server works each one out to its end, also when the browser has given it
         *  up, so a request for every letter would keep it busy with answers nobody reads. The newest text
         *  alone comes next, after the answer or once the search under way has had five seconds. */
        function fetchResults(query) {
            var url = addressOf(query);
            if (asking) {
                next = url === asking ? '' : query;
                window.clearTimeout(giveUp.timer);
                if (next) { giveUp.timer = window.setTimeout(giveUp.stop, giveUp.due - Date.now()); }
                return;
            }
            asking = url;
            next = '';
            var controller = new AbortController();
            var stop = function () { controller.abort(); };
            var limit = window.setTimeout(stop, ANSWER_WITHIN_MS);
            giveUp = { stop: stop, due: Date.now() + WITH_ANOTHER_WAITING_MS, timer: null };
            var wanted = function () { return addressOf(input.value.trim()) === url; };
            fetch(url, {
                credentials: 'same-origin',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
                signal: controller.signal,
            }).then(function (r) { return r.ok ? r.json() : { groups: [] }; })
              .then(function (payload) {
                  if (wanted()) { render(payload.groups || [], payload.note); }
              }).catch(function () {
                  if (wanted()) { closeResults(); }
              }).then(function () {
                  window.clearTimeout(limit);
                  window.clearTimeout(giveUp.timer);
                  asking = '';
                  if (next && next === input.value.trim()) { fetchResults(next); }
              });
        }

        function onInput() {
            var query = input.value.trim();
            window.clearTimeout(debounceTimer);
            if (query.length < MIN_LEN) {
                lastQuery = '';
                closeResults();
                return;
            }
            if (query === lastQuery) { return; }
            lastQuery = query;
            debounceTimer = window.setTimeout(function () { fetchResults(query); }, DEBOUNCE_MS);
        }

        input.addEventListener('input', onInput);
        input.addEventListener('focus', function () {
            openBox();
            if (input.value.trim().length >= MIN_LEN && results.hidden) { onInput(); }
        });
        input.addEventListener('keydown', function (e) {
            if (e.key === 'ArrowDown') { e.preventDefault(); setActive(activeIndex + 1); }
            else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(activeIndex - 1); }
            else if (e.key === 'Enter') {
                if (activeIndex >= 0 && flatItems[activeIndex]) { e.preventDefault(); activate(flatItems[activeIndex]); }
            } else if (e.key === 'Escape') {
                if (!results.hidden) { closeResults(); } else { input.blur(); closeBox(); }
            }
        });

        function sayMatch(value) {
            match.dataset.globalSearchMatch = value;
            match.querySelectorAll('[data-match]').forEach(function (part) {
                part.hidden = part.dataset.match !== value;
                if (!part.hidden) { match.setAttribute('aria-label', part.dataset.name); }
            });
        }

        if (match) {
            match.addEventListener('click', function () {
                var value = match.dataset.globalSearchMatch === 'exact' ? 'words' : 'exact';
                sayMatch(value);
                if (window.updatePreferences) { window.updatePreferences({ search_match: value }, { keepalive: true }); }
                document.dispatchEvent(new CustomEvent('dlux:search-match', { detail: { match: value, from: match } }));
                if (input.value.trim().length >= MIN_LEN) { fetchResults(input.value.trim()); }
            });
            match.addEventListener('keydown', function (e) {
                if (e.key === 'Escape') { closeResults(); input.focus(); }
            });
            // The switch beside the search of a list on this page.
            document.addEventListener('dlux:search-match', function (e) {
                if (e.detail.from !== match) { sayMatch(e.detail.match); }
            });
        }

        if (toggle) {
            // One click opens it, the next closes it again.
            toggle.addEventListener('click', function () {
                if (root.classList.contains('dlux-global-search--open')) {
                    closeBox();
                    return;
                }
                openBox();
                input.focus();
            });
        }

        function syncResponsiveMode(event) {
            if (mode === 'always' && event.matches) {
                root.classList.remove('dlux-global-search--open');
                closeResults();
            }
        }
        if (mobileQuery.addEventListener) {
            mobileQuery.addEventListener('change', syncResponsiveMode);
        } else {
            mobileQuery.addListener(syncResponsiveMode);
        }

        document.addEventListener('click', function (e) {
            if (!root.contains(e.target)) { closeBox(); }
        });

        // Ctrl/Cmd-K focuses the search from anywhere.
        document.addEventListener('keydown', function (e) {
            if (window.dluxShortcutKey(e) === 'k') {
                e.preventDefault();
                // Grouped titlebar actions hold the search box in a closed rail.
                const rail = window.__dluxTitlebarRail;
                if (rail && rail.isGrouped() && root.closest('[data-dlux-titlebar-rail]')) {
                    rail.open();
                }
                openBox();
                input.focus();
                input.select();
            }
        });
    }

    function boot() {
        document.querySelectorAll('[data-global-search]').forEach(init);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
