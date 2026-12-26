// Permission-preset ("Groups") management modal — mirrors the Scope-manager
// pattern (bespoke #groupModal + #groupModalBody, AJAX list<->form<->members
// navigation) but re-executes injected <script> tags the same way the dynamic
// modal does, so the grouped-permission and card-selector widgets initialise.
(function () {
    'use strict';

    var MODAL_ID = 'groupModal';
    var BODY_ID = 'groupModalBody';

    function modalBody() {
        return document.getElementById(BODY_ID);
    }

    // Set innerHTML then run the <script> tags it carried (innerHTML never
    // executes scripts on its own) under the page's CSP nonce.
    function setBody(html, response) {
        var body = modalBody();
        if (!body) return;
        body.innerHTML = html;
        if (window.DluxDom) window.DluxDom.runScripts(body, response);
    }

    // Resolves with the JSON body and the response it came in.
    function readJson(response) {
        return response.json().then(function (data) { return { data: data, response: response }; });
    }

    function loadView(url) {
        if (!url) return;
        fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
            .then(readJson)
            .then(function (r) { var d = r.data; if (d && typeof d.html === 'string') setBody(d.html, r.response); })
            .catch(function (err) { console.error('dlux groups: load error', err); });
    }

    function submitForm(form) {
        var url = form.dataset.url;
        if (!url) return;
        fetch(url, {
            method: 'POST',
            body: new FormData(form),
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
            .then(readJson)
            .then(function (r) { var d = r.data; if (d && typeof d.html === 'string') setBody(d.html, r.response); })
            .catch(function (err) { console.error('dlux groups: submit error', err); });
    }

    function csrfToken() {
        var token = document.querySelector('[name=csrfmiddlewaretoken]');
        if (token && token.value) return token.value;
        var match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function postAction(url) {
        if (!url) return;
        fetch(url, {
            method: 'POST',
            headers: {
                'X-CSRFToken': csrfToken(),
                'X-Requested-With': 'XMLHttpRequest'
            }
        })
            .then(readJson)
            .then(function (r) { var d = r.data; if (d && typeof d.html === 'string') setBody(d.html, r.response); })
            .catch(function (err) { console.error('dlux groups: action error', err); });
    }

    function deleteGroup(url, name) {
        if (!url || !confirm(window.dluxDeleteQuestion(name))) return;
        fetch(url, {
            method: 'POST',
            headers: {
                'X-CSRFToken': csrfToken(),
                'X-Requested-With': 'XMLHttpRequest'
            }
        })
            .then(readJson)
            .then(function (r) {
                var d = r.data;
                if (d && d.success && typeof d.html === 'string') {
                    setBody(d.html, r.response);
                } else {
                    alert(formatDeleteError(d));
                }
            })
            .catch(function (err) { console.error('dlux groups: delete error', err); });
    }

    function formatDeleteError(data) {
        var message = data?.error || 'Cannot delete this item.';
        var related = data?.related || {};
        var lines = [];
        Object.keys(related).forEach(function (label) {
            var items = related[label] || [];
            if (items.length) lines.push(label + ': ' + items.join(', '));
        });
        if (lines.length) message += '\n\n' + lines.join('\n');
        return message;
    }

    // Runs with the page's markup, and ends with it when another page takes its place
    // without a load (base/js/lazy.js).
    window.DluxDom.component('#' + MODAL_ID, function (_modal, scope) {
        var openBtn = document.getElementById('btn-manage-groups');
        if (openBtn) {
            openBtn.addEventListener('click', function () {
                var modalEl = document.getElementById(MODAL_ID);
                if (!modalEl) return;
                bootstrap.Modal.getOrCreateInstance(modalEl).show();
                loadView(openBtn.dataset.url);
            });
        }

        // Delegate in-modal navigation (add / edit / members / back) to the body.
        var body = modalBody();
        if (body) {
            body.addEventListener('click', function (e) {
                var nav = e.target.closest('.js-group-nav');
                if (nav) {
                    e.preventDefault();
                    loadView(nav.dataset.url);
                }
            });

            body.addEventListener('dlux:group:members', function (e) {
                var url = e.detail?.data?.url || e.detail?.action?.data?.url;
                loadView(url);
            });
            body.addEventListener('dlux:group:edit', function (e) {
                var url = e.detail?.data?.url || e.detail?.action?.data?.url;
                loadView(url);
            });
            body.addEventListener('dlux:group:toggle-public-default', function (e) {
                var url = e.detail?.data?.url || e.detail?.action?.data?.url;
                postAction(url);
            });
            body.addEventListener('dlux:group:delete', function (e) {
                var url = e.detail?.data?.url || e.detail?.action?.data?.url;
                deleteGroup(url, e.detail?.data?.name || e.detail?.action?.data?.name);
            });
        }

        // The preset and members forms are loaded into the window later.
        document.addEventListener('submit', function (e) {
            if (e.target.matches && e.target.matches('.js-group-form')) {
                e.preventDefault();
                submitForm(e.target);
            }
        }, { signal: scope.signal });
    });
})();
