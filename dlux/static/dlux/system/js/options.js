(function () {
    'use strict';

    const OPTIONS_ORDER_STORAGE_KEY = 'dlux.options.card-order.v1';
    const cardOrderKey = () => document.querySelector('[data-options-order-storage-key]')
        ?.dataset.optionsOrderStorageKey || OPTIONS_ORDER_STORAGE_KEY;

    function onReady(callback) {
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', callback);
            return;
        }
        callback();
    }

    function getCsrfToken() {
        return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
    }

    function clearPreferenceStorage(storageKey) {
        const keysToRemove = [];
        for (let index = 0; index < localStorage.length; index += 1) {
            const key = localStorage.key(index);
            if (!key) {
                continue;
            }
            if (
                key.startsWith('sidebar_')
                || key === 'appTheme'
                || key === 'appLanguage'
                || key === 'appFont'
                || key === 'accessibilityMode'
                || key === 'enable_prefill'
                || key.startsWith('dlux_autofill_')
                || key === storageKey
            ) {
                keysToRemove.push(key);
            }
        }
        keysToRemove.forEach((key) => localStorage.removeItem(key));
    }

    // One implementation for every reset bar in the footer. Each bar declares its
    // endpoint and copy via data-*; the inline confirm/cancel pair replaces the
    // trigger in place rather than opening a dialog.
    function initResetBar(panel) {
        const btnInit = panel.querySelector('[data-reset-init]');
        const actions = panel.querySelector('[data-reset-actions]');
        const btnConfirm = panel.querySelector('[data-reset-confirm]');
        const btnCancel = panel.querySelector('[data-reset-cancel]');
        if (!btnInit || !actions || !btnConfirm || !btnCancel) {
            return;
        }

        // Only the full-preferences reset invalidates locally cached UI state;
        // restoring dialog prompts must not wipe the card order or theme.
        const clearsLocalStorage = panel.dataset.resetScope !== 'dialogs';

        btnInit.addEventListener('click', () => {
            btnInit.hidden = true;
            actions.hidden = false;
        });

        btnCancel.addEventListener('click', () => {
            actions.hidden = true;
            btnInit.hidden = false;
        });

        btnConfirm.addEventListener('click', async function () {
            const originalContent = this.innerHTML;
            this.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span>';
            this.disabled = true;
            btnCancel.disabled = true;

            try {
                const response = await fetch(panel.dataset.resetUrl, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': getCsrfToken(),
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify({}),
                });
                const data = await response.json();
                if (!response.ok || !data.success) {
                    throw new Error(data.error || panel.dataset.resetError || 'Unable to reset.');
                }

                if (clearsLocalStorage) {
                    clearPreferenceStorage(cardOrderKey());
                }
                alert(panel.dataset.resetSuccess);
                window.location.reload();
            } catch (error) {
                console.error('Reset failed', error);
                alert(panel.dataset.resetError || 'Unable to reset.');
                this.innerHTML = originalContent;
                this.disabled = false;
                btnCancel.disabled = false;
                actions.hidden = true;
                btnInit.hidden = false;
            }
        });
    }

    function restoreCardOrder(grid, storageKey) {
        const raw = localStorage.getItem(storageKey);
        if (!raw) {
            return;
        }

        let order;
        try {
            order = JSON.parse(raw);
        } catch (_error) {
            localStorage.removeItem(storageKey);
            return;
        }

        if (!Array.isArray(order) || !order.length) {
            return;
        }

        const cardsByKey = new Map(
            Array.from(grid.querySelectorAll('.dlux-options-card[data-options-card]'))
                .map((card) => [card.dataset.optionsCard, card])
        );

        order.forEach((key) => {
            const card = cardsByKey.get(key);
            if (card) {
                grid.appendChild(card);
                cardsByKey.delete(key);
            }
        });

        cardsByKey.forEach((card) => {
            grid.appendChild(card);
        });
    }

    function initCardOrdering(grid, signal) {
        const items = '.dlux-options-card[data-options-card]';
        if (grid.querySelectorAll(items).length < 2) {
            return;
        }

        const storageKey = cardOrderKey();
        restoreCardOrder(grid, storageKey);

        window.DluxAssets.load('sortable').then(() => {
            if (signal.aborted) {
                return;
            }
            const sortable = window.DluxSortable.create(grid, {
                items,
                handle: '[data-options-card-handle]',
                key: 'data-options-card',
                axis: 'grid',
                labels: { item: (card) => card.querySelector('h4')?.textContent },
                onChange: ({ order }) => localStorage.setItem(storageKey, JSON.stringify(order)),
            });
            signal.addEventListener('abort', sortable.destroy, { once: true });
        }).catch(() => {});
    }

    // Tabbed Options layout: turn each visible card (admin panel first, then the
    // user-preference cards) into a tab pane, driven by a generated tab strip.
    // Labels/icons are read from each card's own heading so no server changes are
    // needed. Reordering is disabled in this mode.
    // Set once the tabbed layout is live: { cards, activate }. A deep link has to
    // reveal the pane holding its target, otherwise it scrolls to a hidden card.
    let optionsTabs = null;

    function initOptionsTabs(grid) {
      try {
        const cards = Array.from(grid.querySelectorAll(':scope > .dlux-options-card'))
            .filter((card) => window.getComputedStyle(card).display !== 'none');
        // With fewer than two panes, tabs add nothing — leave the cards visible
        // (the fail-safe CSS only hides panes once we add the ready class below).
        if (cards.length < 2) {
            return;
        }

        const nav = document.createElement('div');
        nav.className = 'dlux-options-tabs no-print';
        nav.setAttribute('role', 'tablist');
        nav.setAttribute('data-dlux-reveal-group', '');

        const tabs = [];
        cards.forEach((card, index) => {
            const heading = card.querySelector('h4');
            const iconEl = heading ? heading.querySelector('i.bi') : null;
            const label = heading ? heading.textContent.trim() : ('Tab ' + (index + 1));

            const tab = document.createElement('button');
            tab.type = 'button';
            tab.className = 'dlux-options-tab';
            tab.setAttribute('role', 'tab');
            tab.id = 'dlux-options-tab-' + index;
            if (iconEl) {
                const icon = document.createElement('i');
                icon.className = iconEl.className;
                tab.appendChild(icon);
            }
            const text = document.createElement('span');
            text.className = 'dlux-options-tab__label';
            text.textContent = label;
            tab.appendChild(text);

            tab.addEventListener('click', () => activate(index));
            tab.addEventListener('keydown', (e) => {
                const ahead = getComputedStyle(nav).direction === 'rtl' ? 'ArrowLeft' : 'ArrowRight';
                const back = ahead === 'ArrowLeft' ? 'ArrowRight' : 'ArrowLeft';
                const step = { [ahead]: 1, ArrowDown: 1, [back]: -1, ArrowUp: -1 }[e.key];
                if (!step) { return; }
                e.preventDefault();
                const next = (index + step + cards.length) % cards.length;
                activate(next);
                tabs[next].focus({ preventScroll: true });
            });
            nav.appendChild(tab);
            tabs.push(tab);
        });

        // The first activation keeps the page entrance (base/css/main.css); only a
        // later switch fades the new pane in. The switched class stays until the
        // next switch, so the page marking its entrance done changes no animation.
        function activate(index, switched = true) {
            cards.forEach((card, i) => {
                const on = i === index;
                card.classList.remove('dlux-options-card--tab-switched');
                if (on && switched) {
                    void card.offsetWidth;
                    card.classList.add('dlux-options-card--tab-switched');
                }
                card.classList.toggle('dlux-options-card--tab-active', on);
                tabs[i].classList.toggle('is-active', on);
                tabs[i].setAttribute('aria-selected', on ? 'true' : 'false');
                tabs[i].setAttribute('tabindex', on ? '0' : '-1');
            });
            window.DluxDom.centerIn(nav, tabs[index]);
            try { sessionStorage.setItem('dlux.options.active-tab', String(index)); } catch (_e) { /* ignore */ }
        }

        grid.parentNode.insertBefore(nav, grid);
        let start = 0;
        try {
            const saved = parseInt(sessionStorage.getItem('dlux.options.active-tab'), 10);
            if (!isNaN(saved) && saved >= 0 && saved < cards.length) { start = saved; }
        } catch (_e) { /* ignore */ }
        activate(start, false);
        optionsTabs = { cards: cards, activate: activate };
        // Only now — with the tab strip built and one pane active — do we let the
        // CSS hide the inactive panes. If anything above threw, this line is never
        // reached and every card stays visible (a plain stacked list), so the page
        // is never blank and the style can always be changed back.
        grid.classList.add('dlux-options-tabs-ready');
      } catch (_e) {
        grid.classList.remove('dlux-options-tabs-ready');
      }
    }

    // The page of cards itself. What stands in the cards starts by itself: DjangoLux's
    // settings in option_units.js, the admin panel in admin_panel.js. Both load before
    // this file, so the page is ready when it says so.
    onReady(() => window.DluxDom.component('[data-dlux-options]', (grid, scope) => {
        optionsTabs = null;
        // Card reordering only applies to the card grid; tabs and compact are single-flow
        // layouts where drag-reorder makes no sense, and a page without a style has none.
        const optionsStyle = grid.getAttribute('data-options-style');
        if (optionsStyle === 'tabs') {
            initOptionsTabs(grid);
        } else if (optionsStyle === 'cards') {
            initCardOrdering(grid, scope.signal);
        }
        focusHashCard();

        // Lifecycle hook: app-contributed Options cards attach their behaviour
        // here instead of patching options.js. `detail.cardIds` lists every
        // rendered card (built-in + app) so a project can find its own by id.
        try {
            // Auto-persist any data-dlux-app-pref controls inside app cards.
            if (typeof window.bindAppPrefControls === 'function') {
                window.bindAppPrefControls(grid);
            }
            const cardIds = Array.from(grid.querySelectorAll('.dlux-options-card[data-options-card]'))
                .map((el) => el.getAttribute('data-options-card'));
            document.dispatchEvent(new CustomEvent('dlux:options-ready', {
                detail: { grid: grid, cardIds: cardIds }
            }));
        } catch (e) {
            /* never let the lifecycle event break options init */
        }

        // Selecting a second Options result while already on this page only changes
        // the hash — no navigation, no reload — so without this the first deep link
        // worked and every later one silently did nothing.
        window.addEventListener('hashchange', focusHashCard, { signal: scope.signal });
    }));

    onReady(() => window.DluxDom.component('[data-reset-bar][data-reset-url]', initResetBar));

    // Global search deep-links to a specific options card via #dlux-option-<slug>.
    // `data-options-deeplink` is a second, ordering-free hook: `data-options-card`
    // also drives drag-reordering, so panels that must not be reorderable (the
    // admin panel) opt in to addressing without becoming draggable.
    function focusHashCard() {
        const match = /^#dlux-option-(.+)$/.exec(window.location.hash || '');
        if (!match) { return; }
        const slug = CSS.escape(match[1]);
        const card = document.querySelector(
            '[data-options-card="' + slug + '"], [data-options-deeplink="' + slug + '"]'
        );
        if (!card) { return; }
        // In the tabbed layout the target usually sits in an inactive pane, which
        // is why a deep link used to land on Options and appear to do nothing.
        if (optionsTabs) {
            const index = optionsTabs.cards.findIndex(
                (pane) => pane === card || pane.contains(card)
            );
            if (index >= 0) { optionsTabs.activate(index); }
        }
        window.setTimeout(function () {
            card.scrollIntoView({ behavior: 'smooth', block: 'center' });
            card.classList.add('dlux-options-card--flash');
            window.setTimeout(function () { card.classList.remove('dlux-options-card--flash'); }, 2000);
        }, 120);
    }
})();
