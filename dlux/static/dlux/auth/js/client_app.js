/* Back to the app after the answer. Some browsers open an app only for a tap:
 * the link on the page does the same. */
(function () {
    'use strict';

    var link = document.querySelector('[data-dlux-client-return]');
    if (link) {
        window.location.replace(link.href);
    }
}());
