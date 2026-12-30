/*
 * Unsaved-changes guard for modal forms (DSRP-1: external asset, no inline JS).
 *
 * A form marked `data-dlux-unsaved-guard` inside a modal is snapshotted once its
 * initializers have settled. Closing the modal while the current values differ
 * from that snapshot — backdrop click, the X button, or Escape — is intercepted
 * and the #dluxUnsavedModal prompt offers three outcomes:
 *
 *   Save changes  → submits the form through its own validation
 *   Discard       → closes and drops the edits
 *   Go back       → cancels the close and returns to the form
 *
 * Leaving the page asks too: with this prompt where the pages are switched in place
 * (`dlux:page-leave`), with the browser's own question where the page is left with a load.
 *
 * Escape inside the prompt is Go back. Going back puts keyboard focus on the
 * control that had it when the close was asked for.
 *
 * The prompt carries a "don't ask again" switch. Turning it on stores
 * `skip_unsaved_settings_prompt` on the profile, after which closing a dirty
 * form always discards without prompting.
 *
 * Why a snapshot rather than an input listener: the settings form rewrites its
 * own hidden JSON carriers (sidebar_config, navbar_config…) during init and
 * live preview, and those writes dispatch synthetic input/change events. A
 * listener would call the form dirty before the admin touched anything.
 */
