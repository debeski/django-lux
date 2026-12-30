/* The strip above the pages of a person's Options slides on a narrow screen: the open
   tab is brought into view. */
(function () {
    'use strict';

    window.DluxDom.component('.dlux-account-tabs__list', (strip) => {
        const current = strip.querySelector('[aria-current]');
        if (!current) return undefined;
        const show = () => window.DluxDom.centerIn(strip, current);
        // Also when the phone is turned, and when the page's font arrives and widens the tabs.
        const watch = new ResizeObserver(show);
        watch.observe(strip);
        watch.observe(current);
        return () => watch.disconnect();
    });
}());
