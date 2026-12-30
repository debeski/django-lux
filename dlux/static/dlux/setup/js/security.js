/* Setup wizard: security and access options.
 *
 * Public page, public registration, client-IP resolution, auth hardening and
 * the login page layout. Small in lines, large in consequence — this is the UI
 * whose enabled/disabled state DSRP-1 requires to match what the backend will
 * accept.
 *
 * Depends on setup/js/dom.js, which must load first.
 */
(function (root) {
    'use strict';

    const {
        getNamedField,
        getNamedFieldInputs,
        getNamedFieldValue,
        setNamedFieldDisabled,
        dependentReason,
        setDependentFieldEnabled
    } = root.DluxSetupDom;

    function syncPublicPageVisibility(form) {
        const publicPageToggle = getNamedField(form, 'public_root');
        const splitToggle = getNamedField(form, 'public_root_split_enabled');
        const publicPageDependents = Array.from(form.querySelectorAll('[data-public-page-dependent]'));
        const splitDependents = Array.from(form.querySelectorAll('[data-public-page-split-dependent]'));
        if (!publicPageToggle || !splitToggle) {
            return;
        }

        const publicPageEnabled = Boolean(publicPageToggle.checked);
        const splitEnabled = publicPageEnabled && Boolean(splitToggle.checked);

        const pageReason = dependentReason(publicPageToggle);
        publicPageDependents.forEach((field) => setDependentFieldEnabled(field, publicPageEnabled, pageReason));
        const splitReason = dependentReason(splitToggle);
        splitDependents.forEach((field) => setDependentFieldEnabled(field, splitEnabled, splitReason));
        setNamedFieldDisabled(form, 'public_root_split_enabled', !publicPageEnabled);
        setNamedFieldDisabled(form, 'public_root_url_discovered', !splitEnabled);
        setNamedFieldDisabled(form, 'public_root_url', !splitEnabled);
    }

    function startPublicRegistration(step, { signal }) {
        const form = step.closest('form');
        const publicRegistrationToggle = getNamedField(form, 'public_registration_enabled');
        const dependentFields = Array.from(step.querySelectorAll('[data-public-registration-dependent]'));
        if (!publicRegistrationToggle || !dependentFields.length) {
            return;
        }

        function syncPublicRegistrationVisibility() {
            const enabled = Boolean(publicRegistrationToggle.checked);
            const registrationReason = dependentReason(publicRegistrationToggle);
            dependentFields.forEach((field) => setDependentFieldEnabled(field, enabled, registrationReason));
            setNamedFieldDisabled(form, 'registration_activation_mode', !enabled);
            setNamedFieldDisabled(form, 'registration_throttle_enabled', !enabled);
        }

        publicRegistrationToggle.addEventListener('change', syncPublicRegistrationVisibility, { signal });
        syncPublicRegistrationVisibility();
    }

    function startPublicPage(step, { signal }) {
        const form = step.closest('form');
        form.addEventListener('change', ({ target }) => {
            if (target.name === 'public_root' || target.name === 'public_root_split_enabled') syncPublicPageVisibility(form);
        }, { signal });
        syncPublicPageVisibility(form);
    }

    function startClientIp(step, { signal }) {
        const form = step.closest('form');

        // The mode control is a Dlux choice selector, so the marker attribute
        // rides on every radio in the group rather than on a single <select>.
        const modeInputs = Array.from(form.querySelectorAll('[data-client-ip-mode-input]'));
        const hopsField = form.querySelector('[data-client-ip-hops]');
        const customHeaderField = form.querySelector('[data-client-ip-custom-header]');
        if (!modeInputs.length || !hopsField || !customHeaderField) {
            return;
        }

        function syncClientIpOptions() {
            const mode = String(getNamedFieldValue(form, 'client_ip_mode') || '');
            const showHops = mode === 'x_forwarded_for';
            const showCustomHeader = mode === 'custom';

            hopsField.classList.toggle('d-none', !showHops);
            hopsField.setAttribute('aria-hidden', showHops ? 'false' : 'true');
            customHeaderField.classList.toggle('d-none', !showCustomHeader);
            customHeaderField.setAttribute('aria-hidden', showCustomHeader ? 'false' : 'true');

            setNamedFieldDisabled(form, 'client_ip_trusted_proxy_hops', !showHops);
            setNamedFieldDisabled(form, 'client_ip_custom_header', !showCustomHeader);
        }

        modeInputs.forEach((input) => input.addEventListener('change', syncClientIpOptions, { signal }));
        syncClientIpOptions();
    }

    // Gate each tuning control through its own master switch.
    function startAuthSecurity(step, { signal }) {
        const form = step.closest('form');
        const lockoutFields = form.querySelectorAll('[data-auth-lockout-fields]');
        const strongField = form.querySelector('[data-auth-strong-fields]');
        const inactivityField = form.querySelector('[data-auth-inactivity-fields]');
        if (!lockoutFields.length && !strongField && !inactivityField) {
            return;
        }

        function syncAuthSecurityOptions() {
            const lockoutInput = form.querySelector('input[name="login_lockout_enabled"]');
            const strongInput = form.querySelector('input[name="enforce_strong_passwords"]');
            const inactivityInput = form.querySelector('input[name="inactivity_timeout_enabled"]');
            if (lockoutInput) {
                lockoutFields.forEach((field) => {
                    setDependentFieldEnabled(field, !!lockoutInput.checked, dependentReason(lockoutInput));
                });
            }
            if (strongField && strongInput) {
                setDependentFieldEnabled(strongField, !!strongInput.checked, dependentReason(strongInput));
            }
            if (inactivityField && inactivityInput) {
                setDependentFieldEnabled(inactivityField, !!inactivityInput.checked, dependentReason(inactivityInput));
            }
        }

        form.addEventListener('change', (event) => {
            const name = event.target && event.target.name;
            if (name === 'login_lockout_enabled' || name === 'enforce_strong_passwords' || name === 'inactivity_timeout_enabled') {
                syncAuthSecurityOptions();
            }
        }, { signal });
        syncAuthSecurityOptions();
    }

    function startLoginPage(step, { signal }) {
        const form = step.closest('form');
        const hasStyle = getNamedFieldInputs(form, 'login_style').length > 0;
        const hasTreatment = getNamedFieldInputs(form, 'login_logo_treatment').length > 0;
        if (!hasStyle && !hasTreatment) return;

        function syncLoginPageOptions() {
            const style = getNamedFieldValue(form, 'login_style') || 'split';
            const isFullpage = style === 'fullpage';
            const treatment = getNamedFieldValue(form, 'login_logo_treatment') || 'none';
            const isPlate = treatment === 'plate';

            form.querySelectorAll('[data-login-hero-field]').forEach((node) => {
                node.classList.toggle('d-none', !isFullpage);
                node.setAttribute('aria-hidden', isFullpage ? 'false' : 'true');
                // Enable/disable all textareas inside the hero field
                node.querySelectorAll('textarea').forEach((ta) => {
                    ta.disabled = !isFullpage;
                });
            });

            form.querySelectorAll('[data-login-plate-shape]').forEach((node) => {
                node.classList.toggle('d-none', !isPlate);
                node.setAttribute('aria-hidden', isPlate ? 'false' : 'true');
                setNamedFieldDisabled(form, 'login_logo_treatment_shape', !isPlate);
            });
        }

        // Delegate from the form so ALL radio inputs in the selector fire it
        form.addEventListener('change', function (e) {
            const name = e.target && e.target.name;
            if (name === 'login_style' || name === 'login_logo_treatment') {
                syncLoginPageOptions();
            }
        }, { signal });

        syncLoginPageOptions();
    }

    root.DluxDom.component('[data-dlux-setup-step="security"]', startPublicRegistration);
    root.DluxDom.component('[data-dlux-setup-step="homepage"]', startPublicPage);
    root.DluxDom.component('[data-dlux-setup-step="security"]', startClientIp);
    root.DluxDom.component('[data-dlux-setup-step="security"]', startAuthSecurity);
    root.DluxDom.component('[data-dlux-setup-step="login_page"]', startLoginPage);
})(typeof window !== 'undefined' ? window : globalThis);
