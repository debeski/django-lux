(function () {
    'use strict';

    const TERMINAL = new Set(['completed', 'failed', 'rolled_back']);
    const PROGRESS = {
        queued: 3,
        checking: 8,
        downloading: 12,
        verifying: 22,
        staging: 32,
        preflight: 42,
        backing_up: 52,
        // From here Composer works and reports steps of its own (STAGES).
        applying: 58,
        maintenance: 60,
        migrating: 68,
        collecting_static: 78,
        switching: 86,
        restarting: 92,
        verifying_health: 96,
        completed: 100,
        failed: 100,
        rolled_back: 100,
    };
    // What Composer is doing while the run is `applying`. A name that is not here
    // means that it is done and the worker has still to say so.
    const STAGES = {
        downloading: 59,
        checking: 62,
        verifying: 64,
        backing_up: 65,
        staging: 67,
        switching: 72,
        restarting: 78,
        verifying_health: 88,
        rolling_back: 92,
        finishing: 97,
    };

    const IMAGE_ICONS = ['bi-arrow-clockwise', 'bi-arrow-down-circle-fill', 'bi-box-seam', 'bi-check-circle-fill',
        'bi-exclamation-triangle-fill', 'bi-hdd'];

    /** An update that failed and that Composer undid: the earlier version runs again. */
    function undone(run) {
        return run.action === 'apply' && run.status === 'rolled_back';
    }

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
        const payload = await response.json().catch(() => ({}));
        if (!response.ok || payload.ok === false) {
            throw new Error(payload.error || payload.message || `Request failed (${response.status})`);
        }
        return payload;
    }

    function initialize(root, scope) {
        // Nothing asks again once the card has left the page.
        const later = (callback, delay) => window.setTimeout(() => {
            if (!scope.signal.aborted) callback();
        }, delay);
        const active = root.querySelector('[data-dlux-update-active]');
        const latest = root.querySelector('[data-dlux-update-latest]');
        const checkButton = root.querySelector('[data-dlux-update-check]');
        const reviewButton = root.querySelector('[data-dlux-update-review]');
        const imageButton = root.querySelector('[data-dlux-update-image]');
        const imageCheckButton = root.querySelector('[data-dlux-image-check]');
        const rollbackButton = root.querySelector('[data-dlux-update-rollback]');
        const appVersionEl = root.querySelector('[data-dlux-app-version]');
        const wheelTargetEl = root.querySelector('[data-dlux-wheel-target]');
        const imageTargetEl = root.querySelector('[data-dlux-image-target]');
        const imageNameEl = root.querySelector('[data-dlux-image-name]');
        const imageDigestEl = root.querySelector('[data-dlux-image-digest]');
        const imageOkEl = root.querySelector('[data-dlux-image-ok]');
        const rootRunStatus = root.querySelector('[data-dlux-update-run-status]');
        const policyNote = root.querySelector('[data-dlux-update-policy-note]');
        const degradedNote = root.querySelector('[data-dlux-update-degraded]');
        const degradedReason = root.querySelector('[data-dlux-update-degraded-reason]');
        const heldNote = root.querySelector('[data-dlux-update-held]');
        // What the installed release said about itself. Its own control, because
        // the review modal is about the release you have NOT installed yet.
        const notesButton = root.querySelector('[data-dlux-release-notes]');
        // Remember each icon's own wording before a time is appended to it, or
        // every render would append another one.
        [checkButton, reviewButton, imageOkEl, imageButton, imageCheckButton].forEach((element) => {
            if (element && element.dataset.titleBase === undefined) {
                element.dataset.titleBase = element.title || '';
            }
        });
        const modalElement = document.getElementById('dluxUpdateReviewModal');
        const modal = modalElement && window.bootstrap ? new window.bootstrap.Modal(modalElement) : null;
        const error = modalElement?.querySelector('[data-dlux-update-error]');
        const password = modalElement?.querySelector('[name="current_password"]');
        const passwordWrap = modalElement?.querySelector('[data-dlux-update-password-wrap]');
        let askingPassword = true;
        // Left out while it was typed in the last ten minutes; a refusal brings it back.
        function askPassword(asking) {
            askingPassword = asking || !passwordWrap;
            if (passwordWrap) passwordWrap.hidden = !askingPassword;
            password.disabled = !askingPassword;
        }
        function refuse(requestError) {
            showError(requestError.message);
            submit.disabled = false;
            if (askingPassword) return;
            askPassword(true);
            password.focus();
        }
        const reviewPanel = modalElement?.querySelector('[data-dlux-update-review-panel]');
        const progressPanel = modalElement?.querySelector('[data-dlux-update-progress-panel]');
        const progress = modalElement?.querySelector('[data-dlux-update-progress]');
        const progressBar = modalElement?.querySelector('[data-dlux-update-progress-bar]');
        const progressStatus = modalElement?.querySelector('[data-dlux-update-progress-status]');
        const progressTitle = modalElement?.querySelector('[data-dlux-update-progress-title]');
        const progressLog = modalElement?.querySelector('[data-dlux-update-progress-log]');
        // One element per line, each with its own direction: the log mixes the
        // site's language with Composer's English output, and a single RTL block
        // moves an English line's punctuation to the wrong end.
        function renderProgressLog(text) {
            if (!progressLog) return;
            const rows = String(text || '').split('\n').map((line) => {
                const row = document.createElement('div');
                row.dir = 'auto';
                row.textContent = line || '\u00a0';
                return row;
            });
            progressLog.replaceChildren(...rows);
            progressLog.scrollTop = progressLog.scrollHeight;
        }
        const failureDetail = modalElement?.querySelector('[data-dlux-update-failure]');
        const failureText = modalElement?.querySelector('[data-dlux-update-failure-text]');
        // How far one run came and in which step, and the log the site itself last sent.
        const shown = { token: '', percent: 0, step: '', log: '' };
        const warningsBox = modalElement?.querySelector('[data-dlux-update-warnings]');
        const warningsList = modalElement?.querySelector('[data-dlux-update-warnings-list]');
        const submit = modalElement?.querySelector('[data-dlux-update-submit]');
        const failedWarning = modalElement?.querySelector('[data-dlux-update-failed-warning]');
        const failedAck = modalElement?.querySelector('[data-dlux-update-failed-ack]');
        const failedText = modalElement?.querySelector('[data-dlux-update-failed-text]');
        const schemaNote = modalElement?.querySelector('[data-dlux-update-schema-note]');
        const skipButton = modalElement?.querySelector('[data-dlux-update-skip]');
        const modalRecheckButton = modalElement?.querySelector('[data-dlux-update-recheck]');
        // Release channel and check interval are set once and then left alone,
        // and a slider next to the rows is easy to nudge by accident — they
        // live in the panel's own disclosure, outside this card. Fall back to
        // the card itself for a project template that still keeps them there.
        const settings = document.querySelector('[data-dlux-update-settings]') || root;
        const skippedWrap = settings.querySelector('[data-dlux-skipped-wrap]');
        const skippedList = settings.querySelector('[data-dlux-skipped-list]');
        const channelWrap = settings.querySelector('[data-dlux-channel-wrap]');
        const channelToggle = settings.querySelector('[data-dlux-channel-toggle]');
        const channelNote = settings.querySelector('[data-dlux-channel-note]');
        // A slider, not a list: the choices are one ordered scale, and the
        // labels are the only thing that makes 1440 read as "24 h".
        const intervalRange = settings.querySelector('[data-dlux-interval-range]');
        const intervalValue = settings.querySelector('[data-dlux-interval-value]');
        const intervalTicks = settings.querySelector('[data-dlux-interval-ticks]');
        const dismissButtons = modalElement?.querySelectorAll('[data-bs-dismiss="modal"]') || [];
        const dismissAction = modalElement?.querySelector('[data-dlux-update-dismiss]');
        const dismissActionLabel = dismissAction ? dismissAction.textContent : '';
        // While a durable inline update (apply/rollback) is running, the progress
        // dialog must not be dismissable: losing sight of an in-flight migration or
        // health check is dangerous. Bootstrap's hide event is cancelable, so we
        // veto Esc / backdrop / dismiss-button closes while locked, and release them
        // the moment the run reaches a terminal state.
        let modalLocked = false;
        function setModalLocked(locked) {
            modalLocked = Boolean(locked);
            dismissButtons.forEach((button) => { button.disabled = modalLocked; });
        }
        modalElement?.addEventListener('hide.bs.modal', (event) => {
            if (modalLocked) { event.preventDefault(); }
        });
        // Nobody works on the update then, so there is nothing to keep the window for: it
        // says what to do and may be closed, and stays closed until the worker is back.
        const workerStopped = () => Boolean(state?.worker_stopped);
        let saidStopped = false;
        let closedOver = '';
        function showStopped(stopped) {
            if (stopped) showError(root.dataset.labelWorkerStopped || 'The task worker is not running.', false);
            else if (saidStopped) showError('');
            else return;
            saidStopped = stopped;
            if (dismissAction) dismissAction.textContent = stopped ? window.dluxString?.('btn_close', 'Close') || 'Close' : dismissActionLabel;
        }
        // Closing the dialog after an update that changed the release reloads the
        // page: its rows were rendered by the previous release (the backup row
        // only server-side) and its scripts and styles are the previous release's.
        let reloadOnClose = false;
        modalElement?.addEventListener('hidden.bs.modal', () => {
            if (windowOf === 'run' && workerStopped()) closedOver = shown.token;
            windowOf = '';
            if (reloadOnClose) window.location.reload();
        });
        let state = null;
        let currentAction = 'apply';
        let runUrl = '';
        let pollTimer = null;
        let statePollTimer = null;
        let lastTerminalNotice = '';
        let trackedRunToken = '';
        let rootStatusTimer = null;
        let shownCheckError = '';
        let checkHandle = null;
        let checkBusy = false;
        let checkToken = '';
        let pollInFlight = false;
        let reopenReviewAfterCheck = false;
        // Image-level (full container) update: not a DluxUpdateRun, so it is
        // tracked via the state endpoint's `image_update` object rather than a
        // run_url. The recreate takes this page into maintenance, so tracking is
        // best-effort (poll until the connection drops; the final state shows on
        // the next successful load).
        let imageUpdate = null;
        let imageStatePollTimer = null;
        let lastImageNotice = '';
        // Image updates recreate `web`, so once it goes down the web state API is
        // unreachable. Instead we track the update via the proxy-served deploy
        // status/log (written by composer to the shared volume, served by the
        // proxy which stays up) — so the modal keeps showing progress without a
        // refresh, and returns the user here on completion.
        const deployStatusUrl = root.dataset.deployStatusUrl || '/_update/status.json';
        const deployLogUrl = root.dataset.deployLogUrl || '/_update/log.txt';
        const DEPLOY_PCT = { preparing: 8, starting: 12, pulling: 38, recreating: 62, migrating: 84, restarting: 72, ready: 100, failed: 100 };
        const DEPLOY_LABEL = {
            preparing: 'Preparing the update', starting: 'Starting', pulling: 'Downloading the new image',
            recreating: 'Starting the new version', migrating: 'Updating the database',
            restarting: 'Restarting the site', ready: 'Finishing', failed: 'Update operation failed',
        };
        // The page names the steps in its language: data-image-stage-<step>.
        Object.keys(DEPLOY_LABEL).forEach((step) => {
            DEPLOY_LABEL[step] = root.getAttribute(`data-image-stage-${step}`) || DEPLOY_LABEL[step];
        });
        const DEPLOY_INPROG = { preparing: 1, starting: 1, pulling: 1, recreating: 1, migrating: 1, restarting: 1 };
        let imgStarted = 0;
        let imgSawProgress = false;
        let imgSaid = '';
        let imgQuietSince = 0;
        // What the open window is about: 'review', 'run' (an inline update or rollback) or
        // 'image'. Only that one writes to it; a closed window belongs to nobody.
        let windowOf = '';
        const aboutImage = () => windowOf === 'image' || (windowOf === 'review' && currentAction === 'image');
        let imagePhaseShown = false;

        function imageActive(iu) {
            return Boolean(iu && iu.active);
        }

        function hasWheelUpdate(nextState) {
            const s = nextState || state || {};
            return Boolean(
                s.latest_compatible && s.latest_version &&
                s.latest_version !== s.active_version
            );
        }

        function imageStatusLabel(status, deployStatus) {
            const base = {
                pending: 'Image update queued…',
                backing_up: 'Creating pre-update backup…',
                awaiting_recreate: 'Updating containers…',
                completed: 'Image update completed.',
                failed: 'Image update failed.',
            }[status] || status || '';
            if (status === 'awaiting_recreate' && deployStatus) {
                const phase = {
                    starting: 'starting', pulling: 'pulling new image…',
                    recreating: 'recreating containers…', migrating: 'running migrations…',
                    ready: 'finishing…', failed: 'failed',
                }[deployStatus];
                if (phase) return `Updating — ${phase}`;
            }
            return base;
        }

        /** `base — Last check: <time>`, or `base` when nothing has checked yet. With a
            `reason` it is a DjangoLux tooltip, for the keyboard too. A finger opens it only where
            the control is off: elsewhere a tap acts, and the note under the rows has the reason. */
        function withCheckTime(element, base, iso, reason = '') {
            if (!element) return;
            const checked = iso ? `${root.dataset.labelLastCheck || 'Last check'}: \u2068${fmtTime(iso)}\u2069` : '';
            const text = reason ? [`${base}.`, reason, checked].filter(Boolean).join(' ')
                : [base, checked].filter(Boolean).join(' — ');
            if (reason) {
                element.dataset.dluxTooltip = text;
                element.removeAttribute('title');
            } else {
                delete element.dataset.dluxTooltip;
                element.title = text;
            }
            if (element.hasAttribute('aria-label')) element.setAttribute('aria-label', text);
        }

        /** The state of the image row, on its check button or on the icon of a reader who may
            not check. Switched off it still takes the focus, so that its reason can be read. */
        function showImageStatus(element, { tone, icon, text, reason }, iso) {
            if (!element) return;
            const glyph = element === imageOkEl ? element : element.querySelector('[data-dlux-check-glyph]');
            if (glyph) IMAGE_ICONS.forEach((name) => glyph.classList.toggle(name, name === icon));
            element.classList.toggle('is-ok', tone === 'ok');
            element.classList.toggle('dlux-upd-ic--warn', tone === 'warn');
            element.classList.toggle('is-off', tone === 'off');
            // While it spins the attribute is the loading button's.
            if (!element.classList.contains('dlux-btn--loading')) {
                if (tone === 'off') element.setAttribute('aria-disabled', 'true');
                else element.removeAttribute('aria-disabled');
            }
            if (element === imageOkEl) {
                if (tone === 'off') element.tabIndex = 0;
                else element.removeAttribute('tabindex');
            }
            withCheckTime(element, text || element.dataset.titleBase, iso, reason);
        }

        /** `→ v2.5.0` at the end of a row, or nothing without a `version`. */
        function showTarget(element, version, title = '') {
            if (!element) return;
            const target = String(version || '').trim();
            element.hidden = !target;
            if (!target) return;
            element.textContent = '→ ' + (target.startsWith('sha256:') ? shortDigest(target) : `v${target.replace(/^v/, '')}`);
            if (title) element.title = title;
        }

        function fmtTime(iso) {
            if (!iso) return '—';
            const d = new Date(iso);
            return isNaN(d.getTime()) ? '—' : d.toLocaleString();
        }
        function shortDigest(digest) {
            if (!digest) return '';
            return 'sha256:' + String(digest).replace(/^sha256:/, '').slice(0, 12);
        }
        function shortImageName(ref) {
            // "example/shop:latest" -> "example/shop"
            if (!ref) return '';
            return String(ref).split('@')[0].replace(/:[^/:]+$/, '');
        }

        // Check controls spin via the shared loading-button helper while the
        // PyPI check is in flight (replacing the old root status line).
        function startCheckSpinner(button) {
            if (checkBusy) return;
            checkBusy = true;
            const target = button || checkButton;
            if (target && window.DluxLoadingButton) {
                checkHandle = window.DluxLoadingButton.start(target);
            } else if (target) {
                target.disabled = true;
            }
        }
        function stopCheckSpinner() {
            if (checkHandle) { checkHandle.stop(); checkHandle = null; }
            checkBusy = false;
            render(state);
        }

        function restoreReviewActionState() {
            if (!reviewPanel || reviewPanel.hidden || !submit) return;
            const ackRequired = failedWarning && !failedWarning.classList.contains('d-none');
            const blocked = schemaNote && schemaNote.classList.contains('alert-danger') && !schemaNote.classList.contains('d-none');
            submit.disabled = Boolean(blocked || (ackRequired && failedAck && !failedAck.checked));
            if (skipButton) skipButton.disabled = false;
            if (modalRecheckButton) modalRecheckButton.disabled = false;
        }

        // A Composer-floor refusal arrives as a code and its values, and an
        // unanswered check as a code, so both are worded in the reader's
        // language; any other check error is shown as is.
        function checkErrorText(state) {
            const params = state.last_check_error_params || {};
            if (state.last_check_error_code === 'no_answer') {
                return root.dataset.labelCheckNoAnswer || state.last_check_error;
            }
            if (state.last_check_error_code === 'no_report') {
                return root.dataset.labelCheckNoReport || state.last_check_error;
            }
            const template = root.dataset.labelComposerFloorError || '';
            if (state.last_check_error_code !== 'composer_floor' || !template) return state.last_check_error;
            return ['release', 'requires', 'running'].reduce(
                (text, key) => text.split(`{${key}}`).join(String(params[key] || '')),
                template,
            );
        }

        /** The progress panel's heading follows the run: in progress, completed or failed. */
        function setProgressTitle(outcome) {
            if (!progressTitle) return;
            const text = {
                failed: root.dataset.labelFailed,
                undone: root.dataset.labelUndone,
                completed: root.dataset.labelCompleted,
            }[outcome] || root.dataset.labelRunning;
            if (text) progressTitle.textContent = text;
        }

        function setRootStatus(message, clearAfter = 0) {
            if (!rootRunStatus) return;
            window.clearTimeout(rootStatusTimer);
            rootRunStatus.textContent = message || '';
            rootRunStatus.hidden = !message;
            if (message && clearAfter > 0) {
                rootStatusTimer = later(() => setRootStatus(''), clearAfter);
            }
        }

        function showError(message, notify = true) {
            if (error) {
                error.textContent = message || '';
                error.hidden = !message;
            }
            setRootStatus(message);
            // An open window shows it already.
            if (notify && message && window.showToast && !modalElement?.classList.contains('show')) {
                window.showToast(message, 'error');
            }
        }

        // A refused choice on the card itself: its line, and a notice.
        function sayRefused(exc) {
            const message = exc.message || 'Request failed';
            setRootStatus(message, 8000);
            if (window.showToast) window.showToast(message, 'error');
        }

        function showProgress(run) {
            if (!modal || !run || !['apply', 'rollback'].includes(run.action)) return;
            if (closedOver === run.token && workerStopped()) return;
            closedOver = '';
            windowOf = 'run';
            const terminal = TERMINAL.has(run.status);
            const stage = terminal || !run.stage ? '' : (run.stage in STAGES ? run.stage : 'finishing');
            if (shown.token !== run.token) {
                Object.assign(shown, { token: run.token, percent: 0, step: '', log: '' });
                if (failureDetail) failureDetail.hidden = true;
                showError(''); // Why this page's own request was refused, for one.
            }
            // Two sources tell where the run is, and one of them can be behind: older news changes nothing.
            const reached = (stage ? STAGES[stage] : PROGRESS[run.status]) ?? 5;
            if (reached >= shown.percent) Object.assign(shown, { percent: reached, step: stage || run.status });
            const percent = shown.percent;
            reviewPanel.hidden = true;
            progressPanel.hidden = false;
            submit.hidden = true;
            password.disabled = true;
            // The re-check and skip actions belong to the review panel only; hide
            // them once the run is underway (they live in the shared footer).
            if (modalRecheckButton) modalRecheckButton.classList.add('d-none');
            if (skipButton) skipButton.classList.add('d-none');
            setModalLocked(!terminal && !workerStopped());
            // On a successful finish, turn the lone "Cancel" into a clear green
            // "Finish" so the result reads as success (not a dismissable error).
            const succeeded = terminal && run.status !== 'failed' && !undone(run);
            if (dismissAction && succeeded) {
                dismissAction.textContent = root.dataset.labelFinish || dismissActionLabel;
                dismissAction.classList.remove('btn-secondary');
                dismissAction.classList.add('btn-success');
            }
            if (succeeded || undone(run)) reloadOnClose = true;
            const outcome = succeeded ? 'completed' : (undone(run) ? 'undone' : (terminal ? 'failed' : 'running'));
            const step = root.dataset[`stage${shown.step.replace(/(?:^|_)(\w)/g, (_m, c) => c.toUpperCase())}`];
            const label = {
                completed: root.dataset.labelCompleted, undone: root.dataset.labelUndone, failed: root.dataset.labelFailed,
            }[outcome] || step || root.dataset.labelRunning || run.status;
            if (progress) {
                progress.setAttribute('aria-valuenow', String(percent));
                progress.setAttribute('aria-valuetext', label);
            }
            if (progressBar) {
                progressBar.style.width = `${percent}%`;
                progressBar.classList.toggle('progress-bar-animated', !terminal);
                progressBar.classList.toggle('bg-danger', run.status === 'failed');
                progressBar.classList.toggle('bg-warning', undone(run));
                progressBar.classList.toggle('bg-success', succeeded);
            }
            setProgressTitle(outcome);
            // The heading says how it ended.
            if (progressStatus) {
                progressStatus.textContent = terminal ? (succeeded ? `${percent}%` : '')
                    : `\u2068${label}\u2069 · ${percent}%`;
            }
            // Only the run's own address sends it, to those who may start an update.
            const detail = run.report?.composer_detail;
            if (failureDetail && detail) {
                failureText.textContent = String(detail);
                failureDetail.hidden = false;
            }
            if (typeof run.progress_log === 'string') {
                renderProgressLog([run.progress_log, ...(run.stage_log || [])].filter(Boolean).join('\n'));
            }
            modal.show();
        }

        function showImageStarted() {
            if (!modal) return;
            windowOf = 'image';
            showError('');
            reviewPanel.hidden = true;
            progressPanel.hidden = false;
            submit.hidden = true;
            if (password) password.disabled = true;
            if (modalRecheckButton) modalRecheckButton.classList.add('d-none');
            if (skipButton) skipButton.classList.add('d-none');
            // Locked like an inline run: the update owns the page until web is
            // back on the new image. Unlocked by showImageFinished().
            setModalLocked(true);
            reloadOnClose = false;
            if (dismissAction) {
                dismissAction.textContent = dismissActionLabel;
                dismissAction.classList.remove('btn-success');
                dismissAction.classList.add('btn-secondary');
            }
            if (progressLog) progressLog.replaceChildren();
            renderDeployWarnings([]);
            setProgressTitle('running');
            if (progressBar) {
                progressBar.style.width = '4%';
                progressBar.classList.add('progress-bar-animated');
                progressBar.classList.remove('bg-danger', 'bg-success', 'bg-warning');
            }
            if (progressStatus) progressStatus.textContent = root.dataset.labelImageStarted || 'Image update started.';
            if (typeof imageUpdate?.progress_log === 'string') renderProgressLog(imageUpdate.progress_log);
            modal.show();
        }

        // The update is over once DjangoLux on the new container says so, not
        // when Composer writes `ready`: web lowers the maintenance flag only after
        // that, so reloading on `ready` landed on the maintenance page.
        function showImageFinished() {
            finishImageNotice();
            if (windowOf !== 'image') return;
            setModalLocked(false);
            // Somebody else's update came after this one, whose end nobody tells: show the
            // page as it is now, unless the window already gives the reason.
            if (!imageUpdate) {
                if (!progressBar?.classList.contains('bg-danger')) window.location.reload();
                return;
            }
            const succeeded = imageUpdate?.status === 'completed';
            if (progressBar) progressBar.style.width = '100%';
            if (dismissAction && succeeded) {
                dismissAction.textContent = root.dataset.labelFinish || dismissActionLabel;
                dismissAction.classList.remove('btn-secondary');
                dismissAction.classList.add('btn-success');
            }
            if (succeeded) reloadOnClose = true;
        }

        // The state answer only carries an active image update; the one that ended is
        // the card's last_update, matched to the update this page followed.
        function takeImageUpdate(payload) {
            const tracked = imageUpdate;
            const last = payload.state.image?.last_update;
            imageUpdate = payload.image_update || null;
            if (!imageUpdate && last && (!tracked?.token || last.token === tracked.token)) {
                imageUpdate = { ...(tracked || {}), ...last, active: false };
            }
        }

        async function awaitImageCompletion() {
            let payload = null;
            const tracked = imageUpdate;
            try {
                payload = await jsonRequest(root.dataset.stateUrl, { method: 'GET' });
            } catch (_error) { /* web still recreating or behind maintenance */ }
            // Another update was started from here meanwhile; it follows itself.
            if (tracked?.token && imageUpdate?.token && imageUpdate.token !== tracked.token) return;
            if (!payload) { scheduleImagePoll(); return; }
            // An answer without a state is the sign-in page: the session ended meanwhile.
            if (!payload.state) { window.location.reload(); return; }
            takeImageUpdate(payload);
            if (imageActive(imageUpdate)) {
                state = payload.state;
                showStopped(workerStopped());
                if (windowOf === 'image') setModalLocked(!workerStopped());
                scheduleImagePoll();
                return;
            }
            render(payload.state, payload.run);
            showImageFinished();
        }

        // Composer's deploy-status `warnings`: already redacted, one line each.
        function renderDeployWarnings(warnings) {
            if (!warningsBox || !warningsList) return;
            const items = Array.isArray(warnings) ? warnings.filter((item) => typeof item === 'string' && item) : [];
            warningsList.replaceChildren(...items.map((item) => {
                const li = document.createElement('li');
                li.textContent = item;
                return li;
            }));
            warningsBox.hidden = items.length === 0;
        }

        function finishImageNotice() {
            if (!imageUpdate || imageActive(imageUpdate)) return;
            const terminal = imageUpdate.status === 'completed' || imageUpdate.status === 'failed';
            if (!terminal) return;
            const succeeded = imageUpdate.status === 'completed';
            const warnings = Array.isArray(imageUpdate.warnings) ? imageUpdate.warnings : [];
            const warned = succeeded && warnings.length > 0;
            const completedLabel = warned
                ? (root.dataset.labelImageCompletedWarnings || 'Image update completed with warnings')
                : (root.dataset.labelCompleted || 'Completed');
            if (lastImageNotice !== imageUpdate.token && window.showToast) {
                lastImageNotice = imageUpdate.token;
                window.showToast(
                    succeeded ? completedLabel : (imageUpdate.error || root.dataset.labelFailed || 'Failed'),
                    succeeded ? (warned ? 'warning' : 'success') : 'error',
                );
            }
            if (windowOf === 'image') {
                setProgressTitle(succeeded ? 'completed' : 'failed');
                if (progressBar) {
                    progressBar.classList.remove('progress-bar-animated');
                    progressBar.classList.toggle('bg-success', succeeded && !warned);
                    progressBar.classList.toggle('bg-warning', warned);
                    progressBar.classList.toggle('bg-danger', !succeeded);
                }
                if (progressStatus) {
                        progressStatus.textContent = succeeded
                        ? (warned || root.dataset.labelCompleted ? completedLabel : imageStatusLabel(imageUpdate.status))
                        : (imageUpdate.error ? String(imageUpdate.error) : (root.dataset.labelFailed || imageStatusLabel(imageUpdate.status)));
                }
                renderDeployWarnings(warnings);
            }
        }

        function scheduleImagePoll() {
            window.clearTimeout(imageStatePollTimer);
            imageStatePollTimer = later(pollImageState, 2000);
        }

        function renderDeployProgress(doc, logText) {
            if (windowOf !== 'image') return;
            const st = doc && typeof doc.status === 'string' ? doc.status : '';
            const pct = st ? (DEPLOY_PCT[st] != null ? DEPLOY_PCT[st] : 100) : 4;
            setProgressTitle(st === 'failed' ? 'failed' : 'running');
            if (progressBar) {
                progressBar.style.width = `${pct}%`;
                progressBar.classList.toggle('progress-bar-animated', st !== 'failed');
                progressBar.classList.toggle('bg-danger', st === 'failed');
            }
            if (progressStatus) {
                progressStatus.textContent = st === 'failed' && doc && doc.error
                    ? String(doc.error)
                    : (DEPLOY_LABEL[st] || root.dataset.labelImageStarted || 'Updating…');
            }
            if (logText) renderProgressLog(logText);
            renderDeployWarnings(doc && doc.warnings);
        }

        // Whether the status file is about this update, by the token Composer writes
        // into it; null when the file or the page has none.
        function isOwnDeploy(doc) {
            if (!doc?.request_token || !imageUpdate?.token) return null;
            return String(doc.request_token) === String(imageUpdate.token);
        }

        // Poll the proxy-served deploy status/log (works whether or not web is up).
        async function pollImageState() {
            if (!imgStarted) imgStarted = imgQuietSince = Date.now();
            let doc = null;
            let logText = '';
            try {
                const response = await fetch(deployStatusUrl, { headers: { Accept: 'application/json' }, cache: 'no-store' });
                if (response.ok) doc = await response.json();
            } catch (_error) { /* web/proxy briefly unreachable — keep polling */ }
            try {
                const logResponse = await fetch(deployLogUrl, { cache: 'no-store' });
                if (logResponse.ok) logText = (await logResponse.text()).trim();
            } catch (_error) { /* no console yet */ }

            // The file keeps the end of the last update until this one writes to it, and an
            // inline update or a service restart writes to it too. Composer names the
            // request in every failure of an image update.
            const own = isOwnDeploy(doc);
            const inline = doc?.kind === 'inline' || doc?.kind === 'package';
            if (inline || own === false || (doc?.status === 'failed' && !own)) {
                doc = null;
                logText = '';
            }
            const settled = own || imgSawProgress || Date.now() - imgStarted > 20000;
            const st = doc && typeof doc.status === 'string' ? doc.status : '';
            if (DEPLOY_INPROG[st]) imgSawProgress = true;
            const said = st && `${st} ${doc.updated_at}`;
            if (said !== imgSaid) {
                imgSaid = said;
                imgQuietSince = Date.now();
            }
            renderDeployProgress(doc, logText);

            // The card follows once DjangoLux has closed the update too.
            if (st === 'failed' && windowOf === 'image') setModalLocked(false);
            // An update that ends before Composer starts leaves no word in the file, so
            // a quiet file means: ask DjangoLux. It answers "still running" just as well.
            if (st === 'failed' || (st === 'ready' && settled) || Date.now() - imgQuietSince > 20000) {
                await awaitImageCompletion();
                return;
            }
            scheduleImagePoll();
        }

        async function postSkip(version, unskip) {
            version = String(version || '').trim();
            if (!root.dataset.skipUrl || !version) { return; }
            const body = new FormData();
            body.append('version', version);
            if (unskip) { body.append('unskip', 'true'); }
            try {
                await jsonRequest(root.dataset.skipUrl, { method: 'POST', body });
                // Close the review modal via its dismiss control (the codebase
                // avoids calling the Bootstrap instance's hide directly).
                if (!unskip && dismissButtons && dismissButtons[0]) { dismissButtons[0].click(); }
                await refreshState();
            } catch (exc) {
                sayRefused(exc);
            }
        }

        // The channel is a persistent preference, not an action: flipping it
        // installs nothing, it decides what the NEXT check may offer. Web mounts
        // the runtime volume read-only, so the worker publishes the change; until
        // it acknowledges, the switch shows the requested state and says it is
        // pending rather than pretending it has already taken effect.
        async function postChannel(wantBeta) {
            if (!root.dataset.channelUrl) { return; }
            const body = new FormData();
            body.append('channel', wantBeta ? 'beta' : 'stable');
            if (channelToggle) { channelToggle.disabled = true; }
            try {
                const data = await jsonRequest(root.dataset.channelUrl, { method: 'POST', body });
                render(data && data.state);
                await refreshState();
            } catch (exc) {
                // Put the switch back where it was: the request did not land.
                if (channelToggle && state) { channelToggle.checked = state.update_channel === 'beta'; }
                sayRefused(exc);
            } finally {
                if (channelToggle) { channelToggle.disabled = root.dataset.canManage !== 'true'; }
            }
        }

        if (channelToggle) {
            channelToggle.addEventListener('change', () => postChannel(channelToggle.checked));
        }

        // How often Composer checks, published by the worker like the channel.
        async function postInterval(minutes) {
            if (!root.dataset.intervalUrl) { return; }
            const body = new FormData();
            body.append('minutes', String(minutes));
            if (intervalRange) { intervalRange.disabled = true; }
            try {
                const data = await jsonRequest(root.dataset.intervalUrl, { method: 'POST', body });
                render(data && data.state);
            } catch (exc) {
                if (intervalRange && state) { setRangeTo(state.check_interval_minutes); }
                sayRefused(exc);
            } finally {
                if (intervalRange) { intervalRange.disabled = root.dataset.canManage !== 'true'; }
            }
        }

        function intervalChoices() {
            const choices = (state && state.check_interval_choices) || [];
            return Array.isArray(choices) ? choices : [];
        }

        function setRangeTo(minutes) {
            const index = intervalChoices().indexOf(Number(minutes));
            if (intervalRange && index >= 0) { intervalRange.value = String(index); }
            if (intervalValue) { intervalValue.textContent = intervalLabel(Number(minutes)); }
        }

        if (intervalRange) {
            // Dragging updates the label live; only releasing it saves, so a
            // drag across the scale is one request, not one per stop.
            intervalRange.addEventListener('input', () => {
                const minutes = intervalChoices()[Number(intervalRange.value)];
                if (minutes && intervalValue) { intervalValue.textContent = intervalLabel(minutes); }
            });
            intervalRange.addEventListener('change', () => {
                const minutes = intervalChoices()[Number(intervalRange.value)];
                if (minutes) { postInterval(minutes); }
            });
        }

        function intervalLabel(minutes) {
            const hours = minutes / 60;
            if (minutes >= 60 && Number.isInteger(hours)) {
                return (root.dataset.labelIntervalHours || '{n} h').replace('{n}', String(hours));
            }
            return (root.dataset.labelIntervalMinutes || '{n} min').replace('{n}', String(minutes));
        }

        function renderInterval() {
            const choices = intervalChoices();
            if (!intervalRange || !state || !choices.length) { return; }
            if (intervalRange.max !== String(choices.length - 1)) {
                intervalRange.max = String(choices.length - 1);
                if (intervalTicks) {
                    intervalTicks.innerHTML = '';
                    choices.forEach((minutes, index) => {
                        const tick = document.createElement('option');
                        tick.value = String(index);
                        tick.label = intervalLabel(minutes);
                        intervalTicks.appendChild(tick);
                    });
                }
            }
            if (document.activeElement !== intervalRange) {
                setRangeTo(state.check_interval_minutes);
            }
        }

        function renderChannel() {
            if (!channelWrap || !state) { return; }
            channelWrap.hidden = false;
            const pending = String(state.channel_pending || '');
            const effective = pending || String(state.update_channel || 'stable');
            if (channelToggle && document.activeElement !== channelToggle) {
                channelToggle.checked = effective === 'beta';
            }
            if (!channelNote) { return; }
            if (state.channel_error) {
                channelNote.textContent = state.channel_error;
            } else if (pending) {
                channelNote.textContent = (root.dataset.labelChannelPending
                    || 'Pending: the update worker applies this shortly.');
            } else if (effective === 'beta') {
                channelNote.textContent = (root.dataset.labelChannelBeta
                    || 'Prereleases are eligible. Turning this off never downgrades an installed beta.');
            } else {
                channelNote.textContent = '';
            }
        }

        function renderSkipped(versions) {
            if (!skippedWrap || !skippedList) { return; }
            const list = Array.isArray(versions) ? versions.filter(Boolean) : [];
            skippedList.innerHTML = '';
            if (!list.length) { skippedWrap.classList.add('d-none'); return; }
            const canManage = root.dataset.canManage === 'true';
            const unskipLabel = root.dataset.labelUnskip || 'Un-skip';
            list.forEach((version) => {
                const chip = document.createElement('span');
                chip.className = 'dlux-upd-skip-chip';
                // The version opens what is kept about it: when it was skipped and its notes.
                const label = document.createElement('button');
                label.type = 'button';
                label.className = 'dlux-upd-skip-version';
                label.textContent = 'v' + String(version).replace(/^v/, '');
                label.title = root.dataset.labelNotesSkipped || 'Skipped release';
                label.addEventListener('click', () => openSkippedNotes(version));
                chip.appendChild(label);
                if (canManage) {
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.textContent = '×';
                    btn.title = unskipLabel;
                    btn.setAttribute('aria-label', unskipLabel + ' v' + version);
                    btn.addEventListener('click', () => postSkip(version, true));
                    chip.appendChild(btn);
                }
                skippedList.appendChild(chip);
            });
            skippedWrap.classList.remove('d-none');
        }

        // An image that needs newer stack files than this deployment has is
        // listed but not offered; the server sends the code and its values.
        function stackBlockText(current) {
            if (!current || current.image_update_blocked_code !== 'stack_schema') return '';
            const params = current.image_update_blocked_params || {};
            return String(root.dataset.labelImageStackSchema || '')
                .split('{required}').join(String(params.required || ''))
                .split('{deployed}').join(String(params.deployed || ''));
        }

        // What the policy refuses: everything, or only what concerns one row ('inline' or 'image').
        function policyText(policy, row = '') {
            const data = root.dataset;
            const lines = [];
            if (policy.configured_valid === false) lines.push(data.labelPolicyInvalid);
            if (policy.policy === 'inline') lines.push(data.labelPolicyInline);
            else if (policy.policy === 'none') lines.push(data.labelPolicyNone);
            else if (policy.policy && policy.policy !== 'all') {
                lines.push(data.labelPolicyPartial);
                if (!policy.allows_inline && row !== 'image') {
                    lines.push(policy.allows_image ? data.labelPolicyWithImage : data.labelPolicyNoInline);
                }
                if (!policy.allows_image && row !== 'inline') lines.push(data.labelPolicyNoImage);
                if (!policy.allows_composer && !row) lines.push(data.labelPolicyNoComposer);
            }
            if (policy.mismatch) {
                lines.push(String(data.labelPolicyMismatch || '')
                    .replace('{web}', policy.configured || '')
                    .replace('{resident}', policy.resident || ''));
            }
            return lines.filter(Boolean).join(' ');
        }

        function renderPolicy(policy) {
            if (!policyNote) return;
            policyNote.textContent = [
                policyText(policy), policy.resident_unenforced && root.dataset.labelPolicyUnenforced, stackBlockText(state),
            ].filter(Boolean).join(' ');
            policyNote.hidden = !policyNote.textContent;
        }

        // Reconcile's reason is server text in English; the lead-in is translated.
        function renderDegraded() {
            if (degradedReason) degradedReason.textContent = state.degraded ? String(state.degraded_reason || '') : '';
            if (degradedNote) degradedNote.hidden = !state.degraded;
        }

        // The reason is Composer's own text in English, so each value is isolated
        // from the direction of the sentence around it.
        function renderHeld() {
            if (!heldNote) return;
            const template = root.dataset.labelHeld || '';
            const isolate = (value) => `\u2068${value}\u2069`;
            heldNote.textContent = (state.held_releases || []).map((entry) => template
                .split('{version}').join(isolate(entry.version))
                .split('{reason}').join(isolate(entry.reason || root.dataset.labelHeldNoReason || '—'))).join(' ');
            heldNote.hidden = !heldNote.textContent;
        }

        function render(nextState, run) {
            state = nextState || state;
            if (!state) return;
            renderDegraded();
            renderHeld();
            renderSkipped(state.skipped_versions);
            renderChannel();
            renderInterval();
            active.textContent = state.active_version ? `v${state.active_version}` : '—';
            latest.textContent = state.latest_version ? `v${state.latest_version}` : '—';
            const updateAvailable = hasWheelUpdate(state);
            // A check that FAILED still needs saying; "up to date" does not,
            // now that the row's tick says it and its tooltip says when.
            if (state.last_check_error && !run?.active) {
                shownCheckError = checkErrorText(state);
                setRootStatus(shownCheckError);
            } else if (shownCheckError) {
                // The answer arrived later and replaced the error.
                if (rootRunStatus?.textContent === shownCheckError) setRootStatus('');
                shownCheckError = '';
            }
            const imageAvailable = Boolean(state.image_update_available);
            // The deployment's update policy: the rows keep their versions and
            // targets, and lose only the buttons it refuses.
            const policy = state.update_policy || {};
            const inlineRefused = policy.allows_inline === false;
            const imageRefused = policy.allows_image === false;
            renderPolicy(policy);
            // A locally built image cannot be compared with the registry's, so it is
            // neither "up to date" nor "behind": say what it is.
            const localBuild = Boolean((state.image || {}).local_build) && !imageAvailable;
            const imgActive = imageActive(imageUpdate);
            // DjangoLux row: the check icon doubles as the status — a green
            // check when up to date, hidden when an update is available (the
            // down-arrow review icon takes its place); rollback icon if a
            // previous version exists.
            const checkedOnce = Boolean(state.last_checked_at);
            const degraded = Boolean(state.degraded);
            const fwOk = checkedOnce && !updateAvailable && !state.last_check_error && !degraded;
            // No check since the channel changed: the stored offer answers the old
            // channel, so ask for a check instead of reviewing it.
            const reviewable = updateAvailable && !inlineRefused && checkedOnce;
            // Nothing else on the page names a release that the policy keeps from the review window.
            const wheelRefused = updateAvailable && inlineRefused && checkedOnce;
            const wheelNews = wheelRefused
                ? String(root.dataset.labelWheelAvailable || '').replace('{version}', `v${state.latest_version}`) : '';
            showTarget(wheelTargetEl, wheelRefused ? state.latest_version : '', wheelNews);
            if (checkButton) {
                checkButton.hidden = reviewable;
                checkButton.classList.toggle('is-ok', fwOk);
                checkButton.classList.toggle('dlux-upd-ic--warn', degraded);
                // Looked up each time, never kept: the loading-button helper swaps
                // the icon for a spinner while a check runs and rebuilds the button
                // when it stops, so an element found at page load is a detached
                // node by the time the tick is due (the row stayed an arrow until
                // the page was reloaded).
                const checkGlyph = checkButton.querySelector('[data-dlux-check-glyph]');
                if (checkGlyph) {
                    checkGlyph.className = degraded ? 'bi bi-exclamation-triangle-fill'
                        : (fwOk ? 'bi bi-check-circle-fill' : 'bi bi-arrow-clockwise');
                }
                withCheckTime(checkButton, checkButton.dataset.titleBase, state.last_checked_at,
                    inlineRefused ? [wheelNews, policyText(policy, 'inline')].filter(Boolean).join(' ') : '');
            }
            if (reviewButton) {
                reviewButton.hidden = !reviewable;
                withCheckTime(reviewButton, reviewButton.dataset.titleBase, state.last_checked_at);
            }
            if (rollbackButton) rollbackButton.hidden = !state.previous_version;
            if (notesButton) notesButton.hidden = !installedNotes();
            // Application image row: version + short digest; green check when up
            // to date, down-arrow (start update) when a newer image is available.
            const img = state.image || {};
            // The deployed project's own version (from DLUX_APP_VERSION or a VERSION
            // file at BASE_DIR); the state view nests it under `image`, so read it
            // from there rather than the top level (which is never set).
            const appVersion = img.app_version || state.app_version || '';
            if (appVersionEl) appVersionEl.textContent = appVersion ? ('v' + String(appVersion).replace(/^v/, '')) : '';
            if (imageNameEl) { const nm = shortImageName(img.image); if (nm) imageNameEl.textContent = nm; }
            if (imageDigestEl) {
                imageDigestEl.textContent = shortDigest(img.running_digest);
                if (img.running_digest) imageDigestEl.title = img.running_digest;
            }
            // The image row reads like the DjangoLux row: the check icon is the
            // status (arrow until a check, then a tick, or the disk for a local
            // build) and gives way to the update icon when there is one.
            const imageChecked = Boolean(img.checked_at);
            // Composer could not read the registry: a warning that says why, never
            // a tick that would read as "up to date".
            const imageReason = localBuild ? '' : String(img.remote_reason || '');
            const imageReasonLabel = imageReason === 'login-required' ? root.dataset.labelImageLoginRequired
                : (imageReason === 'login-refused' ? root.dataset.labelImageLoginRefused
                    : (imageReason ? root.dataset.labelImageUnreadable : ''));
            // An update that cannot be started from here is grey and says why, never "up to date".
            const imageOffered = imageAvailable && !imageRefused && !state.image_update_blocked_code;
            const imageOff = imageAvailable && !imageOffered;
            const imageStatus = {
                off: { icon: 'bi-arrow-down-circle-fill', text: root.dataset.labelImageAvailable,
                    reason: [imageRefused && policyText(policy, 'image'), stackBlockText(state)].filter(Boolean).join(' ')
                        || root.dataset.labelPolicyNoImage },
                local: { icon: 'bi-hdd', text: root.dataset.labelImageLocal },
                warn: { icon: 'bi-exclamation-triangle-fill', text: imageReasonLabel },
                ok: { icon: 'bi-check-circle-fill' },
                unknown: { icon: 'bi-arrow-clockwise' },
            };
            const imageTone = imageOff ? 'off' : (localBuild ? 'local' : (imageReason ? 'warn' : (imageChecked ? 'ok' : 'unknown')));
            const imageLook = { tone: imageTone, ...imageStatus[imageTone] };
            showImageStatus(imageCheckButton, imageLook, img.checked_at);
            showImageStatus(imageOkEl, imageTone === 'unknown'
                ? { tone: imageTone, icon: 'bi-box-seam', text: root.dataset.labelImageUnchecked } : imageLook, img.checked_at);
            withCheckTime(imageButton, imageButton?.dataset.titleBase, img.checked_at);
            // When an update is available, show what it would update to: the target
            // version composer published, or the short remote digest as a fallback.
            showTarget(imageTargetEl, imageAvailable ? state.image_update_target : '');
            if (imageOkEl) imageOkEl.hidden = imageOffered || imgActive;
            if (imageCheckButton) imageCheckButton.hidden = imageOffered || imgActive;
            if (imageButton) imageButton.hidden = !imageOffered;
            const running = Boolean(run?.active || state.active_run_token || imgActive);
            root.classList.toggle('is-running', running);
            if (checkButton) checkButton.disabled = running || checkBusy;
            if (modalRecheckButton) modalRecheckButton.disabled = running || checkBusy;
            if (reviewButton) reviewButton.disabled = running;
            if (imageButton) imageButton.disabled = running;
            if (imageCheckButton) {
                imageCheckButton.disabled = imageOff ? imageCheckButton.classList.contains('dlux-btn--loading') : running || checkBusy;
            }
            if (rollbackButton) rollbackButton.disabled = running;
            // While an image update is in flight, surface its phase on the root
            // status line (the inline run panel doesn't apply to image updates).
            if (imgActive || imagePhaseShown) {
                setRootStatus(imgActive ? imageStatusLabel(imageUpdate.status, imageUpdate.deploy_status?.status) : '');
                imagePhaseShown = imgActive;
            }
            const tracked = Boolean(run?.token && run.token === trackedRunToken);
            const updating = Boolean(run) && ['apply', 'rollback'].includes(run.action);
            const stopped = workerStopped() && (imgActive || (updating && run.active));
            if (!stopped) showStopped(false);
            if (updating && (run.active || (windowOf === 'run' && run.token === shown.token))) {
                showProgress(run);
            }
            if (stopped) showStopped(true);
            // An undone update also has its note on the card, so its reason shows here only
            // to whoever is watching.
            const watching = tracked || windowOf === 'run';
            if (!imgActive && (run?.status === 'failed' || (run && undone(run) && watching))) {
                const message = run.error || root.dataset.labelFailed;
                if (!windowOf || aboutImage()) setRootStatus(message); else showError(message, false);
                if (tracked && lastTerminalNotice !== run.token && window.showToast) {
                    lastTerminalNotice = run.token;
                    window.showToast(message, 'error');
                }
            }
            // Only a real apply/rollback announces completion — a background
            // "check" run must never claim that an update finished.
            if (tracked && ['apply', 'rollback'].includes(run?.action)
                && (run?.status === 'completed' || (run?.status === 'rolled_back' && !undone(run)))) {
                if (lastTerminalNotice !== run.token && window.showToast) {
                    lastTerminalNotice = run.token;
                    window.showToast(root.dataset.labelCompleted || 'Completed', 'success');
                }
            }
        }

        async function refreshState() {
            window.clearTimeout(statePollTimer);
            const asked = imageUpdate;
            const payload = await jsonRequest(root.dataset.stateUrl, { method: 'GET' });
            if (payload.run?.active && payload.run.token) {
                trackedRunToken = payload.run.token;
            }
            const following = imageActive(imageUpdate);
            // An image update started from here since then is news to this answer.
            if (!following) imageUpdate = payload.image_update || null;
            else if (imageUpdate.token === asked?.token) takeImageUpdate(payload);
            render(payload.state, payload.run);
            if (imageActive(imageUpdate)) {
                scheduleImagePoll();
            } else if (following) {
                window.clearTimeout(imageStatePollTimer);
                showImageFinished();
            }
            if (payload.run?.active && payload.run.token) {
                if (payload.state?.can_manage) {
                    runUrl = root.dataset.stateUrl.replace(/state\/$/, `runs/${payload.run.token}/`);
                    schedulePoll();
                } else {
                    statePollTimer = later(pollReadOnlyState, 1500);
                }
            } else if (payload.state?.channel_pending) {
                // The worker publishes a channel change; nothing else would ask
                // again, so the "pending" note stayed until a reload.
                statePollTimer = later(pollReadOnlyState, 2000);
            }
            // Whichever read sees the check run finish ends it, not only the run
            // poll: that poll can fail, or wait out a background tab's throttled
            // timer, and the row kept spinning over a check that had completed.
            if (checkBusy && checkToken && payload.run?.token === checkToken && !payload.run.active) {
                await settleCheck(payload.run, true);
            }
        }

        async function pollReadOnlyState() {
            try {
                await refreshState();
            } catch (_error) {
                statePollTimer = later(pollReadOnlyState, 1500);
            }
        }

        function schedulePoll() {
            window.clearTimeout(pollTimer);
            pollTimer = later(pollRun, 1500);
        }

        // Inline apply/rollback runs report through a web endpoint (runUrl), but
        // the proxy walls web off with a 503 the moment the maintenance flag is
        // written — so every phase from `maintenance` to `verifying_health` is
        // invisible to this poll and the modal would freeze on the last
        // pre-maintenance phase until web returns. The worker mirrors its phases
        // to the proxy-served deploy-status.json / log (which survive
        // maintenance), and Composer writes its steps to the same file while it
        // works; read them so the modal keeps advancing. web still owns the
        // terminal handling — this only keeps the UI honest in between.
        async function pollInlineMirror() {
            if (!trackedRunToken) return;
            let doc = null;
            try {
                const response = await fetch(deployStatusUrl, { cache: 'no-store', credentials: 'same-origin' });
                if (response.ok) doc = await response.json();
            } catch (_error) {
                return;
            }
            if (doc?.kind === 'package' && doc.request_token === trackedRunToken) {
                render(state, {
                    token: doc.request_token,
                    action: doc.mode === 'rollback' ? 'rollback' : 'apply',
                    status: 'applying',
                    stage: doc.status || 'finishing',
                    progress_log: shown.log,
                    stage_log: Array.isArray(doc.log) ? doc.log : [],
                    active: true,
                });
                return;
            }
            if (!doc || doc.kind !== 'inline' || doc.run_token !== trackedRunToken) return;
            let logText = '';
            try {
                const logResponse = await fetch(deployLogUrl, { cache: 'no-store', credentials: 'same-origin' });
                if (logResponse.ok) logText = await logResponse.text();
            } catch (_error) { /* log tail is best-effort */ }
            render(state, {
                token: doc.run_token,
                action: doc.action,
                status: doc.status,
                progress_log: logText,
                error: doc.error || '',
                active: !TERMINAL.has(doc.status),
            });
        }

        // A check is finished by Composer's acknowledgement, or by a timeout that
        // falls back to its last report when the registry is slow. In that case
        // the fresh image report lands after the run completed, and nothing asked
        // the card to look again until a reload. Look again shortly after.
        function followUpAfterCheck() {
            [10000, 30000].forEach((delay) => later(() => {
                if (!checkBusy && !runUrl) refreshState().catch(() => {});
            }, delay));
        }

        // The end of a check, whichever request noticed it. `stateIsFresh` when
        // the caller has just rendered the state that showed it.
        async function settleCheck(run, stateIsFresh = false) {
            window.clearTimeout(pollTimer);
            runUrl = '';
            checkToken = '';
            const reopen = reopenReviewAfterCheck && run?.status === 'completed';
            reopenReviewAfterCheck = false;
            stopCheckSpinner();
            if (!stateIsFresh) await refreshState().catch(() => {});
            followUpAfterCheck();
            if (reopen) {
                if (hasWheelUpdate(state)) {
                    openReview('apply');
                } else if (dismissButtons && dismissButtons[0]) {
                    dismissButtons[0].click();
                }
            } else {
                restoreReviewActionState();
            }
        }

        async function pollRun() {
            if (!runUrl || pollInFlight) return;
            pollInFlight = true;
            let run = null;
            try {
                const answer = await jsonRequest(runUrl, { method: 'GET' });
                run = answer.run || null;
                if (state) state.worker_stopped = Boolean(answer.worker_stopped);
            } catch (_error) { /* handled below */ }
            pollInFlight = false;
            if (!run) {
                // web unreachable — most likely the maintenance 503. Advance the
                // modal from the proxy-served mirror, then keep polling web.
                await pollInlineMirror();
                // A check never raises the maintenance wall, so ask the state too:
                // it settles a check that finished while its run poll failed.
                if (checkBusy) await refreshState().catch(() => {});
                if (runUrl) schedulePoll();
                return;
            }
            render(state, run);
            shown.log = run.progress_log || ''; // The mirror has Composer's lines only.
            if (!TERMINAL.has(run.status)) {
                schedulePoll();
                return;
            }
            runUrl = '';
            if (run.action === 'check') {
                await settleCheck(run);
                return;
            }
            await refreshState().catch(() => {});
        }

        async function queue(url, body) {
            showError('');
            const payload = await jsonRequest(url, { method: 'POST', body });
            if (payload.run?.token) trackedRunToken = payload.run.token;
            render(payload.state, payload.run);
            if (payload.run_url) {
                runUrl = payload.run_url;
                schedulePoll();
            }
            return payload;
        }

        async function runCheck(button, options = {}) {
            const reopenReview = Boolean(options.reopenReview);
            if (checkBusy) return;
            if (reopenReview) {
                reopenReviewAfterCheck = true;
                if (submit) submit.disabled = true;
                if (skipButton) skipButton.disabled = true;
            }
            startCheckSpinner(button);
            try {
                const payload = await queue(root.dataset.checkUrl, new FormData());
                checkToken = payload.run?.token || '';
                if (!runUrl) {
                    // Synchronous check: state is refreshed and we're done.
                    await refreshState();
                    stopCheckSpinner();
                    followUpAfterCheck();
                    if (reopenReviewAfterCheck) {
                        reopenReviewAfterCheck = false;
                        if (hasWheelUpdate(state)) {
                            openReview('apply');
                        } else if (dismissButtons && dismissButtons[0]) {
                            dismissButtons[0].click();
                        }
                    }
                }
                // Async check (run_url present): the spinner is stopped when the
                // tracked run reaches a terminal status in pollRun().
            } catch (requestError) {
                reopenReviewAfterCheck = false;
                checkToken = '';
                stopCheckSpinner();
                restoreReviewActionState();
                showError(requestError.message);
            }
        }

        checkButton?.addEventListener('click', () => runCheck(checkButton));
        imageCheckButton?.addEventListener('click', () => {
            if (imageCheckButton.getAttribute('aria-disabled') !== 'true') runCheck(imageCheckButton);
        });

        // The notes may be in another language than the page, so each text
        // keeps its own direction: otherwise its full stop lands at its start.
        function isolatedText(text) {
            const bdi = document.createElement('bdi');
            bdi.textContent = text;
            return bdi;
        }

        // Render release notes as short bullet highlights instead of the long
        // prose summary (which made the modal very tall); the summary stands in
        // only for a release without highlights, and only where nothing else
        // shows it. The generic "Bug fixes and improvements" entry is ALWAYS
        // appended last, even when a release ships no curated highlights.
        function renderReleaseNotes(container, manifest, allowSummaryFallback = false) {
            if (!container) return;
            container.textContent = '';
            const list = document.createElement('ul');
            list.className = 'dlux-update-highlights mb-0';
            const items = Array.isArray(manifest?.highlights) ? [...manifest.highlights] : [];
            if (!items.length && allowSummaryFallback) {
                const summary = String(manifest?.summary || '').trim();
                if (summary) items.push(summary);
            }
            items.forEach((text) => {
                const clean = String(text || '').trim();
                if (!clean) return;
                const li = document.createElement('li');
                li.appendChild(isolatedText(clean));
                list.appendChild(li);
            });
            const generic = document.createElement('li');
            generic.className = 'text-muted';
            generic.textContent = root.dataset.labelGenericChanges || 'Bug fixes and improvements';
            list.appendChild(generic);
            container.appendChild(list);
        }

        /** The installed release's own notes, or nothing to offer. */
        function installedNotes() {
            const manifest = state?.active_manifest;
            if (!manifest || typeof manifest !== 'object') return null;
            const hasNotes = Boolean(
                String(manifest.summary || '').trim()
                || (Array.isArray(manifest.highlights) && manifest.highlights.length)
                || String(manifest.release_url || '').trim(),
            );
            return hasNotes ? manifest : null;
        }

        function openNotes() {
            const manifest = installedNotes();
            if (!manifest || !window.DluxReleaseNotes) return;
            window.DluxReleaseNotes.open({
                title: root.dataset.labelNotesInstalled || 'Release notes for the installed version',
                version: manifest.version || state.active_version || '',
                summary: manifest.summary,
                highlights: manifest.highlights,
                releaseUrl: manifest.release_url,
                generic: true,
            });
        }

        function openSkippedNotes(version) {
            if (!window.DluxReleaseNotes) return;
            const entry = (state?.skipped_releases || {})[version] || {};
            const notes = entry.notes || {};
            const when = entry.skipped_at ? new Date(entry.skipped_at) : null;
            const date = when && !Number.isNaN(when.getTime()) ? when.toLocaleDateString(document.documentElement.lang || undefined) : '';
            window.DluxReleaseNotes.open({
                title: root.dataset.labelNotesSkipped || 'Skipped release',
                version,
                meta: date ? String(root.dataset.labelSkippedOn || 'Skipped on {date}').split('{date}').join(date) : '',
                summary: notes.summary,
                highlights: notes.highlights,
                releaseUrl: notes.release_url,
            });
        }

        notesButton?.addEventListener('click', openNotes);

        function openReview(action) {
            if (!modal || !state) return;
            currentAction = action;
            if (failureDetail) failureDetail.hidden = true; // Of an earlier run.
            const isRollback = action === 'rollback';
            const isImage = action === 'image';
            let title = root.dataset.labelUpdateTitle;
            let confirm = root.dataset.labelUpdateConfirm;
            let target = state.latest_version;
            let manifest = state.latest_manifest;
            let compatibility = state.latest_reason || root.dataset.labelReady;
            if (isRollback) {
                title = root.dataset.labelRollbackTitle;
                confirm = root.dataset.labelRollbackConfirm;
                target = state.previous_version;
                manifest = state.previous_manifest;
                compatibility = state.previous_version ? root.dataset.labelLocalVerified : '—';
            } else if (isImage) {
                title = root.dataset.labelImageTitle;
                confirm = root.dataset.labelImageConfirm;
                // An image rebuild targets the PROJECT image's own version — never
                // the DjangoLux wheel version. Prefer composer's published target
                // (a v-version or short remote digest); if that is unavailable,
                // fall back to the project's own current app version, NOT
                // `latest_version` (that is the dlux wheel and reads as "update
                // dlux" here). An independently optional project-image manifest
                // may supply its own display version and release notes.
                const img = state.image || {};
                const projVer = String(img.app_version || '').replace(/^v/, '').trim();
                target = state.image_update_target || (projVer ? 'v' + projVer : '—');
                manifest = state.image_update_manifest || null;
                compatibility = state.image_update_reason || '';
            }
            modalElement.querySelector('[data-dlux-update-modal-title]').textContent = title;
            modalElement.querySelector('[data-dlux-update-submit]').textContent = confirm;
            modalElement.querySelector('[data-dlux-update-target]').textContent = target;
            // The DjangoLux version baked into the target image, when the project's
            // release manifest published it. Absent on older images and on wheel
            // apply/rollback, where the target IS a dlux version.
            const bakedEl = modalElement.querySelector('[data-dlux-update-baked]');
            if (bakedEl) {
                const baked = isImage
                    ? String(manifest?.baked_dlux_version || state.image_update_baked_dlux || '').replace(/^v/, '').trim()
                    : '';
                if (baked) {
                    const label = root.dataset.labelBakedDlux || 'baked dlux';
                    bakedEl.textContent = label + ' v' + baked;
                    bakedEl.title = root.dataset.noteBakedDlux || '';
                    bakedEl.hidden = false;
                } else {
                    bakedEl.textContent = '';
                    bakedEl.hidden = true;
                }
            }
            renderReleaseNotes(
                modalElement.querySelector('[data-dlux-update-summary]'),
                manifest,
                true,
            );
            modalElement.querySelector('[data-dlux-update-compatibility]').textContent = compatibility;
            const maintenanceEl = modalElement.querySelector('[data-dlux-update-maintenance]');
            if (maintenanceEl) {
                maintenanceEl.textContent = isImage
                    ? (root.dataset.imageMaintenanceNote || root.dataset.maintenanceNote || maintenanceEl.textContent)
                    : (root.dataset.maintenanceNote || maintenanceEl.textContent);
            }
            // A rollback runs older code on the newer schema: say so, and refuse
            // it when a release in between forbids that (the server refuses too).
            const blockedBy = isRollback ? String(state.rollback_blocked_by || '') : '';
            const needsKeyRevert = Boolean(isRollback && state.rollback_needs_key_revert);
            const refused = Boolean(blockedBy) || needsKeyRevert;
            if (schemaNote) {
                let note = '';
                if (needsKeyRevert) {
                    note = root.dataset.labelRollbackKeyRevert || '';
                } else if (blockedBy) {
                    note = (root.dataset.labelRollbackSchemaBlocked || '').split('{version}').join(blockedBy);
                } else if (isRollback && state.rollback_schema_warning) {
                    note = root.dataset.labelRollbackSchemaWarning || '';
                }
                schemaNote.textContent = note;
                schemaNote.classList.toggle('d-none', !note);
                schemaNote.classList.toggle('alert-danger', refused);
                schemaNote.classList.toggle('alert-warning', !refused);
            }
            // Re-apply guard: warn (and require an explicit acknowledgment) when
            // re-installing a wheel version that already failed a previous apply.
            // Only for a normal wheel apply — a rollback/image target is different.
            const failure = (!isRollback && !isImage) ? (state.latest_version_failure || null) : null;
            const requireAck = Boolean(
                failure && failure.version && String(failure.version) === String(target)
            );
            if (failedWarning) {
                if (requireAck) {
                    const tpl = root.dataset.labelRetryFailed || 'Version {version} already failed to install{when}.';
                    const whenStr = failure.at ? (' on ' + new Date(failure.at).toLocaleString()) : '';
                    let msg = tpl
                        .replace('{version}', 'v' + String(failure.version).replace(/^v/, ''))
                        .replace('{when}', whenStr);
                    if (failure.error) { msg += ' — ' + failure.error; }
                    if (failedText) { failedText.textContent = msg; }
                    if (failedAck) { failedAck.checked = false; }
                    failedWarning.classList.remove('d-none');
                } else {
                    failedWarning.classList.add('d-none');
                }
            }
            // "Skip this version" is only meaningful for a wheel apply of an
            // actually-offered version (not a rollback/image target).
            if (skipButton) {
                if (!isRollback && !isImage && target && String(target) !== String(state.active_version || '')) {
                    skipButton.dataset.skipVersion = String(target);
                    skipButton.disabled = false;
                    skipButton.classList.remove('d-none');
                } else {
                    skipButton.classList.add('d-none');
                }
            }
            if (modalRecheckButton) {
                modalRecheckButton.classList.toggle('d-none', isRollback || isImage);
                modalRecheckButton.disabled = checkBusy;
            }
            reviewPanel.hidden = false;
            progressPanel.hidden = true;
            submit.hidden = false;
            // When a prior failure requires acknowledgment, the confirm button
            // stays disabled until the operator ticks the "retry anyway" box.
            submit.disabled = requireAck || refused;
            askPassword(!window.dluxConfirmPassword?.typedLately?.());
            windowOf = 'review';
            renderDeployWarnings([]);
            setModalLocked(false);
            reloadOnClose = false;
            if (dismissAction) {
                dismissAction.textContent = dismissActionLabel;
                dismissAction.classList.remove('btn-success');
                dismissAction.classList.add('btn-secondary');
            }
            password.value = '';
            showError('');
            modal.show();
        }

        if (failedAck) {
            failedAck.addEventListener('change', () => {
                // Gate the confirm button on the acknowledgment only while the
                // prior-failure warning is actually shown.
                if (failedWarning && !failedWarning.classList.contains('d-none')) {
                    submit.disabled = !failedAck.checked;
                }
            });
        }
        skipButton?.addEventListener('click', () => {
            const v = skipButton.dataset.skipVersion;
            if (v) { postSkip(v, false); }
        });
        modalRecheckButton?.addEventListener('click', () => runCheck(modalRecheckButton, { reopenReview: true }));
        reviewButton?.addEventListener('click', () => openReview('apply'));
        imageButton?.addEventListener('click', () => openReview('image'));
        rollbackButton?.addEventListener('click', () => openReview('rollback'));

        async function submitImage() {
            submit.disabled = true;
            showError('');
            try {
                const body = new FormData();
                body.append('current_password', password.value);
                const backupMode = modalElement?.querySelector('[data-dlux-update-backup-mode]');
                if (backupMode) body.append('backup_mode', backupMode.value);
                const payload = await jsonRequest(root.dataset.imageUrl, { method: 'POST', body });
                imageUpdate = payload.image_update || null;
                password.value = '';
                imgStarted = Date.now();
                imgSawProgress = false;
                imgQuietSince = imgStarted;
                showImageStarted();
                scheduleImagePoll();
            } catch (requestError) {
                refuse(requestError);
            }
        }

        async function submitAction() {
            if (askingPassword && !password.value) {
                password.reportValidity();
                return;
            }
            if (currentAction === 'image') {
                await submitImage();
                return;
            }
            submit.disabled = true;
            try {
                const url = currentAction === 'rollback' ? root.dataset.rollbackUrl : root.dataset.applyUrl;
                const body = new FormData();
                body.append('current_password', password.value);
                const backupMode = modalElement?.querySelector('[data-dlux-update-backup-mode]');
                if (backupMode && currentAction === 'apply') {
                    body.append('backup_mode', backupMode.value);
                }
                await queue(url, body);
                password.value = '';
            } catch (requestError) {
                refuse(requestError);
            } finally {
                if (!runUrl) submit.disabled = false;
            }
        }

        submit?.addEventListener('click', submitAction);
        password?.addEventListener('keydown', (event) => {
            if (event.key !== 'Enter') return;
            event.preventDefault();
            if (!submit.disabled) submitAction();
        });

        refreshState().catch((requestError) => showError(requestError.message));

        // Composer re-checks on its own interval, so a release published after the
        // page loaded would stay invisible until a reload. Re-read the state
        // quietly while the tab is visible and idle; a run or an update in flight
        // already has its own polling.
        const BACKGROUND_REFRESH_MS = 60000;
        let lastBackgroundRefresh = Date.now();
        async function backgroundRefresh() {
            if (document.hidden || checkBusy || runUrl || imageActive(imageUpdate)) return;
            if (Date.now() - lastBackgroundRefresh < BACKGROUND_REFRESH_MS / 2) return;
            lastBackgroundRefresh = Date.now();
            try { await refreshState(); } catch (_error) { /* next tick tries again */ }
        }
        scope.every(BACKGROUND_REFRESH_MS, backgroundRefresh);
        // A background tab's chained timers can be held to one wake-up a minute
        // (Chrome's intensive throttling), so a run that finished meanwhile is
        // asked about the moment the tab is back rather than when the poll wakes.
        document.addEventListener('visibilitychange', () => {
            if (document.hidden) return;
            if (runUrl) {
                window.clearTimeout(pollTimer);
                pollRun();
                return;
            }
            backgroundRefresh();
        }, { signal: scope.signal });
    }

    const boot = () => window.DluxDom.component('[data-dlux-updater]', initialize);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
}());
