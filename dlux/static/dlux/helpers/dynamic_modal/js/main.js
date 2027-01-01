/**
 * Dlux Universal Dynamic Modals
 * Handles loading combined tables and forms into a generic bootstrap modal.
 */

/* Sending a form that stays on the page, and the texts of this file. A project's own page may load
 * nothing but this script and Bootstrap, so they use no other script of DjangoLux; the settings
 * steps (setup/js/step_page.js) and "Save order" (helpers/sortable/js/save_order.js) use them too. */
(function () {
    'use strict';

    const say = (key, text) => window.DLUX_STRINGS?.[key] ?? text;

    const tokenOf = (page) => page.querySelector('meta[name="csrf-token"]');
    const userOf = (page) => page.querySelector('script[data-clipboard-user]')?.getAttribute('data-clipboard-user');

    const read = (html) => new DOMParser().parseFromString(html, 'text/html');

    const parse = (text) => {
        try {
            return JSON.parse(text);
        } catch (_error) {
            return null;
        }
    };

    /** Whether `page` was drawn for nobody, or for another person than this one, where this page names its person. */
    function drawnForOthers(page) {
        const [user, own] = [userOf(page), userOf(document)];
        return own !== undefined && tokenOf(page) && user !== own ? { signedOut: true, someoneElse: Boolean(user) } : null;
    }

    /**
     * Take over the form token that this page has now, which a new sign-in replaces. Resolves to
     * `{ renewed }`, or to `{ signedOut, someoneElse }` when it is no longer the person of this page.
     */
    window.dluxRenewToken = async function (signal) {
        const own = tokenOf(document);
        if (!own) return { renewed: false };
        const response = await window.fetch(window.location.href, { headers: { Accept: 'text/html' }, credentials: 'same-origin', cache: 'no-store', signal });
        const page = read(await response.text());
        const token = tokenOf(page);
        const others = drawnForOthers(page);
        if (others) return others;
        if (response.redirected && !userOf(page)) return { signedOut: true, someoneElse: false };
        if (!response.ok || !token) return { renewed: false };
        own.content = token.content;
        // The server has handed over the notices of that page.
        if (window.DluxTables) window.DluxTables.keepNotices(page);
        return { renewed: true };
    };

    /**
     * POST `values` of a form that stays on the page until they are stored. Refused for its form
     * token, it is sent once more with the token that this page has now. Resolves to
     * `{ response, data }`: the JSON of the answer, or `{ success: false }`, with the reason in
     * `error`; `signedOut` is that reason without what to do about it, and `noAnswer` says that it
     * may be stored all the same. Rejects without an answer.
     */
    window.dluxSendForm = async function (form, address, values) {
        const send = async function () {
            const response = await window.fetch(address, {
                method: 'POST',
                mode: 'same-origin',
                headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: values,
            });
            const text = await response.text();
            const data = parse(text);
            return { response, text, data: data && typeof data === 'object' ? data : null };
        };
        let answer = await send();
        const refused = answer.response.status === 403;
        if (!answer.data && (refused || answer.response.ok)) {
            const person = (!refused && drawnForOthers(read(answer.text)))
                || await window.dluxRenewToken(AbortSignal.timeout(15000)).catch(() => ({}));
            if (person.signedOut) {
                const reason = person.someoneElse
                    ? say('save_other_person', 'Someone else is signed in now, so this was not saved.')
                    : say('save_signed_out', 'You are signed out, so this was not saved.');
                const next = say('save_sign_in_again', 'Sign in with your own account in another tab, then press Save here again.');
                return { response: answer.response, data: { success: false, signedOut: reason, error: `${reason} ${next}` } };
            }
            if (refused && person.renewed) {
                const token = tokenOf(document).content;
                form.querySelectorAll('input[name="csrfmiddlewaretoken"]').forEach((input) => { input.value = token; });
                values.set('csrfmiddlewaretoken', token);
                answer = await send();
            }
        }
        const { response } = answer;
        const data = answer.data || { success: false };
        if (!response.ok && !data.error) {
            // What stands before the server gave up waiting: it may have stored them all the same.
            data.noAnswer = !answer.data && [502, 504].includes(response.status);
            data.error = data.noAnswer ? window.dluxNoAnswer()
                : `${say('settings_not_saved', 'Not saved')} (HTTP ${response.status})`;
        }
        return { response, data };
    };

    /** What to say about a save that brought no answer. */
    window.dluxNoAnswer = () => say(
        'save_no_answer', 'The server did not answer, so this may already be saved. Check before you save again.');
})();

