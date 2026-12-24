// The resident Composer's row in the Updates card.
//
// One icon checks whether the channel publishes a newer Composer, a second
// appears only when there is one to install, and a tick says there is not — the
// same shape as the DjangoLux and application-image rows. Checking and repairing
// the deployment itself lives in the Operations panel (operations_panel.js).
(function () {
    'use strict';

    const TERMINAL = new Set(['completed', 'failed']);
    const TONE_GLYPH = { ok: 'bi-check-circle-fill', warn: 'bi-exclamation-triangle-fill', fail: 'bi-x-circle-fill' };
    const AGENT_OPERATIONS = new Set(['agent-check', 'agent-update']);
    // After an update, how often to ask whether the agent has reported again.
    const SETTLE_POLL_MS = 10000;

    function csrfToken() {
        return document.querySelector('meta[name="csrf-token"]')?.content || '';
    }

    async function jsonRequest(url, options) {
        const response = await fetch(url, {
            credentials: 'same-origin',
            headers: {
                Accept: 'application/json',
                'X-CSRFToken': csrfToken(),
                'X-Requested-With': 'XMLHttpRequest',
            },
            ...options,
        });
        let payload = null;
        try { payload = await response.json(); } catch (_error) { payload = null; }
        if (!payload) { throw new SyntaxError(`Request failed (${response.status})`); }
        if (!response.ok || payload.ok === false) {
            throw new Error(payload.error || payload.message || `Request failed (${response.status})`);
        }
        return payload;
    }

    function init(root, scope) {
        const labels = root.dataset;
        const canManage = root.dataset.canManage === 'true';
        const statusEl = root.querySelector('[data-dlux-ops-status]');
        const versionEl = root.querySelector('[data-dlux-ops-composer-version]');
        const targetEl = root.querySelector('[data-dlux-ops-composer-target]');
        const notesButton = root.querySelector('[data-dlux-ops-notes]');
        const noticeEl = root.querySelector('[data-dlux-ops-composer-notice]');
        const checkButton = root.querySelector('[data-dlux-ops-check="agent-check"]');
        const updateButton = root.querySelector('[data-dlux-ops-open="agent-update"]');

        let state = { operations: [] };
        let pollTimer = null;
        let spinner = null;

        function spec(name) {
            return (state.operations || []).find((operation) => operation.name === name) || null;
        }

        /** The deployment's update policy refuses Composer updates from here. */
        function updateRefused() {
            const operation = spec('agent-update');
            return Boolean(operation && operation.available === false);
        }

        function setStatus(text, isError) {
            if (!statusEl) { return; }
            statusEl.textContent = text || '';
            statusEl.hidden = !text;
            statusEl.classList.toggle('text-danger', Boolean(isError));
        }

        function startSpinner() {
            if (spinner || !checkButton) { return; }
            if (window.DluxLoadingButton) {
                spinner = window.DluxLoadingButton.start(checkButton);
            } else {
                checkButton.disabled = true;
            }
        }

        function stopSpinner() {
            if (spinner) { spinner.stop(); spinner = null; }
        }

        /** `base — Last check: <time>`, or `base` when nothing has checked yet. */
        function withCheckTime(element, iso) {
            if (!element) return;
            if (element.dataset.titleBase === undefined) { element.dataset.titleBase = element.title || ''; }
            const label = labels.labelLastCheck || 'Last check';
            element.title = iso
                ? `${element.dataset.titleBase} — ${label}: ${new Date(iso).toLocaleString()}`
                : element.dataset.titleBase;
            if (element.hasAttribute('aria-label')) { element.setAttribute('aria-label', element.title); }
        }

        function setGlyph(tone) {
            const glyph = checkButton?.querySelector('[data-dlux-ops-glyph]');
            if (!glyph) { return; }
            glyph.className = `bi ${TONE_GLYPH[tone] || 'bi-arrow-clockwise'}`;
            ['ok', 'warn', 'fail'].forEach((name) => checkButton.classList.toggle(`is-${name}`, tone === name));
        }

        function renderNotice() {
            if (!noticeEl) { return; }
            const behind = state.composer_behind;
            const template = behind && (behind.ops_blocked || updateRefused()
                ? labels.labelComposerBehindHost
                : labels.labelComposerBehindCard);
            const bare = (value) => String(value || '').replace(/^v/, '');
            const resident = state.resident || {};
            const unknown = Boolean(resident.checked_at) && !resident.checked;
            let text = '';
            if (resident.update_unmoved) {
                text = (labels.labelComposerUnmoved
                    || 'The update finished, but the Composer agent still runs v{version}. On the server, run ./start.sh agent update.')
                    .replace('{version}', bare(resident.version));
            } else if (template) {
                text = template.replace('{version}', bare(behind.version)).replace('{required}', bare(behind.required));
            } else if (unknown) {
                text = (labels.labelComposerUnknown || 'Could not check for a Composer update: {reason}')
                    .replace('{reason}', resident.detail || '');
            }
            noticeEl.textContent = text;
            noticeEl.hidden = !noticeEl.textContent;
        }

        function notesReader() {
            return window.DluxReleaseNotes || null;
        }

        function openComposerNotes(notes, version) {
            if (!notesReader() || !notes) return;
            notesReader().open({
                title: labels.labelNotesTitle || 'Composer release notes',
                version: notes.version || version,
                summary: notes.summary,
                highlights: notes.highlights,
                releaseUrl: notes.release_url,
            });
        }

        notesButton?.addEventListener('click', () => {
            const resident = state.resident || {};
            openComposerNotes(resident.notes, resident.version);
        });
        targetEl?.addEventListener('click', () => {
            const resident = state.resident || {};
            openComposerNotes(resident.published_notes, resident.published_version);
        });

        function renderRow() {
            const resident = state.resident || {};
            const version = resident.version || state.composer_version || '';
            if (versionEl) { versionEl.textContent = version ? `v${String(version).replace(/^v/, '')}` : ''; }
            const available = Boolean(resident.update_available);
            if (targetEl) {
                targetEl.hidden = !available;
                targetEl.textContent = available ? `v${String(resident.published_version || '').replace(/^v/, '')}` : '';
                const offered = available && notesReader() && notesReader().hasNotes(resident.published_notes);
                targetEl.disabled = !offered;
                if (offered) {
                    targetEl.title = targetEl.dataset.labelNotes || '';
                    targetEl.setAttribute('aria-label', `${targetEl.dataset.labelNotes || ''} v${String(resident.published_version || '').replace(/^v/, '')}`);
                } else {
                    targetEl.removeAttribute('title');
                    targetEl.removeAttribute('aria-label');
                }
            }
            if (notesButton) { notesButton.hidden = !(notesReader() && notesReader().hasNotes(resident.notes)); }
            // The target version stays visible; only the button goes when refused.
            if (updateButton) { updateButton.hidden = !(available && canManage) || updateRefused(); }
            withCheckTime(checkButton, resident.checked_at);
            withCheckTime(updateButton, resident.checked_at);
            // A tick means "checked, and there is nothing to install"; a check that
            // ran but could not read the registry says so instead of going quiet.
            const unknown = Boolean(resident.checked_at) && !resident.checked;
            setGlyph(unknown ? 'warn' : (resident.checked && !available ? 'ok' : ''));
            renderNotice();
        }

        function render(payload) {
            if (payload) { state = { ...state, ...payload }; }
            const run = state.run;
            const ours = Boolean(run && AGENT_OPERATIONS.has(run.operation));
            if (ours && !TERMINAL.has(run.status)) {
                startSpinner();
                setStatus(`${(spec(run.operation) || {}).label || run.operation}…`);
            } else {
                stopSpinner();
                setStatus(ours && run.status === 'failed' ? (run.error || 'The operation failed.') : '', true);
            }
            renderRow();
            if (checkButton) {
                const operation = spec('agent-check');
                const blocked = Boolean(operation && operation.available === false);
                const busy = Boolean(run && run.active);
                checkButton.disabled = blocked || !canManage || (busy && !spinner);
                if (blocked) { checkButton.title = operation.unavailable_reason; }
            }
        }

        async function refresh() {
            try {
                const data = await jsonRequest(root.dataset.stateUrl, { method: 'GET' });
                render(data);
                if (data.run && !TERMINAL.has(data.run.status)) {
                    schedulePoll();
                } else if (data.resident?.update_settling) {
                    schedulePoll(SETTLE_POLL_MS);
                }
            } catch (_error) {
                // A transient failure must not wipe what is already rendered.
            }
        }

        function schedulePoll(delay = 2000) {
            window.clearTimeout(pollTimer);
            pollTimer = window.setTimeout(() => { if (!scope.signal.aborted) refresh(); }, delay);
        }

        async function run(operation, extra) {
            const body = new FormData();
            body.append('operation', operation);
            Object.entries(extra || {}).forEach(([key, value]) => body.append(key, value));
            startSpinner();
            const data = await jsonRequest(root.dataset.runUrl, { method: 'POST', body });
            render({ run: data.run });
            schedulePoll();
        }

        checkButton?.addEventListener('click', () => {
            run('agent-check').catch((exc) => { stopSpinner(); setStatus(exc.message, true); });
        });
        updateButton?.addEventListener('click', () => {
            if (typeof window.dluxConfirmPassword !== 'function') { return; }
            window.dluxConfirmPassword({
                title: (spec('agent-update') || {}).label || labels.labelAgentUpdate || 'Update the Composer agent',
                description: labels.labelAgentUpdateNote || '',
                confirmLabel: labels.labelAgentUpdate || 'Update',
                requirePassword: true,
                allowRecent: true,
                icon: 'bi-arrow-down-circle',
                onConfirm: (password) => run('agent-update', { current_password: password })
                    .catch((exc) => { stopSpinner(); throw exc; }),
            });
        });

        refresh();
    }

    function boot() {
        window.DluxDom.component('[data-dlux-ops]', init);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
}());
