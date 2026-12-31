(function () {
    'use strict';

    // Entrance animations ([data-dlux-reveal], base/css/main.css) play once. By
    // now they are over, so an element moved later (a reordered card, a tab
    // switch) keeps still instead of fading in again.
    window.setTimeout(function () {
        document.documentElement.classList.add('dlux-reveal-done');
    }, 2000);

    const NOTICE_LOOKS = {
        success: ['alert-success', 'bi-check-circle-fill'],
        info: ['alert-info', 'bi-info-circle-fill'],
        warning: ['alert-warning', 'bi-exclamation-triangle-fill'],
        error: ['alert-danger', 'bi-x-octagon-fill'],
    };

    /**
     * Show a short notice without a page load, drawn and timed like the server's own
     * (notifications/messages.html). `kind`: info (default), success, warning or error.
     * Returns the notice, or null when notices are switched off. A project's own
     * window.showToast stays.
     */
    window.showToast = window.showToast || function (text, kind) {
        const template = document.querySelector('template[data-dlux-flash-template]');
        const words = String(text || '').trim();
        if (!template || !words) return null;
        const fresh = document.importNode(template.content, true).firstElementChild;
        const notice = fresh.querySelector('.alert');
        const [look, icon] = NOTICE_LOOKS[kind === 'danger' ? 'error' : kind] || NOTICE_LOOKS.info;
        notice.classList.add(look);
        notice.setAttribute('role', look === 'alert-danger' ? 'alert' : 'status');
        notice.querySelector('.dlux-alert__icon').className = `bi ${icon} dlux-alert__icon`;
        notice.querySelector('.dlux-alert__message').textContent = words;
        // Beside the notices that show already; else at the end of the page, above an open window.
        let box = Array.from(document.querySelectorAll('[data-dlux-flash-timeout]'))
            .find((element) => element.querySelector('.alert') || element.parentElement === document.body);
        if (!box) {
            box = fresh;
            box.replaceChildren();
            document.body.append(box);
        }
        const most = Math.max(1, parseInt(box.dataset.dluxFlashMaxVisible || '', 10) || 3);
        const shown = Array.from(box.querySelectorAll('.alert:not(.dlux-alert--closing)'));
        shown.slice(0, Math.max(0, shown.length - most + 1)).forEach((old) => old.remove());
        box.append(notice);
        return notice;
    };

    const tokenOf = (page) => page.querySelector('meta[name="csrf-token"]');
    const userOf = (page) => page.querySelector('script[data-clipboard-user]')?.getAttribute('data-clipboard-user');

    const read = (html) => new DOMParser().parseFromString(html, 'text/html');

    /** Whether `page` was drawn for nobody, or for another person than this one. */
    function drawnForOthers(page) {
        const user = userOf(page);
        return tokenOf(page) && user !== userOf(document) ? { signedOut: true, someoneElse: Boolean(user) } : null;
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
     * `error`; `signedOut` is that reason without what to do about it. Rejects without an answer.
     */
    window.dluxSendForm = async function (form, address, values) {
        const say = window.dluxString;
        const send = async function () {
            const response = await window.fetch(address, {
                method: 'POST',
                mode: 'same-origin',
                headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: values,
            });
            const text = await response.text();
            const data = window.dluxParseJson(text, null);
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
            data.error = !answer.data && [502, 504].includes(response.status) ? window.dluxNoAnswer()
                : `${say('settings_not_saved', 'Not saved')} (HTTP ${response.status})`;
        }
        return { response, data };
    };

    /** What to say about a save that brought no answer. */
    window.dluxNoAnswer = () => window.dluxString(
        'save_no_answer', 'The server did not answer, so this may already be saved. Check before you save again.');

    function ensureArabicDatepickerLocale() {
        if (!window.Datepicker || !window.Datepicker.locales) {
            return;
        }

        if (!window.Datepicker.locales.ar) {
            window.Datepicker.locales.ar = {
                days: ['الأحد', 'الإثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت'],
                daysShort: ['أحد', 'إثن', 'ثلا', 'أرب', 'خم', 'جم', 'سبت'],
                daysMin: ['ح', 'ن', 'ث', 'ر', 'خ', 'ج', 'س'],
                months: ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر'],
                monthsShort: ['ينا', 'فبر', 'مار', 'أبر', 'ماي', 'يون', 'يول', 'أغس', 'سبت', 'أكت', 'نوف', 'ديس'],
                today: 'اليوم',
                clear: 'مسح',
                titleFormat: 'MM y',
            };
        }
    }

    function dluxDatepickerOptions() {
        const options = {
            format: 'yyyy-mm-dd',
            autohide: true,
            buttonClass: 'btn',
        };

        if ((document.documentElement.getAttribute('lang') || 'en') === 'ar') {
            ensureArabicDatepickerLocale();
            options.language = 'ar';
        }

        return options;
    }

    /** The library works out a wrong place on a zoomed page (Large Text): the calendar goes below its field, or above. */
    function placeCalendar(input) {
        const calendar = input.datepicker.picker.element;
        calendar.style.translate = '';
        if (window.DluxDom.zoom() === 1) return;
        const field = input.getBoundingClientRect();
        const box = calendar.getBoundingClientRect();
        const scale = box.width / calendar.offsetWidth;
        const around = input.closest('dialog')?.getBoundingClientRect() || { left: 0, right: window.innerWidth };
        const left = Math.max(around.left + 4, Math.min(field.left, around.right - box.width - 4));
        const below = field.bottom + box.height <= window.innerHeight;
        const top = below ? field.bottom : Math.max(4, field.top - box.height);
        calendar.style.translate = `${(left - box.left) / scale}px ${(top - box.top) / scale}px`;
    }

    const DATE_FIELDS = '.dlux-datepicker, .flatpickr';

    window.initDluxDatepickers = function (scope) {
        const root = scope || document;
        if (!window.Datepicker) {
            // The first date field on this page: its files come now (dlux/lazy_assets.py).
            if (window.DluxAssets && root.querySelector(DATE_FIELDS)) {
                window.DluxAssets.load('dates').then(function () {
                    if (window.Datepicker) window.initDluxDatepickers(root);
                }).catch(function () {});
            }
            return;
        }

        root.querySelectorAll(DATE_FIELDS).forEach(function (input) {
            if (!(input instanceof HTMLInputElement) || input.type === 'hidden') {
                return;
            }
            if (input.dataset.dluxDatepickerReady === 'true') {
                return;
            }
            input.setAttribute('autocomplete', 'off');
            input.dataset.dluxDatepickerReady = 'true';
            new Datepicker(input, dluxDatepickerOptions());
            input.addEventListener('show', function () { placeCalendar(input); });
        });
    };

    document.addEventListener('DOMContentLoaded', function () {
        function prepare(root) {
            root.querySelectorAll('[data-inline-width]').forEach(function (element) {
                element.style.width = element.dataset.inlineWidth || '';
            });
            window.initDluxDatepickers(root);
        }

        prepare(document);

        function closeAlert(message) {
            if (!message || !message.isConnected) {
                return;
            }
            message.classList.add('dlux-alert--closing');
            message.setAttribute('aria-hidden', 'true');
            setTimeout(function () {
                if (message.isConnected) {
                    message.remove();
                }
            }, 260);
        }

        // Auto-hide is OPT-IN, not the default. Only alerts explicitly marked
        // data-autohide="true" fade out on their own. The Dlux flash/notification
        // template stamps that attribute on its messages, so real notifications
        // still auto-dismiss — but every other .alert on the page (modal notices,
        // form warnings, inline hints) now stays until the user dismisses it, with
        // no opt-out attribute needed. data-autoclose="false" still force-pins an
        // alert that would otherwise auto-hide (kept for backward compatibility).
        function autoHide(message) {
            const container = message.closest('[data-dlux-flash-timeout]');
            const configuredTimeout = container ? parseInt(container.dataset.dluxFlashTimeout || '', 10) : NaN;
            const timeout = Number.isFinite(configuredTimeout) ? configuredTimeout : 3200;
            if (timeout <= 0) {
                return;
            }
            setTimeout(function () {
                closeAlert(message);
            }, timeout);
        }

        const autoHidden = '.alert[data-autohide="true"]:not([data-autoclose="false"])';
        document.querySelectorAll(autoHidden).forEach(autoHide);
        // Notices that arrive without a page load.
        if (window.DluxDom) window.DluxDom.onAdded(`[data-dlux-flash-timeout] ${autoHidden}`, autoHide);
        // The parts of a page switched in place (base/js/inplace.js).
        document.addEventListener('dlux:page-content-loaded', function (event) {
            event.detail.parts.forEach(function (part) {
                prepare(part);
                part.querySelectorAll(autoHidden).forEach(function (message) {
                    if (!message.closest('[data-dlux-flash-timeout]')) autoHide(message);
                });
            });
        });
    });
})();