// Starts as soon as the document is parsed. This script is deferred, and deferred
// scripts run before DOMContentLoaded, so the modal listens before any page
// script's DOMContentLoaded handler asks for it (a project's ?modal= deep link
// did, and its request was lost). Requests made even earlier wait in
// window.DluxModalRequests (base_head.js) and are replayed below.
(function (start) {
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }
})(function initDynamicModals() {
    if (window.__dluxDynamicModalsInitialized) return;
    window.__dluxDynamicModalsInitialized = true;

    const say = (key, text) => window.DLUX_STRINGS?.[key] ?? text;
    const deleteQuestion = name => (window.dluxDeleteQuestion ? window.dluxDeleteQuestion(name)
        : say('delete_question_record', 'Are you sure you want to delete this record?'));

    const MODAL_STATE_KEY = 'dlux.dynamicModalState';
    const FOCUS_KEY = 'dlux.dynamicModalFocus';
    const TOLD_KEY = 'dlux.dynamicModalTold';
    const modalEl = document.getElementById('universalDynamicModal');
    if (!modalEl) return;

    const modalBody = document.getElementById('universalDynamicModalBody');
    const titleText = document.getElementById('dynamicModalTitleText');
    const footer = document.getElementById('universalDynamicModalFooter');
    const DEFAULT_LOADING_MIN_HEIGHT = 320;
    const RELOCATED_FORM_ID = 'universalDynamicModalForm';

    // Scripts that bind global events; markup carrying them never runs them twice.
    function isCoreScript(script) {
        return !!script.src && (
            script.src.includes('dynamic_modals.js') ||
            script.src.includes('context_menu/js/main.js') ||
            script.src.includes('context_menu/js/section_manager.js')
        );
    }

    function directModalChild(className) {
        return Array.from(modalBody.children).find(child => child.classList.contains(className)) || null;
    }

    // Bootstrap fires `shown.bs.modal` when the dialog finishes opening, and
    // `show()` is called before the fetch that fills it even goes out. So on a slow
    // link — or with a large payload — the modal counts as "shown" long before the
    // content lands, and anything that scanned on that event finds an empty body and
    // never runs again. A refused form submit re-injects the body with no `shown`
    // event at all. Announce the content instead of the dialog.
    function notifyContentLoaded() {
        modalBody.dispatchEvent(new CustomEvent('dlux:modal-content-loaded', { bubbles: true }));
    }

    // Custom/legacy AJAX fragments may still return their own Bootstrap modal
    // header, body, and footer. Fold that chrome into the universal shell so the
    // viewer sees one title, one scrolling body, and one persistent action footer.
    function normalizeModalChrome() {
        modalBody.removeAttribute('data-dlux-wizard-bound');
        const embeddedHeader = directModalChild('modal-header');
        const embeddedBody = directModalChild('modal-body');
        const embeddedFooter = directModalChild('modal-footer');

        if (embeddedHeader) {
            const embeddedTitle = embeddedHeader.querySelector('.modal-title');
            const normalizedTitle = embeddedTitle
                ? embeddedTitle.textContent.replace(/\s+/g, ' ').trim()
                : '';
            if (normalizedTitle && titleText) {
                titleText.textContent = normalizedTitle;
            }
            if (embeddedTitle) embeddedTitle.remove();
            embeddedHeader.querySelectorAll('.btn-close, [data-bs-dismiss="modal"]').forEach(control => {
                control.remove();
            });

            const hasContext = embeddedHeader.textContent.trim()
                || embeddedHeader.querySelector('img, svg, .badge');
            if (hasContext) {
                embeddedHeader.classList.remove('modal-header', 'border-0', 'pb-0');
                embeddedHeader.classList.add('dlux-modal-header-context', 'mb-3');
                if (embeddedBody) embeddedBody.prepend(embeddedHeader);
            } else {
                embeddedHeader.remove();
            }
        }

        if (embeddedFooter) {
            embeddedFooter.setAttribute('data-dlux-modal-footer', '');
        }

        if (embeddedBody) {
            embeddedBody.replaceWith(...Array.from(embeddedBody.childNodes));
        }
    }

    // Footer starts hidden; syncModalFooter() reveals it only when the loaded
    // content has a standard action bar to pin.
    function resetModalFooter() {
        if (!footer) return;
        pinnedOnPhone = null;
        footer.innerHTML = '';
        footer.style.display = 'none';
    }

    // Built-in action bars auto-detected for relocation:
    //  - .dlux-form-actions  → auto-form template + crispy auto-helper
    //  - .dlux-setup-wizard-actions → System Settings wizard FormActions
    //  - .dlux-modal-form-actions   → _build_submit_actions / _build_wizard_actions
    const BUILTIN_ACTION_SELECTOR =
        '.dlux-form-actions, .dlux-setup-wizard-actions, .dlux-modal-form-actions';

    // Dev opt-in: put `data-dlux-modal-footer` on ANY container in a custom modal
    // template / options view to have it pinned into the sticky footer. It takes
    // priority over the built-in bars. For custom buttons that need their own JS,
    // bind via document-level delegation (the element is moved out of the modal body)
    // or rely on the `form=` association added below for submit buttons.
    // With the value "phone" it is pinned on a phone only, and stays in the body elsewhere.
    const DEV_FOOTER_SELECTOR = '[data-dlux-modal-footer]:not([data-dlux-modal-footer="phone"])';
    const PHONE_FOOTER_SELECTOR = '[data-dlux-modal-footer="phone"]';
    const phoneWidth = window.matchMedia('(max-width: 767.98px)');
    // The bar pinned for a phone only, and where the form had it and its submit button.
    let pinnedOnPhone = null;

    // The records list a section-manager modal renders beneath its form.
    const MODAL_LIST_SELECTOR = '[data-dlux-modal-list]';

    // Relocate an action bar into the sticky modal footer so it stays on screen while
    // the body scrolls. Every control in it is re-associated to the form via the
    // `form=` attribute: submit buttons still fire the form's submit event the JS
    // intercepts, and footer fields (the `is_active` toggle) stay in its FormData;
    // left unassociated, a checked toggle was dropped and saved as False. The
    // cancel/back button keeps the click listener attached earlier in
    // attachListeners() (moving a node preserves its listeners).
    //
    // Resolution order:
    //  1. an explicit [data-dlux-modal-footer] container (dev opt-in), else
    //  2. the first built-in action bar.
    // If nothing matches (tables / detail / dev-custom with no marker), the
    // footer stays hidden.
    function syncModalFooter() {
        if (!footer) return;
        resetModalFooter();

        // A form shown above a records list keeps its own action bar: pinned to the
        // footer it would read as the submit for the table it sits under.
        if (modalBody.querySelector(MODAL_LIST_SELECTOR)) return;

        const phoneActions = phoneWidth.matches && modalBody.querySelector(PHONE_FOOTER_SELECTOR);
        const actions = modalBody.querySelector(DEV_FOOTER_SELECTOR) || phoneActions
            || modalBody.querySelector(BUILTIN_ACTION_SELECTOR);
        if (!actions) return;
        if (actions === phoneActions) {
            const save = actions.querySelector('[type="submit"]');
            pinnedOnPhone = { actions, save, next: save && save.nextSibling, place: document.createComment('') };
            actions.before(pinnedOnPhone.place);
            // Saving stands last, as in every other footer.
            if (save) save.parentElement.append(save);
        }

        const form = actions.closest('form') || modalBody.querySelector('form');
        if (form) {
            if (!form.id) form.id = RELOCATED_FORM_ID;
            actions.querySelectorAll('button, input, select, textarea').forEach(control => {
                if (!control.hasAttribute('form')) control.setAttribute('form', form.id);
            });
        }

        if (actions.classList.contains('modal-footer')) {
            footer.append(...Array.from(actions.childNodes));
            actions.remove();
        } else {
            footer.appendChild(actions);
        }
        footer.style.display = '';
    }

    // A phone turned sideways, or upright again, while the window is open.
    phoneWidth.addEventListener('change', () => {
        if (!footer) return;
        if (pinnedOnPhone) {
            const { actions, save, next, place } = pinnedOnPhone;
            if (!footer.contains(actions)) actions.append(...footer.childNodes);
            if (save) save.parentElement.insertBefore(save, next);
            place.replaceWith(actions);
            resetModalFooter();
        } else if (!footer.hasChildNodes() && modalBody.querySelector(PHONE_FOOTER_SELECTOR)) {
            syncModalFooter();
        }
    });

    resetModalFooter();

    let currentBaseUrl = '';
    // What the modal is actually showing. Equal to currentBaseUrl until the
    // modal navigates deeper (a section-manager table -> one of its records).
    let currentLoadedUrl = '';
    let activeLoadToken = 0;

    // Views opened from inside the modal stack up, so Back steps out one view at
    // a time (an entry -> its PDF history -> Back -> the entry) instead of
    // closing the modal. The stack empties when the modal returns to the view it
    // was opened on, and when it closes.
    let navStack = [];
    const headerBack = document.getElementById('dynamicModalBack');

    // A view without a Back of its own gets the header one while it was reached
    // from another view in the modal.
    function syncHeaderBack() {
        if (!headerBack) return;
        headerBack.hidden = navStack.length === 0 || !!modalBody.querySelector('.dynamic-back-btn');
    }

    // Moving to another view keeps the modal open, so hide.bs.modal never fires
    // and the unsaved-work guards behind it (forms, the PDF editor) would be
    // skipped. They get a cancelable leave event instead; a listener that cancels
    // it calls detail.proceed() once the user chooses to leave.
    function leaveCurrentView(proceed) {
        const event = new CustomEvent('dlux:dynamic_modal:leave', {
            cancelable: true,
            detail: { proceed: proceed },
        });
        if (modalEl.dispatchEvent(event)) proceed();
    }

    function navigateWithin(url, title, trigger = null) {
        leaveCurrentView(function () {
            if (currentLoadedUrl && currentLoadedUrl !== url) {
                navStack.push({ url: currentLoadedUrl, title: titleText ? titleText.textContent : '' });
            }
            if (title && titleText) titleText.textContent = title;
            openModalAndLoad(url, trigger);
        });
    }

    // Back: the previous view in the modal, else the view the modal was opened
    // on (a record list), else `fallbackUrl`. A modal opened straight at one
    // record -- a row action firing dlux:dynamic_modal:open with that record's
    // URL, which is how a modal-first project opens every view -- has nothing
    // behind it, and reloading it just redrew the same view, so Back closes.
    function goBack(fallbackUrl) {
        const atBase = !currentBaseUrl || currentLoadedUrl === currentBaseUrl;
        if (!navStack.length && atBase && !fallbackUrl) {
            dynamicModal.hide();
            return;
        }
        leaveCurrentView(function () {
            const previous = navStack.pop();
            if (previous) {
                if (titleText && previous.title) titleText.textContent = previous.title;
                openModalAndLoad(previous.url);
                return;
            }
            openModalAndLoad(atBase ? fallbackUrl : currentBaseUrl);
        });
    }

    function persistModalState() {
        if (!currentBaseUrl) {
            return;
        }
        try {
            sessionStorage.setItem(MODAL_STATE_KEY, JSON.stringify({
                url: currentBaseUrl,
                title: titleText ? titleText.textContent : '',
            }));
        } catch (error) {
            console.warn('Failed to persist dynamic modal state:', error);
        }
    }

    function clearModalState() {
        try {
            sessionStorage.removeItem(MODAL_STATE_KEY);
        } catch (error) {
            console.warn('Failed to clear dynamic modal state:', error);
        }
    }

    window.persistCurrentDynamicModalState = function() {
        persistModalState();
    };

    function hasUsablePreviousFallback() {
        return Array.from(modalBody.childNodes).some(node => {
            if (node.nodeType === Node.TEXT_NODE) {
                return node.textContent.trim().length > 0;
            }
            if (node.nodeType !== Node.ELEMENT_NODE) {
                return false;
            }
            return !node.classList.contains('dynamic-modal-overlay')
                && !node.classList.contains('dynamic-modal-loading-shell');
        });
    }

    // Placeholder bars carry their size in data-* and get it through the CSSOM
    // (applySkeletonSizes), so the markup holds no style attribute.
    function skeletonBlock(width, height = '1rem') {
        return `<span aria-hidden="true" class="d-block rounded dynamic-modal-skeleton" data-skeleton-width="${width}" data-skeleton-height="${height}"></span>`;
    }

    function applySkeletonSizes(root) {
        root.querySelectorAll('.dynamic-modal-skeleton').forEach(block => {
            block.style.width = block.dataset.skeletonWidth || '';
            block.style.height = block.dataset.skeletonHeight || '';
        });
    }

    function loadingLabel() {
        return window.DLUX_STRINGS?.loading || 'Loading...';
    }

    // Initialize modal instance safely
    const dynamicModal = bootstrap.Modal.getOrCreateInstance(modalEl);

    // Explicitly handle all close buttons within this modal to ensure backdrop cleanup
    modalEl.addEventListener('click', function(e) {
        if (e.target.closest('[data-bs-dismiss="modal"]')) {
            e.preventDefault();
            dynamicModal.hide();
        }
    });

    // Cleanup backdrop and body classes on hide just in case
    modalEl.addEventListener('hide.bs.modal', function() {
        // Fix for "Blocked aria-hidden on an element because its descendant retained focus"
        // If the active element is inside the modal, blur it before the modal hides.
        if (modalEl.contains(document.activeElement)) {
            document.activeElement.blur();
        }
    });

    // The control of the page that opened the window, with the address it opens, and the model
    // whose save closed the window.
    let opener = null;
    let openerUrl = '';
    let savedModel = '';

    function openedBy(control) {
        opener = control;
        openerUrl = (control && control.getAttribute('data-dynamic-modal')) || '';
    }

    /** The focus goes back to that control, or to its like on a page that was drawn anew. */
    function giveFocusBack() {
        const active = document.activeElement;
        if (active && !active.matches('body, #mainContent')) return;
        const usable = (control) => control.isConnected && control.checkVisibility() && !modalEl.contains(control);
        const control = opener && usable(opener) ? opener
            : openerUrl && Array.from(document.querySelectorAll(`[data-dynamic-modal="${CSS.escape(openerUrl)}"]`)).find(usable);
        const above = document.querySelector('.modal.show');
        if (control && (!above || above.contains(control))) control.focus({ preventScroll: true });
    }

    /** For a load of this page that may follow at once. */
    function keepFocusPlace() {
        try {
            sessionStorage.setItem(FOCUS_KEY, JSON.stringify([window.location.href, openerUrl, Date.now()]));
        } catch (_error) {
            // Without storage the page starts at its top.
        }
    }

    async function showPageInPlace() {
        keepFocusPlace();
        await window.DluxInplace.refresh();
        giveFocusBack();
    }

    // What the person has done on the page, counted, and the count when the window was closed last.
    let deeds = 0;
    let closedAt = 0;
    // The page is being left with a load, which may have begun behind the open window.
    let leaving = false;
    ['pointerdown', 'click', 'keydown', 'input', 'change'].forEach(name => {
        window.addEventListener(name, () => { deeds += 1; }, { capture: true, passive: true });
    });
    document.addEventListener('dlux:page-leave', event => { if (!event.detail.again) deeds += 1; });
    window.addEventListener('beforeunload', () => {
        deeds += 1;
        leaving = true;
    });
    modalEl.addEventListener('hide.bs.modal', () => { closedAt = deeds; });

    /** Whether nothing has happened on the page since the window was closed at `since`. */
    const quiet = since => deeds === since && !leaving && !document.documentElement.hasAttribute('data-dlux-inplace-busy')
        && !document.querySelector('.modal-open, .modal.show, .offcanvas:is(.show, .showing)');

    /** A window that is fading out still counts as open. */
    const fadedOut = () => new Promise(resolve => {
        if (modalEl.classList.contains('show') || modalEl.style.display !== 'block') resolve();
        else modalEl.addEventListener('hidden.bs.modal', resolve, { once: true });
    });

    /** Show the whole page as it is now, unless the person went on with something: that would be lost. */
    async function showPageAnew(since) {
        await fadedOut();
        if (!quiet(since)) return;
        told.filter(unread).forEach(one => { one.carried = Date.now(); });
        if (window.DluxInplace) {
            await showPageInPlace();
        } else {
            keepFocusPlace();
            window.location.reload();
        }
    }

    function focusTable(model) {
        const table = Array.from(document.querySelectorAll('[data-dlux-table-model]'))
            .find(shell => shell.dataset.dluxTableModel === model);
        if (table && (!document.activeElement || document.activeElement === document.body)) {
            table.tabIndex = -1;
            table.focus({ preventScroll: true });
        }
        return Boolean(table);
    }

    // A save of this window brought no answer, so the page behind it may lack what is stored.
    let unanswered = false;

    /** Resolves to whether the server shows this page now. A reload without it would lose the page. */
    async function canShowPage() {
        try {
            const response = await fetch(window.location.href, {
                headers: { Accept: 'text/html' }, cache: 'no-store', redirect: 'manual', signal: AbortSignal.timeout(15000),
            });
            if (!response.ok) return false;
            const page = new DOMParser().parseFromString(await response.text(), 'text/html');
            if (window.DluxTables) window.DluxTables.keepNotices(page);
            return true;
        } catch (_error) {
            return false;
        }
    }

    /** Show on the page what became of a save without an answer. Which model it was is not known;
     *  a table that could be redrawn says that nothing else on the page has changed. */
    async function showWhatIsStored(since) {
        const models = new Set(Array.from(document.querySelectorAll('[data-dlux-table-model]'), shell => shell.dataset.dluxTableModel));
        for (const model of window.DluxTables ? models : []) {
            if (await window.DluxTables.refresh(model)) {
                tellAgain();
                if (quiet(since)) giveFocusBack();
                return;
            }
        }
        await fadedOut();
        if (quiet(since) && await canShowPage()) await showPageAnew(since);
    }

    modalEl.addEventListener('hidden.bs.modal', function () {
        activeLoadToken += 1;
        // Remove any lingering backdrops
        document.querySelectorAll('.modal-backdrop').forEach(el => el.remove());
        // Ensure body scrolling is restored
        document.body.classList.remove('modal-open');
        document.body.style.overflow = '';
        document.body.style.paddingRight = '';
        modalBody.style.minHeight = '';
        navStack = [];
        if (headerBack) headerBack.hidden = true;
        resetModalFooter();
        clearModalState();
        if (!savedModel || !focusTable(savedModel)) giveFocusBack();
        savedModel = '';
        if (unanswered) showWhatIsStored(closedAt);
        unanswered = false;
    });

    if (headerBack) {
        headerBack.addEventListener('click', function(e) {
            e.preventDefault();
            goBack();
        });
    }

    // A trigger inside the open modal navigates *deeper* — a manager's list to one
    // of its records — so it must not become the surface Back and a save return to.
    // Only a trigger on the page behind the modal opens a new base. One moved into
    // the pinned footer says so itself, with data-dlux-modal-within.
    function isInModalTrigger(trigger) {
        return !!(trigger && (modalBody.contains(trigger)
            || (footer && footer.contains(trigger) && trigger.hasAttribute('data-dlux-modal-within'))));
    }

    // 1. Listen for clicks on buttons with data-dynamic-modal attribute
    document.addEventListener('click', function(e) {
        const trigger = e.target.closest('[data-dynamic-modal]');
        if (!trigger) return;

        e.preventDefault();

        const url = trigger.getAttribute('data-dynamic-modal');
        if (isInModalTrigger(trigger)) {
            navigateWithin(url, trigger.getAttribute('data-modal-title'), trigger);
            return;
        }

        currentBaseUrl = url;
        openedBy(trigger);
        if (titleText) titleText.textContent = trigger.getAttribute('data-modal-title') || 'Manage Records';
        openModalAndLoad(url, trigger);
    }, true);

    // Programmatic trigger (Context Menu / global search / external integrations).
    // Bound to `document` in the CAPTURE phase. Bubble-phase on `document` looked
    // strictly more permissive than the older body-bound listener, and is not: a
    // caller that dispatches a CustomEvent without `bubbles: true` on
    // `document.body` — the default, and what a host project naturally writes —
    // used to be caught at target and afterwards reached nothing at all. No error,
    // no request, no modal. Capture runs window → document → target on every
    // dispatch regardless of `bubbles`, so it catches element-dispatched bubbling
    // events, non-bubbling body dispatches, and `document` itself, once each.
    function openFromRequest(e) {
        const detail = e.detail || {};
        const url = detail.data?.url || detail.action?.url;
        const title = detail.data?.title || detail.action?.title
            || window.DLUX_STRINGS?.modal_default_title || 'Details';
        const trigger = detail.trigger || detail.originalTarget || null;

        if (!url) return;
        if (isInModalTrigger(trigger)) {
            navigateWithin(url, detail.data?.title || detail.action?.title, detail.trigger || null);
            return;
        }

        currentBaseUrl = url;
        const row = detail.originalTarget instanceof Element ? detail.originalTarget : null;
        openedBy([detail.trigger, row && row.querySelector('.dlux-row-actions-trigger'), document.activeElement]
            .find(control => control instanceof Element && control.matches('button, a[href]')) || null);
        if (titleText) titleText.textContent = title;
        openModalAndLoad(url, detail.trigger || null);
    }
    document.addEventListener('dlux:dynamic_modal:open', openFromRequest, true);

    // In-modal navigation: a container of links marked [data-dlux-modal-nav], or a
    // single link/button carrying the marker itself with an href or data-url.
    modalBody.addEventListener('click', function(e) {
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        const marked = e.target.closest('[data-dlux-modal-nav]');
        const link = e.target.closest('[data-dlux-modal-nav] a[href]');
        const target = link || marked;
        if (!target) return;
        const url = target.getAttribute('href') || target.dataset.url;
        if (!url) return;
        e.preventDefault();
        openModalAndLoad(url);
    });

    // The headers, pages and sizes of a table in the window: their links are made for the
    // address the window was loaded from, not for the page behind it.
    modalBody.addEventListener('click', function(e) {
        if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        const link = e.target.closest('.dlux-table-shell a[href^="?"]');
        if (!link || link.closest('tbody') || link.target || link.hasAttribute('download') || !currentLoadedUrl) return;
        e.preventDefault();
        const address = new URL(link.getAttribute('href'), new URL(currentLoadedUrl, window.location.href));
        openModalAndLoad(address.pathname + address.search);
    });

    // 2. Load Content via AJAX
    function openModalAndLoad(url, trigger = null) {
        const loadToken = activeLoadToken + 1;
        activeLoadToken = loadToken;
        currentLoadedUrl = url;
        if (url === currentBaseUrl) navStack = [];
        if (headerBack) headerBack.hidden = true;

        // New content is coming — clear any pinned footer from the previous view.
        resetModalFooter();

        const hasPreviousFallback = hasUsablePreviousFallback();

        if (hasPreviousFallback) {
            const overlay = document.createElement('div');
            overlay.className = 'dynamic-modal-overlay position-absolute top-0 start-0 w-100 h-100 d-flex align-items-center justify-content-center';
            overlay.style.zIndex = '1055';
            overlay.style.background = 'var(--bs-body-bg, #fff)';
            overlay.style.opacity = '0.96';
            overlay.innerHTML = `
                <div class="spinner-border text-primary dynamic-modal-spinner-lg" role="status">
                    <span class="visually-hidden"></span>
                </div>
            `;
            overlay.querySelector('.visually-hidden').textContent = loadingLabel();
            modalBody.style.position = 'relative';
            modalBody.appendChild(overlay);
        } else {
            modalBody.style.position = '';
            modalBody.style.minHeight = `${DEFAULT_LOADING_MIN_HEIGHT}px`;
            modalBody.innerHTML = `
                <div class="dynamic-modal-loading-shell w-100 p-4">
                    <div class="d-flex justify-content-between align-items-center mb-4">
                        ${skeletonBlock('42%', '1.4rem')}
                        ${skeletonBlock('18%', '1.1rem')}
                    </div>
                    <div class="row g-3">
                        <div class="col-12 col-md-6 d-grid gap-2">${skeletonBlock('34%', '0.75rem')}${skeletonBlock('100%', '2.4rem')}</div>
                        <div class="col-12 col-md-6 d-grid gap-2">${skeletonBlock('36%', '0.75rem')}${skeletonBlock('100%', '2.4rem')}</div>
                        <div class="col-12 col-md-6 d-grid gap-2">${skeletonBlock('28%', '0.75rem')}${skeletonBlock('86%', '2.4rem')}</div>
                        <div class="col-12 col-md-6 d-grid gap-2">${skeletonBlock('26%', '0.75rem')}${skeletonBlock('72%', '2.4rem')}</div>
                    </div>
                    <div class="d-flex align-items-center justify-content-center mt-4">
                        <div class="spinner-border text-primary" role="status">
                            <span class="visually-hidden"></span>
                        </div>
                    </div>
                </div>
            `;
            const shell = modalBody.querySelector('.dynamic-modal-loading-shell');
            shell.style.minHeight = `${DEFAULT_LOADING_MIN_HEIGHT}px`;
            shell.querySelector('.visually-hidden').textContent = loadingLabel();
            applySkeletonSizes(shell);
        }
        
        // Open at the viewer's active modal-size preference so the dialog is the
        // correct width from the first frame — never inheriting a stale
        // `data-dlux-modal-size` left on <body> by a settings-form live preview or
        // a previously opened modal. Width is driven by the body attribute + CSS.
        if (window.USER_PREFS && window.USER_PREFS.modal_size) {
            document.body.dataset.dluxModalSize = window.USER_PREFS.modal_size;
        }

        dynamicModal.show(trigger);

        let loadResponse = null;
        fetch(url, {
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
        .then(response => {
            if (!response.ok) throw new Error('Network response was not ok');
            loadResponse = response;
            return response.json();
        })
        // What the content uses is there before it is shown.
        .then(data => (window.DluxAssets ? window.DluxAssets.forMarkup(data.html).then(() => data) : data))
        .then(data => {
            if (loadToken !== activeLoadToken) return;
            if (data.html) {
                modalBody.style.minHeight = '';
                renderContent(data.html, loadResponse);
                // The window may not be on the screen yet, so by their classes.
                notices = Array.from(modalBody.querySelectorAll('.alert-danger:not(.d-none, .d-none *, [hidden], [hidden] *)'), words);
            } else if (data.error) {
                showError(data.error);
            }
        })
        .catch(err => {
            if (loadToken !== activeLoadToken) return;
            console.error('Error loading modal content:', err);
            showError(say('request_failed', 'The server could not be reached. Try again.'));
        });
    }

    // Every view the modal shows (a load, or the form re-rendered after a refused
    // submit) goes through here, so its scripts run under the page nonce each time.
    // The body is replaced whole, so listeners bind to fresh nodes only.
    function renderContent(html, response) {
        modalBody.innerHTML = html;
        normalizeModalChrome();
        attachListeners();
        syncHeaderBack();
        if (window.DluxDom) window.DluxDom.runScripts(modalBody, response, isCoreScript);
        notifyContentLoaded();
    }

    // The red notices a form was opened with: they are no answer to a save.
    let notices = [];
    const words = node => node.textContent.trim();

    // The answer to a refused save is drawn from its top; the refused field may be far below.
    // A settings step goes to its setting itself (setup/js/main.js).
    function showFirstRefused() {
        if (modalBody.querySelector('.dlux-system-setup-form')) return;
        const shown = node => node.checkVisibility();
        const refused = Array.from(modalBody.querySelectorAll('.alert-danger, .is-invalid'))
            .find(node => shown(node) && (node.matches('.is-invalid') || !notices.includes(words(node))));
        if (!refused) return;
        // The error stands under its field: both come into view.
        const block = refused.closest('[id^="div_id_"]') || refused;
        const seen = modalBody.getBoundingClientRect(), at = block.getBoundingClientRect();
        if (at.top < seen.top || at.bottom > seen.bottom) block.scrollIntoView({ block: 'center' });
        const control = 'input:not([type="hidden"]), select, textarea, button, [tabindex="0"]';
        const field = refused.matches(control) ? refused
            : refused.matches('.is-invalid') && Array.from(refused.querySelectorAll(control)).find(shown);
        if (!field) return;
        field.focus({ preventScroll: true });
        // A date field opens its calendar on focus, over the error.
        if (field.datepicker) field.datepicker.hide();
    }

    // 3. Attach Listeners to Table Rows (Edit & Delete) and Form Submit
    function attachListeners() {
        // Form interceptor
        const form = modalBody.querySelector('form');
        if (form) {
            form.addEventListener('submit', function(e) {
                e.preventDefault();
                submitForm(form, e.submitter);
            });
        }

        // Edit buttons
        const editBtns = modalBody.querySelectorAll('.dynamic-edit-btn');
        editBtns.forEach(btn => {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                const pk = this.getAttribute('data-pk');
                if (pk) {
                    const editUrl = currentBaseUrl.endsWith('/') ? 
                        currentBaseUrl + pk + '/' : 
                        currentBaseUrl + '/' + pk + '/';
                    navigateWithin(editUrl);
                }
            });
        });

        // Delete buttons
        const delBtns = modalBody.querySelectorAll('.dynamic-delete-btn');
        delBtns.forEach(btn => {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                const pk = this.getAttribute('data-pk');
                if (pk && confirm(deleteQuestion())) {
                    deleteRecord(pk);
                }
            });
        });

        // Back buttons: see goBack(). `data-dlux-back-url` names where Back goes
        // when the modal was opened on this view.
        const backBtns = modalBody.querySelectorAll('.dynamic-back-btn');
        backBtns.forEach(btn => {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                goBack(btn.dataset.dluxBackUrl || '');
            });
        });

        if (window.initDluxDatepickers) window.initDluxDatepickers(modalBody);

        // Pin the standard action bar to the sticky footer (must run last, after the
        // back/edit/delete listeners are attached so moving the bar keeps them).
        syncModalFooter();
        window.DluxEntryClipboard?.init(modalBody);
    }

    // Show a save on the page behind the modal: its tables of the saved model are
    // redrawn in place (tables/js/refresh.js), then `stay` runs. When the page has
    // none, or shows more of the record than they do, it is shown anew: in place where
    // base/js/inplace.js runs, with a page load otherwise. `leftAt` is the count of deeds when
    // the window was closed.
    function showSaved(model, token, leftAt, stay, beforeReload) {
        const redraw = model && window.DluxTables ? window.DluxTables.refresh(model) : Promise.resolve(false);
        redraw.then(redrawn => {
            const current = token === activeLoadToken;
            if (redrawn) {
                if (current) stay();
                return;
            }
            // Meanwhile the viewer opened something else in the modal: leave it be.
            if (!current && modalEl.classList.contains('show')) return;
            if (!current) {
                tell(say('settings_step_saved', 'Saved.'), 'success');
                showPageAnew(leftAt());
                return;
            }
            // Closing the first setup of a profile records it as skipped.
            if (!beforeReload && window.DluxInplace && !modalEl.querySelector('[data-dlux-skip-setup]')) {
                modalEl.addEventListener('hidden.bs.modal', showPageInPlace, { once: true });
                stay();
                return;
            }
            if (beforeReload) beforeReload();
            else keepFocusPlace();
            window.location.reload();
        });
    }

    // Close the modal after its save. What was typed is stored, so the unsaved-changes
    // guard is told to let it go.
    function closeSaved(model) {
        let asked = false;
        const onHide = () => { asked = true; };
        savedModel = model || '';
        modalEl.addEventListener('hide.bs.modal', onHide, { capture: true, once: true });
        modalEl.dataset.dluxUnsavedRelease = 'true';
        dynamicModal.hide();
        delete modalEl.dataset.dluxUnsavedRelease;
        if (!asked) {
            // Bootstrap ignores hide() while the modal is still opening, or closing already.
            modalEl.removeEventListener('hide.bs.modal', onHide, { capture: true });
            if (modalEl.classList.contains('show')) {
                modalEl.addEventListener('shown.bs.modal', () => closeSaved(model), { once: true });
            }
        }
    }

    // What was told below, with its notice. One that is still shown goes along when the page is replaced,
    // and one is `carried` (since when) while this script shows the page anew, however long that takes.
    let told = [];
    const unread = one => one.notice instanceof Element && one.notice.parentElement;

    /** Tell what became of a save whose form is no longer there, above whatever is shown now. */
    function tell(message, kind) {
        // Without notices on this page a loss is still told.
        if (kind === 'error' && !document.querySelector('template[data-dlux-flash-template]')) {
            window.alert(message);
            return;
        }
        const notice = window.showToast && window.showToast(message, kind);
        // What was typed is gone, so it stays until it is read.
        if (kind === 'error' && notice instanceof Element) notice.dataset.autoclose = 'false';
        told = told.filter(unread).concat({ message, kind, notice, carried: 0 });
    }

    /** The notices that went with the part of the page they stood in. */
    function tellAgain() {
        const gone = told.filter(one => unread(one) && !one.notice.isConnected);
        told = told.filter(one => !gone.includes(one));
        told.forEach(one => { one.carried = 0; });
        gone.forEach(({ message, kind }) => tell(message, kind));
    }
    document.addEventListener('dlux:page-content-loaded', tellAgain);

    window.addEventListener('pagehide', () => {
        const kept = told.filter(one => unread(one) || Date.now() - one.carried < 20000).map(({ message, kind }) => [message, kind]);
        if (!kept.length) return;
        try {
            sessionStorage.setItem(TOLD_KEY, JSON.stringify([Date.now(), kept]));
        } catch (_error) {
            // The save stands; only its notice is lost.
        }
    });

    /** The window was closed, or shows another view, before its save was stored: the page or
     *  that view shows it nevertheless. */
    async function showLateSave(data, leftAt) {
        const inWindow = modalEl.classList.contains('show');
        const onList = inWindow && !data.refresh_parent && currentLoadedUrl === currentBaseUrl && !modalBody.querySelector('form');
        const onPage = !onList && (data.refresh_parent || data.add_more || data.redirect_url);
        const active = document.activeElement;
        if (onList) openModalAndLoad(currentLoadedUrl);
        const redrawn = Boolean(onPage && data.saved_model && window.DluxTables) && await window.DluxTables.refresh(data.saved_model);
        if (redrawn) tellAgain();
        // One that goes on elsewhere may have stored nothing yet.
        if (!data.redirect_url) tell(say('settings_step_saved', 'Saved.'), 'success');
        if (onPage && !redrawn) await showPageAnew(leftAt());
        else if (redrawn && quiet(leftAt())) giveFocusBack();
        else if (redrawn && active && !active.isConnected) focusTable(data.saved_model);
    }

    // Nothing can be typed into `form`, nor sent again, while it is saved: the answer takes its place, and what was
    // typed until then would be lost. Returns what lets it go again.
    function holdForm(form, active) {
        const focused = form.contains(active) || Array.from(form.elements).includes(active) ? active : null;
        const pinned = Array.from(form.elements).filter(field => (
            !form.contains(field) && !field.disabled && (field.type === 'submit' || field.matches('input, select, textarea'))));
        form.inert = true;
        pinned.forEach(field => { field.disabled = true; });
        // Outside the window, Tab and Escape would answer the page behind it.
        if (focused) modalEl.focus({ preventScroll: true });
        return () => {
            form.inert = false;
            pinned.forEach(field => { field.disabled = false; });
            if (focused && [modalEl, document.body].includes(document.activeElement)) focused.focus({ preventScroll: true });
        };
    }

    // 4. Form Submission Logic
    function submitForm(form, submitter) {
        if (form.inert) return; // Held by a save that is under way.
        const submittedAction = submitter && submitter.name && !submitter.disabled
            ? { name: submitter.name, value: submitter.value || '' } : null;
        // The submit button may have been relocated into the sticky footer
        // (associated back via the form= attribute), so look there too.
        const submitBtn = submitter || form.querySelector('[type="submit"]')
            || (footer && footer.querySelector('[type="submit"]'));
        // Shared loading-button spinner for the lifetime of the POST. Falls back
        // to a plain disable if the helper somehow isn't loaded.
        const loadingButton = window.DluxLoadingButton;
        // Before the button is switched off, which takes the focus from it.
        const active = document.activeElement;
        const submitHandle = (submitBtn && loadingButton)
            ? loadingButton.start(submitBtn, { keepText: true })
            : null;
        if (submitBtn && !submitHandle) submitBtn.disabled = true;
        const releaseSubmit = () => {
            if (submitHandle) submitHandle.stop();
            else if (submitBtn) submitBtn.disabled = false;
        };

        const submitLoadToken = activeLoadToken;
        const formData = new FormData(form);
        if (submittedAction) {
            formData.append(submittedAction.name, submittedAction.value);
        }
        const letGo = holdForm(form, active);
        const actionUrl = form.getAttribute('action') || currentBaseUrl;

        // Resolve absolute URL for action
        const fetchUrl = new URL(actionUrl, window.location.origin);

        const wasShown = modalEl.classList.contains('show');
        // Whoever can save is still here: that was a download.
        leaving = false;
        // While the window is still fading out, and once it is gone: another may have been closed since.
        let left = null;
        modalEl.addEventListener('hidden.bs.modal', () => { left = closedAt; }, { once: true });
        const leftAt = () => left ?? closedAt;
        // The window was closed or shows another view: this form is not there any more.
        const isLeft = () => submitLoadToken !== activeLoadToken || (wasShown && !modalEl.classList.contains('show'));

        // No form came back: this one stays with what was typed, and says why above it.
        const notSaved = message => {
            releaseSubmit();
            letGo();
            if (window.dluxUnsavedGuard) window.dluxUnsavedGuard.submitCalledOff(form);
            const notice = document.createElement('div');
            notice.className = 'alert alert-danger';
            notice.setAttribute('role', 'alert');
            notice.dataset.dluxNotSaved = '';
            notice.textContent = message;
            modalBody.prepend(notice);
            notice.scrollIntoView({ block: 'nearest' });
        };
        modalBody.querySelectorAll('[data-dlux-not-saved]').forEach(notice => notice.remove());

        let submitResponse = null;
        const send = password => {
            if (password) formData.set('current_password', password);
            return window.dluxSendForm(form, fetchUrl, formData).then(({ response, data }) => {
                submitResponse = response;
                return data;
            });
        };
        // Some saves need the current password; the form stays as it was typed meanwhile.
        const whenAsked = window.dluxConfirmPassword && window.dluxConfirmPassword.whenAsked;
        (whenAsked ? whenAsked(send) : send(''))
        .then(data => {
            const gone = isLeft();
            if (!data || gone) releaseSubmit();
            if (!data) {
                if (gone) return;
                letGo();
                if (window.dluxUnsavedGuard) window.dluxUnsavedGuard.submitCalledOff(form);
                return;
            }
            if (data.success && Array.isArray(data.assets) && data.assets.length) {
                document.dispatchEvent(new CustomEvent('dlux:managed-assets-uploaded', {
                    detail: { assets: data.assets },
                }));
            }
            if (gone) {
                if (data.success) {
                    showLateSave(data, leftAt);
                    return;
                }
                if (data.noAnswer) {
                    tell(data.error, 'error');
                    showWhatIsStored(leftAt());
                    return;
                }
                tell([say('save_form_left',
                    'What you entered in the form you left was not saved. Open it again and enter it once more.'),
                data.signedOut || data.error].filter(Boolean).join(' '), 'error');
                return;
            }
            if (data.success) {
                unanswered = false;
                // A save that goes on elsewhere on this site.
                const next = typeof data.redirect_url === 'string' ? new URL(data.redirect_url, window.location.href) : null;
                if (next && next.origin === window.location.origin) {
                    clearModalState();
                    window.location.assign(next.href);
                    return;
                }
                // A save that goes on at another view of the same window.
                if (typeof data.show_url === 'string') {
                    navStack = [];
                    currentBaseUrl = data.show_url;
                    if (data.show_title && titleText) titleText.textContent = data.show_title;
                    openModalAndLoad(currentBaseUrl);
                    return;
                }
                if (data.add_more) {
                    if (data.add_more_url) currentBaseUrl = data.add_more_url;
                    // "Save and add more": show the new record in the page's table, then
                    // a fresh form. A page that has to load again (preserving the current
                    // URL/query) reopens this modal from the persisted modal state.
                    showSaved(data.saved_model, submitLoadToken, leftAt, () => openModalAndLoad(currentBaseUrl), persistModalState);
                    return;
                }
                // A save made deeper in a stacked modal returns to the surface the
                // modal was opened on, never to the page behind it: the record was
                // reached from that list, and the list is what has to be redrawn.
                if (data.refresh_parent && (data.close_modal || currentLoadedUrl === currentBaseUrl)) {
                    clearModalState();
                    showSaved(data.saved_model, submitLoadToken, leftAt, () => {
                        releaseSubmit();
                        closeSaved(data.saved_model);
                    });
                    return;
                }
                if (data.reload_current) {
                    openModalAndLoad(currentLoadedUrl);
                    return;
                }
                // Refresh the list and clear the form by reloading the base URL
                openModalAndLoad(currentBaseUrl);
            } else if (data.html) {
                // Form validation failed: render the new HTML form with errors.
                // syncModalFooter()/resetModalFooter() rebuild the footer from the
                // fresh markup, discarding this (busy) button — no restore needed.
                renderContent(data.html, submitResponse);
                if (window.dluxUnsavedGuard) {
                    window.dluxUnsavedGuard.submitRefused(form, modalBody.querySelector('form[data-dlux-unsaved-guard]'));
                }
                // Once the scripts of the fields have put them in their places.
                requestAnimationFrame(showFirstRefused);
            } else {
                unanswered = unanswered || Boolean(data.noAnswer);
                notSaved(data.error || say('settings_not_saved', 'Not saved'));
            }
        })
        .catch(err => {
            console.error('Error saving form:', err);
            // It may have been stored before the connection broke.
            if (!isLeft()) {
                unanswered = true;
                notSaved(window.dluxNoAnswer());
                return;
            }
            releaseSubmit();
            tell(window.dluxNoAnswer(), 'error');
            showWhatIsStored(leftAt());
        });
    }
    
    // 5. Delete Logic
    function buildRelatedText(related) {
        if (!related || typeof related !== 'object') return '';
        const lines = [];
        Object.keys(related).forEach(function (group) {
            const items = Array.isArray(related[group]) ? related[group] : [];
            if (!items.length) return;
            lines.push(group + ': ' + items.join(', '));
        });
        return lines.length ? '\n\n' + lines.join('\n') : '';
    }

    window.dluxRelatedText = buildRelatedText;

    function deleteRecord(pk, explicitDeleteUrl) {
        const deleteUrl = explicitDeleteUrl || (currentBaseUrl.endsWith('/') ?
            currentBaseUrl + 'delete/' + pk + '/' : 
            currentBaseUrl + '/delete/' + pk + '/');
            
        // Must send CSRF token!
        let csrfToken = '';
        const csrfInput = modalBody.querySelector('input[name="csrfmiddlewaretoken"]');
        if (csrfInput) {
            csrfToken = csrfInput.value;
        } else {
            // Fallback to meta tag if present
            const metaCsrf = document.querySelector('meta[name="csrf-token"]');
            if (metaCsrf) csrfToken = metaCsrf.getAttribute('content');
            // Or try document cookie
            else {
                const name = 'csrftoken=';
                const decodedCookie = decodeURIComponent(document.cookie);
                const ca = decodedCookie.split(';');
                for(let i = 0; i <ca.length; i++) {
                    let c = ca[i];
                    while (c.charAt(0) == ' ') { c = c.substring(1); }
                    if (c.indexOf(name) == 0) { csrfToken = c.substring(name.length, c.length); break; }
                }
            }
        }

        fetch(deleteUrl, {
            method: 'POST',
            headers: { 
                'X-Requested-With': 'XMLHttpRequest',
                'X-CSRFToken': csrfToken
            }
        })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                openModalAndLoad(currentBaseUrl);
            } else {
                alert((data.error || say('delete_blocked_title', 'This cannot be deleted.')) + buildRelatedText(data.related));
            }
        })
        .catch(err => {
            console.error('Error deleting record:', err);
            alert(say('request_failed', 'The server could not be reached. Try again.'));
        });
    }

    function showError(msg) {
        modalBody.style.minHeight = '';
        modalBody.innerHTML = `
            <div class="text-center p-5 text-danger">
                <i class="bi bi-exclamation-circle display-1 mb-3"></i>
                <p></p>
            </div>`;
        modalBody.querySelector('p').textContent = msg;
        syncHeaderBack();
    }

    // 6. Context Menu Integration (Catch events fired by auto-generated tables)
    modalEl.addEventListener('dlux:record:edit', function(e) {
        if (!modalEl.classList.contains('show')) return;
        e.stopPropagation();
        
        const data = e.detail.data;
        if (!data || !data.id) return;
        
        const editUrl = currentBaseUrl.endsWith('/') ? 
            currentBaseUrl + data.id + '/' : 
            currentBaseUrl + '/' + data.id + '/';
        openModalAndLoad(editUrl);
    });

    modalEl.addEventListener('dlux:record:delete', function(e) {
        if (!modalEl.classList.contains('show')) return;
        e.preventDefault();
        e.stopPropagation();
        
        const data = e.detail.data;
        if (!data || !data.id) return;
        
        if (confirm(deleteQuestion(data.name))) {
            deleteRecord(data.id, data.delete_url);
        }
    });

    modalEl.addEventListener('dlux:record:view', function(e) {
        if (!modalEl.classList.contains('show')) return;
        e.stopPropagation();
        
        const data = e.detail.data;
        if (!data || !data.id) return;
        
        const viewUrl = currentBaseUrl.endsWith('/') ? 
            currentBaseUrl + data.id + '/?action=view' : 
            currentBaseUrl + '/' + data.id + '/?action=view';
        navigateWithin(viewUrl);
    });

    try {
        const savedState = JSON.parse(sessionStorage.getItem(MODAL_STATE_KEY) || 'null');
        if (savedState && savedState.url) {
            currentBaseUrl = savedState.url;
            if (titleText && savedState.title) {
                titleText.textContent = savedState.title;
            }
            openModalAndLoad(savedState.url);
        }
    } catch (error) {
        clearModalState();
    }

    try {
        const [page, url, at] = JSON.parse(sessionStorage.getItem(FOCUS_KEY)) || [];
        sessionStorage.removeItem(FOCUS_KEY);
        if (url && page === window.location.href && Date.now() - at < 20000) {
            openerUrl = url;
            giveFocusBack();
        }
    } catch (_error) {
        // Nothing was kept.
    }

    try {
        const [at, kept] = JSON.parse(sessionStorage.getItem(TOLD_KEY)) || [];
        sessionStorage.removeItem(TOLD_KEY);
        if (kept && Date.now() - at < 60000) kept.forEach(([message, kind]) => tell(message, kind));
    } catch (_error) {
        // Nothing was kept.
    }

    // First-login Initial User Setup: auto-open its dynamic modal once (unless another
    // modal is being restored from saved state).
    try {
        const autoTrigger = document.querySelector('[data-dynamic-modal][data-dlux-auto-open]');
        let hasSavedModal = false;
        try {
            const st = JSON.parse(sessionStorage.getItem(MODAL_STATE_KEY) || 'null');
            hasSavedModal = !!(st && st.url);
        } catch (e) { hasSavedModal = false; }
        if (autoTrigger && !hasSavedModal) {
            autoTrigger.click();
        }
    } catch (e) { /* no-op */ }

    // Initial User Setup: "Skip for now", and closing the modal without saving (X, Escape,
    // the backdrop), POST skip=1, which marks the profile configured so onboarding does not
    // come back on the next page. syncModalFooter() has moved the button out of its <form>
    // into the footer, so the token is read through the button's form owner (the form=
    // association), with the page's csrf-token meta as the fallback. A save reloads the
    // page instead of hiding the modal, so it never reaches the close handler.
    let onboardingSkipSent = false;

    function recordOnboardingSkip(skipBtn) {
        onboardingSkipSent = true;
        const url = skipBtn.getAttribute('data-url');
        const form = skipBtn.form || skipBtn.closest('form');
        const csrfInput = form ? form.querySelector('[name=csrfmiddlewaretoken]') : null;
        const csrfMeta = document.querySelector('meta[name="csrf-token"]');
        const csrf = (csrfInput && csrfInput.value) || (csrfMeta && csrfMeta.content) || '';
        const body = new FormData();
        body.append('skip', '1');
        if (csrf) body.append('csrfmiddlewaretoken', csrf);
        return fetch(url, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json', 'X-CSRFToken': csrf },
            body: body,
            // A close followed at once by a click elsewhere must not cancel the request.
            keepalive: true,
        }).then(function (response) {
            if (!response.ok) {
                throw new Error('Skip request failed (HTTP ' + response.status + ').');
            }
        });
    }

    document.body.addEventListener('click', function(e) {
        const skipBtn = e.target.closest('[data-dlux-skip-setup]');
        if (!skipBtn) return;
        e.preventDefault();
        skipBtn.disabled = true;
        recordOnboardingSkip(skipBtn)
            .then(function () {
                // The profile is now marked configured server-side. Clear any persisted
                // modal state so the reloaded page does not re-open onboarding.
                clearModalState();
                window.location.reload();
            })
            .catch(function () {
                // Not recorded, so a reload would only re-open onboarding. Close it for
                // this page instead; the next page offers it again.
                skipBtn.disabled = false;
                dynamicModal.hide();
            });
    });

    modalEl.addEventListener('hide.bs.modal', function () {
        const skipBtn = modalEl.querySelector('[data-dlux-skip-setup]');
        if (!skipBtn || onboardingSkipSent) return;
        // Closed without saving: the same as "Skip for now", without the reload. If it is
        // refused, the next page offers onboarding again.
        recordOnboardingSkip(skipBtn).catch(function () { /* not recorded */ });
    });

    // Requests made before this script ran (base_head.js kept them), oldest first.
    const earlyRequests = window.DluxModalRequests;
    window.DluxModalRequests = null;
    if (Array.isArray(earlyRequests)) earlyRequests.forEach(openFromRequest);
});
