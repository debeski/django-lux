(function () {
    'use strict';

    // A page script can ask for the dynamic modal (dlux:dynamic_modal:open) before
    // dynamic_modal/js/main.js runs, at load or on DOMContentLoaded. Keep those
    // requests; main.js replays them once it listens and sets this to null.
    window.DluxModalRequests = [];
    document.addEventListener('dlux:dynamic_modal:open', function (event) {
        if (Array.isArray(window.DluxModalRequests)) window.DluxModalRequests.push(event);
    }, true);

    const headData = document.currentScript?.dataset || {};
    // The page font, set through the CSSOM: a style-src 'self' policy blocks
    // inline style elements, not this. The page stylesheet carries the defaults.
    if (headData.fallbackFont) {
        document.documentElement.style.setProperty('--dlux-font-fallback', `'${headData.fallbackFont}', sans-serif`);
    }
    if (headData.mainFont) {
        document.documentElement.style.setProperty('--dlux-main-font', `'${headData.mainFont}', sans-serif`);
    }

    const clipboardUser = headData.clipboardUser;
    if (clipboardUser !== undefined) {
        try {
            const prefix = 'dlux:entry-clipboard:';
            for (const key of Object.keys(sessionStorage)) {
                if (key.startsWith(prefix) && (!clipboardUser || key !== prefix + clipboardUser)) sessionStorage.removeItem(key);
            }
            sessionStorage.setItem('dlux:entry-clipboard-owner', clipboardUser);
        } catch (_) {}
        // The copy of a settings form (setup/js/state.js) can hold typed passwords, and
        // only the first-run wizard reads it back after a load, on its own address. A
        // signed-out page keeps it, for a session that ended during the setup, and so
        // does a preview frame, which shares the storage of the form around it.
        if (clipboardUser && window === window.top) {
            const forgetSettingsForms = function () {
                try {
                    const prefix = 'dlux.systemSetupState:';
                    for (const key of Object.keys(sessionStorage)) {
                        if (key.startsWith(prefix) && key.slice(prefix.length).split('?')[0] !== window.location.pathname) sessionStorage.removeItem(key);
                    }
                } catch (_) {}
            };
            forgetSettingsForms();
            document.addEventListener('dlux:page-content-loaded', forgetSettingsForms);
        }
        window.addEventListener('pageshow', event => {
            if (!event.persisted) return;
            try {
                if (sessionStorage.getItem('dlux:entry-clipboard-owner') !== clipboardUser) {
                    window.dispatchEvent(new Event('dlux:clipboard:identity-changed'));
                    window.location.reload();
                }
            } catch (_) {}
        });
    }

    // Shared by deferred feature scripts: JSON from a string, or `fallback`.
    window.dluxParseJson = function (text, fallback) {
        try {
            return JSON.parse(text || '');
        } catch (_error) {
            return fallback;
        }
    };

    // The Latin letter of a Ctrl/Cmd shortcut, or ''. A layout with other letters (Arabic)
    // reports its own in `key`, so there the place on the keyboard counts. AltGr arrives
    // as Ctrl+Alt on Windows, and Ctrl+Shift belongs to the browser.
    window.dluxShortcutKey = function (event) {
        if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.isComposing) return '';
        const key = event.key || '';
        if (/^[a-z]$/i.test(key)) return key.toLowerCase();
        const place = /[^\x00-\x7f]/.test(key) && /^Key([A-Z])$/.exec(event.code || '');
        return place ? place[1].toLowerCase() : '';
    };

    function parseJsonScript(id, fallback) {
        const element = document.getElementById(id);
        if (!element) {
            return fallback;
        }

        try {
            return JSON.parse(element.textContent) || fallback;
        } catch (_error) {
            return fallback;
        }
    }

    window.USER_PREFS = parseJsonScript('user-prefs-data', {});
    // The strings script that base.html loads just before this one has set
    // DLUX_STRINGS already; a settings preview embeds the table instead.
    window.DLUX_STRINGS = parseJsonScript('dlux-strings-data', null) || window.DLUX_STRINGS || {};
    // Compatibility until 1.26.0 (docs/deprecation-countdown.md): project scripts
    // that parse the old embedded block get the table, serialised only if read.
    if (!document.getElementById('dlux-strings-data') && document.head) {
        const legacyStrings = document.createElement('script');
        legacyStrings.type = 'application/json';
        legacyStrings.id = 'dlux-strings-data';
        Object.defineProperty(legacyStrings, 'textContent', {
            get: function () { return JSON.stringify(window.DLUX_STRINGS || {}); },
        });
        document.head.appendChild(legacyStrings);
    }

    // Path prefix dlux is mounted under ("/" at root, e.g. "/en/" behind an
    // i18n language prefix or a sub-path mount). dlux JS uses root-relative
    // paths like "/sys/api/preferences/update/"; those 404 under a prefix, so
    // dluxUrl() rewrites a root-relative path onto the real mount prefix.
    var rawPrefix = parseJsonScript('dlux-url-prefix', '/');
    var rawUrls = parseJsonScript('dlux-url-data', {});
    if (typeof rawPrefix !== 'string' || !rawPrefix) {
        rawPrefix = '/';
    }
    if (!rawUrls || typeof rawUrls !== 'object' || Array.isArray(rawUrls)) {
        rawUrls = {};
    }
    if (rawPrefix.charAt(0) !== '/') { rawPrefix = '/' + rawPrefix; }
    if (rawPrefix.charAt(rawPrefix.length - 1) !== '/') { rawPrefix += '/'; }
    window.DLUX_URL_PREFIX = rawPrefix;
    window.DLUX_URLS = rawUrls;
    window.dluxUrl = function (path) {
        if (!path || typeof path !== 'string') { return path; }
        // Leave absolute URLs (http(s)://, //host) and already-prefixed paths alone.
        if (/^(https?:)?\/\//.test(path)) { return path; }
        var prefix = window.DLUX_URL_PREFIX || '/';
        if (prefix !== '/' && path.indexOf(prefix) === 0) { return path; }
        return prefix + path.replace(/^\/+/, '');
    };
    window.dluxEndpoint = function (name, params, fallbackPath) {
        var path = (window.DLUX_URLS && window.DLUX_URLS[name]) || fallbackPath || '';
        if (!path || typeof path !== 'string') { return path; }
        Object.keys(params || {}).forEach(function (key) {
            path = path.split('__' + key + '__').join(encodeURIComponent(String(params[key])));
        });
        return window.dluxUrl(path);
    };
    window.DLUX_THEME_NAMES = parseJsonScript('dlux-theme-names', ['light']);
    window.DLUX_CONFIG = parseJsonScript('dlux-config-data', {});
    window.DLUX_FONT_FAMILIES = parseJsonScript('dlux-font-families', {});

    window.USER_PREFS._lang = document.documentElement.getAttribute('lang') || 'en';
    window.USER_PREFS._dir = document.documentElement.getAttribute('dir') || 'ltr';

    const allowedThemes = Array.isArray(window.DLUX_THEME_NAMES) && window.DLUX_THEME_NAMES.length
        ? window.DLUX_THEME_NAMES
        : ['light'];
    const defaultTheme = window.DLUX_CONFIG.default_theme || allowedThemes[0] || 'light';
    const savedTheme = window.USER_PREFS.theme || localStorage.getItem('appTheme') || defaultTheme;
    const themeToApply = allowedThemes.includes(savedTheme) ? savedTheme : defaultTheme;
    const savedAccessibility = window.USER_PREFS.accessibility || localStorage.getItem('accessibilityMode');

    document.documentElement.classList.add(`theme-${themeToApply}`);

    const allowedFonts = window.DLUX_CONFIG.allowed_fonts || [];
    const savedFont = window.USER_PREFS.font || localStorage.getItem('appFont');
    if (savedFont && (allowedFonts.length === 0 || allowedFonts.includes(savedFont))) {
        const familyName = window.DLUX_FONT_FAMILIES[savedFont];
        if (familyName) {
        document.documentElement.style.setProperty('--dlux-main-font', `'${familyName}', sans-serif`);
        }
    }

    if (savedAccessibility) {
        let modes = [];
        try {
            modes = Array.isArray(savedAccessibility)
                ? savedAccessibility
                : (savedAccessibility.trim().startsWith('[') ? JSON.parse(savedAccessibility) : [savedAccessibility]);
        } catch (_error) {
            modes = [savedAccessibility];
        }

        modes.forEach((mode) => {
            if (mode) {
                document.documentElement.classList.add(`accessibility-${mode}`);
            }
        });
    }

    // The file field script replaces this. On a page that started without a file field,
    // a project script that calls it for markup of its own brings the script.
    window.initFileFieldWidgets = window.initFileFieldWidgets || function pending(scope) {
        const bring = () => {
            if (!window.DluxAssets || !(scope || document).querySelector('[data-dlux-file-widget]')) return;
            window.DluxAssets.load('uploads').then(() => {
                if (window.initFileFieldWidgets !== pending) window.initFileFieldWidgets(scope);
            }).catch(() => {});
        };
        if (window.DluxAssets) bring();
        else document.addEventListener('DOMContentLoaded', bring);
    };
})();
