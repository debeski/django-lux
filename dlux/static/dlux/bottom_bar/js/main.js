/* The bar at the bottom of a phone's screen: More, and a keyboard that pushes the bar up. */
(function () {
    'use strict';

    const PHONE = window.matchMedia('(max-width: 767.98px)');
    const KEYBOARD = 150; // More than the address bar of a browser takes.
    const TYPING = 'input:not([type="checkbox"], [type="radio"], [type="button"], [type="submit"], [type="reset"], [type="file"], [type="range"], [type="color"]), textarea, [contenteditable]:not([contenteditable="false"])';
    const root = document.documentElement;

    function startMore() {
        const button = document.querySelector('[data-dlux-bottom-more-open]');
        const dialog = document.getElementById('dluxBottomMore');
        if (!button || !dialog) return;

        const overlay = window.DluxPhoneOverlays?.register({
            element: dialog,
            trigger: button,
            isOpen: () => dialog.open,
            close(reason) {
                dialog.close();
                // The page that came in its place, not the button that opened the sheet.
                if (reason === 'page') document.getElementById('mainContent')?.focus({ preventScroll: true });
            },
        });

        button.addEventListener('click', () => {
            dialog.showModal();
            button.setAttribute('aria-expanded', 'true');
            dialog.querySelector('a.active')?.scrollIntoView({ block: 'nearest' });
            overlay?.changed();
        });
        dialog.addEventListener('close', () => {
            button.setAttribute('aria-expanded', 'false');
            overlay?.changed();
        });
        dialog.addEventListener('click', (event) => {
            // The sheet fills the dialog, so this is the page behind it.
            if (event.target === dialog || event.target.closest('[data-dlux-bottom-more-close]')) dialog.close();
        });
        PHONE.addEventListener('change', () => dialog.close());
        // The sheet lies over every window that is not a dialog of the browser's own.
        document.addEventListener('dlux:idle-warning', () => dialog.close());
    }

    // Some browsers make the page shorter for the keyboard, and the bar would lie over the field.
    let width = window.innerWidth;
    let tallest = window.innerHeight;

    function noteKeyboard() {
        if (window.innerWidth !== width) {
            width = window.innerWidth;
            tallest = 0;
        }
        tallest = Math.max(tallest, window.innerHeight);
        const typing = !!document.activeElement && document.activeElement.matches(TYPING);
        root.toggleAttribute('data-dlux-keyboard', typing && tallest - window.innerHeight > KEYBOARD);
    }

    window.addEventListener('resize', noteKeyboard);
    document.addEventListener('DOMContentLoaded', startMore);
}());
