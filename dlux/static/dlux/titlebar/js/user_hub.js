/* user_dropdown.js */
document.addEventListener('DOMContentLoaded', function() {
    const trigger = document.getElementById('dlux-user-dropdown-trigger');
    const card = document.getElementById('dlux-user-dropdown-card');

    if (trigger && card) {
        // The titlebar action rail hangs off the same corner and listens for this,
        // so the two never stand open over each other.
        function setOpen(open) {
            if (open === card.classList.contains('show')) return;
            card.classList.toggle('show', open);
            trigger.classList.toggle('active', open);
            trigger.setAttribute('aria-expanded', open ? 'true' : 'false');
            document.dispatchEvent(new CustomEvent('dlux:user-hub-toggled', { detail: { open: open } }));
            overlay?.changed();
        }

        const overlay = window.DluxPhoneOverlays?.register({
            element: card,
            trigger: trigger,
            isOpen: () => card.classList.contains('show'),
            close: () => setOpen(false),
        });

        trigger.addEventListener('click', function(e) {
            e.stopPropagation();
            setOpen(!card.classList.contains('show'));
        });

        // The trigger is a div, so the keys a button answers are wired here.
        trigger.addEventListener('keydown', function(e) {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                setOpen(!card.classList.contains('show'));
            }
        });

        // Close on outside click
        document.addEventListener('click', function(e) {
            if (
                !card.contains(e.target) && 
                !trigger.contains(e.target) && 
                !e.target.closest('#tutorial-controls') && 
                !e.target.closest('.driver-popover') && 
                !e.target.closest('.driver-overlay') && 
                !e.target.closest('#sidebarThemePopup') && 
                !e.target.closest('#sidebarThemeIndicator')
            ) {
                setOpen(false);
            }
        });

        // Help starts the tour from inside the hub. The outside-click rule above
        // ignores the tour's controls, so without this the hub stayed open over
        // every step. No step targets the card itself, so closing it is safe.
        card.addEventListener('click', function(e) {
            if (e.target.closest('[data-dlux-start-tour]')) {
                setOpen(false);
            }
        });

        // Its links may switch the page in place (base/js/inplace.js), and it stays open for
        // the next one. On a phone it would lie over that page (base/js/phone_overlays.js).

        // Close on Escape key
        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && card.classList.contains('show')) {
                // The focus would be lost with the link it was on.
                if (card.contains(document.activeElement)) {
                    trigger.focus();
                }
                setOpen(false);
            }
        });
    }

    // The first *navigable* match: a key can also land on a wrapper slot, which
    // matches the selector and has no href of its own.
    function findFirstLink(selector) {
        return Array.from(document.querySelectorAll(selector)).find(node => node.href) || null;
    }

    // Ctrl/Cmd-J opens Options, Ctrl/Cmd-H opens Home, Ctrl/Cmd-U opens User
    // Management. Navigate via rendered links so gating/URLs stay server-driven:
    // a reader who may not manage users has no link, and the key does nothing.
    const NAVIGATION_KEYS = {
        j: '[data-dlux-options-link], [data-titlebar-action-key="settings"]',
        h: '[data-titlebar-home]',
        u: '[data-dlux-users-link], [data-titlebar-action-key="users"]',
    };

    document.addEventListener('keydown', function(e) {
        if (!e.ctrlKey && !e.metaKey) return;
        const selector = NAVIGATION_KEYS[(e.key || '').toLowerCase()];
        if (!selector) return;
        const link = findFirstLink(selector);
        if (!link) return;
        e.preventDefault();
        link.click(); // May switch the page in place.
    });

});