(function () {
    'use strict';

    const GUARD_SELECTOR = 'form[data-dlux-unsaved-guard]';
    const SKIP_PREFERENCE = 'skip_unsaved_settings_prompt';
    const SUBMIT = '.dlux-btn-submit, button[type="submit"]';

    let released = false;

    function shouldSkipPrompt() {
        return released || Boolean(window.USER_PREFS && window.USER_PREFS[SKIP_PREFERENCE]);
    }

    // Same shape as the setup wizard's own state serializer: one entry per named
    // control, so a rewritten hidden JSON carrier counts as a change. Read from
    // `form.elements`, which includes the footer fields the dynamic modal pins
    // outside the <form> and associates back via `form=`.
    function serializeForm(form) {
        const values = {};
        const byName = new Map();
        Array.from(form.elements).forEach((field) => {
            if (!['INPUT', 'SELECT', 'TEXTAREA'].includes(field.tagName)) {
                return;
            }
            if (!field.name || field.name === 'csrfmiddlewaretoken' || field.type === 'file') {
                return;
            }
            // A builder's scratch field exists only to wire a shared component to it
            // (the icon picker reports a pick by writing to the field its `field_name`
            // names). It carries the *selected* entry's value, so merely inspecting an
            // entry rewrites it — which is not an edit, and must not arm the prompt.
            if (field.hasAttribute('data-dlux-unsaved-ignore')) {
                return;
            }
            if (!byName.has(field.name)) {
                byName.set(field.name, []);
            }
            byName.get(field.name).push(field);
        });

        byName.forEach((fields, name) => {
            const first = fields[0];
            if (first.type === 'radio') {
                const checked = fields.find((field) => field.checked);
                values[name] = checked ? checked.value : null;
                return;
            }
            if (first.type === 'checkbox') {
                values[name] = fields.length === 1
                    ? Boolean(first.checked)
                    : fields.filter((field) => field.checked).map((field) => field.value);
                return;
            }
            if (first.multiple && first.options) {
                values[name] = Array.from(first.selectedOptions).map((option) => option.value);
                return;
            }
            values[name] = first.value;
        });

        try {
            return JSON.stringify(values);
        } catch (err) {
            return '';
        }
    }

    function baselineForm(form) {
        if (!form) {
            return;
        }
        form.dataset.dluxUnsavedBaseline = serializeForm(form);
    }

    function isDirty(form) {
        if (released || !form || form.dataset.dluxUnsavedBaseline === undefined) {
            return false;
        }
        return serializeForm(form) !== form.dataset.dluxUnsavedBaseline;
    }

    // `root` itself counts: the dynamic modal inserts a project settings tile's
    // <form> directly, and querySelectorAll only searches below the root, so a
    // guarded form that *is* the inserted node was never bound or baselined.
    function guardedForms(root) {
        if (!root || !root.querySelectorAll) {
            return [];
        }
        const forms = Array.from(root.querySelectorAll(GUARD_SELECTOR));
        if (root.matches && root.matches(GUARD_SELECTOR)) {
            forms.unshift(root);
        }
        return forms;
    }

    function dirtyFormIn(modalEl) {
        return guardedForms(modalEl).find(isDirty) || null;
    }

    function persistSkipPreference() {
        if (window.USER_PREFS) {
            window.USER_PREFS[SKIP_PREFERENCE] = true;
        }
        if (typeof window.updatePreferences === 'function') {
            window.updatePreferences({ [SKIP_PREFERENCE]: true });
        }
    }

    /*
     * config: { form, onSave, onDiscard, onStay, onClosed }
     * The chosen outcome drives the callbacks. `onSave`, when given, replaces
     * submitting `form` (for editors that save without a form); it runs while the
     * prompt closes, `onClosed` after that. Returns false, and calls none of them,
     * while another prompt is open.
     */
    // One prompt at a time. A click on a dynamic modal's × asks Bootstrap to hide
    // it twice (its own dismiss handler and dynamic_modal's), and each request
    // reaches this guard; a second prompt would bind Save again and submit twice.
    let promptOpen = false;

    // The dynamic modal blurs its focused control on every hide request, even one
    // this guard then cancels, so note that control before any handler runs.
    let focusBeforeHide = null;
    document.addEventListener('hide.bs.modal', () => {
        focusBeforeHide = document.activeElement;
    }, true);

    function focusedControl() {
        const active = document.activeElement;
        return active && active !== document.body ? active : focusBeforeHide;
    }

    // Bootstrap keeps one focus listener per page: this prompt's trap replaced the
    // one of the modal underneath, which still believes it is active. Switch it off
    // and on, or Tab walks out to the page behind.
    function rearmFocusTrap() {
        const below = document.querySelector('.modal.show');
        const trap = below && window.bootstrap.Modal.getInstance(below)?._focustrap;
        if (!trap || typeof trap.activate !== 'function' || typeof trap.deactivate !== 'function') {
            return;
        }
        const active = document.activeElement;
        trap.deactivate();
        trap.activate();
        if (active && active !== document.body && below.contains(active)) {
            active.focus({ preventScroll: true });
        }
    }

    function restoreFocus(control) {
        if (control && control !== document.body && control.isConnected) {
            control.focus({ preventScroll: true });
        }
        if (!document.activeElement || document.activeElement === document.body) {
            const modalEl = document.querySelector('.modal.show');
            if (modalEl) {
                modalEl.focus({ preventScroll: true });
            }
        }
    }

    function showUnsavedPrompt(config) {
        if (promptOpen) {
            return false;
        }
        const modalEl = document.querySelector('[data-dlux-unsaved-modal]');
        if (!modalEl || !window.bootstrap) {
            // No prompt available — never trap the admin inside the modal.
            if (config && typeof config.onDiscard === 'function') {
                config.onDiscard();
            }
            return true;
        }

        const form = config.form;
        const returnFocus = focusedControl();
        const skipToggle = modalEl.querySelector('[data-dlux-unsaved-skip]');
        const errorEl = modalEl.querySelector('[data-dlux-unsaved-error]');
        const saveBtn = modalEl.querySelector('[data-dlux-unsaved-save]');
        const discardBtn = modalEl.querySelector('[data-dlux-unsaved-discard]');
        const stayBtns = Array.from(modalEl.querySelectorAll('[data-dlux-unsaved-stay]'));

        if (skipToggle) {
            skipToggle.checked = false;
        }
        if (errorEl) {
            errorEl.textContent = '';
            errorEl.classList.add('d-none');
        }

        const instance = window.bootstrap.Modal.getOrCreateInstance(modalEl, {
            backdrop: 'static',
            keyboard: false,
        });
        // Raise the backdrop this prompt adds above the modal underneath it;
        // the CSS keys off the body class (see .dlux-modal-stacked in main.css).
        document.body.classList.add('dlux-modal-stacked-open');

        let outcome = 'stay';
        let saving = false;
        let shown = false;
        let answered = false;
        promptOpen = true;

        // Bootstrap ignores hide() while the prompt fades in, so an answer given
        // that early is carried out by onShown.
        function finish(next) {
            if (answered) {
                return;
            }
            outcome = next;
            answered = true;
            if (shown) {
                instance.hide();
            }
        }

        function onSave() {
            if (saving || answered) {
                return;
            }
            saving = true;
            if (typeof config.onSave === 'function') {
                finish('save');
                config.onSave();
                return;
            }
            const submitter = form ? form.querySelector(SUBMIT) : null;
            // requestSubmit runs the form's own validation and submit handlers,
            // which a direct programmatic submit would bypass. The named
            // submitter matters because the wizard branches on it server-side.
            if (form && typeof form.requestSubmit === 'function') {
                finish('save');
                if (submitter) {
                    form.requestSubmit(submitter);
                } else {
                    form.requestSubmit();
                }
                return;
            }
            if (submitter) {
                finish('save');
                submitter.click();
                return;
            }
            saving = false;
            if (errorEl) {
                errorEl.textContent = errorEl.getAttribute('data-fallback')
                    || 'Could not submit this form automatically.';
                errorEl.classList.remove('d-none');
            }
        }

        function onDiscard() {
            if (answered) {
                return;
            }
            if (skipToggle && skipToggle.checked) {
                persistSkipPreference();
            }
            finish('discard');
        }

        function cleanup() {
            promptOpen = false;
            if (saveBtn) { saveBtn.removeEventListener('click', onSave); }
            if (discardBtn) { discardBtn.removeEventListener('click', onDiscard); }
            stayBtns.forEach((btn) => btn.removeEventListener('click', onStay));
            modalEl.removeEventListener('shown.bs.modal', onShown);
            modalEl.removeEventListener('keydown', onKeydown, true);
            modalEl.removeEventListener('hidden.bs.modal', onHidden);

            if (outcome === 'stay') {
                restoreFocus(returnFocus);
            }
            if (outcome === 'discard' && typeof config.onDiscard === 'function') {
                config.onDiscard();
            } else if (outcome === 'stay' && typeof config.onStay === 'function') {
                config.onStay();
            }
            if (typeof config.onClosed === 'function') {
                config.onClosed();
            }
        }

        function onStay() {
            finish('stay');
        }

        // While this prompt opens, the focus trap of the modal underneath is still
        // active and pulls focus back, so take it once this prompt's own trap is on.
        function onShown() {
            shown = true;
            if (answered) {
                instance.hide();
                return;
            }
            modalEl.focus();
        }

        // Captured so Bootstrap's static-backdrop bounce does not run as well. A
        // held key must not answer the prompt it just opened.
        function onKeydown(event) {
            if (event.key !== 'Escape') {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            if (!event.repeat) {
                onStay();
            }
        }

        function onHidden() {
            // The password question may be opening while this prompt closes: it has the
            // class from the start, `show` only once its backdrop is there.
            if (!document.querySelector('.dlux-modal-stacked:not([data-dlux-unsaved-modal])')) {
                document.body.classList.remove('dlux-modal-stacked-open');
            }
            // Bootstrap strips `modal-open` when any modal hides, including this
            // one closing over a modal that is staying put — restore it so the
            // page underneath does not start scrolling behind the settings modal.
            if (document.querySelector('.modal.show')) {
                document.body.classList.add('modal-open');
            }
            rearmFocusTrap();
            cleanup();
        }

        if (saveBtn) { saveBtn.addEventListener('click', onSave); }
        if (discardBtn) { discardBtn.addEventListener('click', onDiscard); }
        stayBtns.forEach((btn) => btn.addEventListener('click', onStay));
        modalEl.addEventListener('shown.bs.modal', onShown);
        modalEl.addEventListener('keydown', onKeydown, true);
        modalEl.addEventListener('hidden.bs.modal', onHidden);

        instance.show();
        return true;
    }

    // Bootstrap fires hide.bs.modal for the backdrop, the X button and Escape
    // alike, so one interception covers every way out of the modal.
    function guardModal(modalEl) {
        if (!modalEl || modalEl.dataset.dluxUnsavedGuardBound === 'true') {
            return;
        }
        modalEl.dataset.dluxUnsavedGuardBound = 'true';

        modalEl.addEventListener('hide.bs.modal', function (event) {
            if (modalEl.dataset.dluxUnsavedRelease === 'true') {
                delete modalEl.dataset.dluxUnsavedRelease;
                return;
            }
            const form = dirtyFormIn(modalEl);
            if (!form) {
                return;
            }
            if (shouldSkipPrompt()) {
                return;
            }

            event.preventDefault();
            showUnsavedPrompt({
                form: form,
                onDiscard: function () {
                    modalEl.dataset.dluxUnsavedRelease = 'true';
                    window.bootstrap.Modal.getOrCreateInstance(modalEl).hide();
                },
            });
        });

        // The dynamic modal moves between views (Back, an entry's PDF history)
        // without hiding, and asks through this event instead.
        modalEl.addEventListener('dlux:dynamic_modal:leave', function (event) {
            const form = dirtyFormIn(modalEl);
            if (!form || shouldSkipPrompt()) {
                return;
            }
            event.preventDefault();
            showUnsavedPrompt({ form: form, onDiscard: event.detail.proceed });
        });

        modalEl.addEventListener('hidden.bs.modal', function () {
            guardedForms(modalEl).forEach((form) => {
                delete form.dataset.dluxUnsavedBaseline;
            });
        });
    }

    const beforeSubmit = new WeakMap();

    /** The submit was called off and the form is still there: what was typed counts as unsaved again. */
    function submitCalledOff(form) {
        const baseline = beforeSubmit.get(form);
        if (baseline !== undefined) form.dataset.dluxUnsavedBaseline = baseline;
    }

    /** The submit was refused and `drawn` takes the place of `form`: it holds what was typed, so
     *  it is measured against what `form` was. */
    function submitRefused(form, drawn) {
        submitCalledOff(form);
        const baseline = form.dataset.dluxUnsavedBaseline;
        if (drawn && baseline !== undefined) drawn.dataset.dluxUnsavedBaseline = baseline;
    }

    function scanGuards(root) {
        guardedForms(root || document).forEach((form) => {
            if (form.dataset.dluxUnsavedBound === 'true') {
                return;
            }
            form.dataset.dluxUnsavedBound = 'true';

            const modalEl = form.closest('.modal');
            if (modalEl) {
                guardModal(modalEl);
            }
            // A submitted form is no longer dirty; the page or modal is about to
            // be replaced by the server's response either way.
            form.addEventListener('submit', () => {
                beforeSubmit.set(form, form.dataset.dluxUnsavedBaseline);
                baselineForm(form);
            });
        });

        // Snapshot after the current task and one paint, so the setup form's own
        // initializers (which rewrite hidden JSON carriers) are already done.
        window.requestAnimationFrame(() => {
            window.requestAnimationFrame(() => {
                guardedForms(root || document).forEach((form) => {
                    if (form.dataset.dluxUnsavedBaseline === undefined) {
                        baselineForm(form);
                    }
                });
            });
        });
    }

    /** The changed form of an open window, unless the person wants no question. */
    function dirtyInWindow() {
        if (shouldSkipPrompt()) return null;
        return Array.from(document.querySelectorAll('.modal.show')).map(dirtyFormIn).find(Boolean) || null;
    }

    window.addEventListener('beforeunload', (event) => {
        if (!dirtyInWindow()) return;
        event.preventDefault();
        event.returnValue = '';
    });

    // Back, where the pages are switched in place.
    document.addEventListener('dlux:page-leave', (event) => {
        const form = !event.defaultPrevented && dirtyInWindow();
        if (!form) return;
        const { leave, stay } = event.detail.hold();
        let left = false;
        const asked = showUnsavedPrompt({
            form,
            onSave() {
                stay(); // First: after the save the page is shown again, by its address.
                form.requestSubmit(form.querySelector(SUBMIT));
            },
            onDiscard() {
                left = true;
                baselineForm(form);
                leave();
            },
            onClosed() { if (!left) stay(); },
        });
        if (!asked) stay();
    });

    window.dluxUnsavedGuard = {
        prompt: showUnsavedPrompt,
        skipPrompt: shouldSkipPrompt,
        /** The page is left whatever was typed: nothing asks any more. */
        release: () => { released = true; },
        scan: scanGuards,
        baseline: baselineForm,
        submitCalledOff: submitCalledOff,
        submitRefused: submitRefused,
        isDirty: isDirty,
        serialize: serializeForm,
    };

    document.addEventListener('DOMContentLoaded', () => scanGuards(document));

    // The dynamic modal injects its form with innerHTML and dispatches no
    // lifecycle event, so guarded forms are picked up the same way the setup
    // wizard picks up its own controls.
    const observer = new MutationObserver((mutations) => {
        for (const mutation of mutations) {
            for (const node of mutation.addedNodes) {
                if (node.nodeType !== 1) {
                    continue;
                }
                if ((node.matches && node.matches(GUARD_SELECTOR)) || (node.querySelector && node.querySelector(GUARD_SELECTOR))) {
                    scanGuards(node);
                    return;
                }
            }
        }
    });
    observer.observe(document.documentElement, { childList: true, subtree: true });
})();
