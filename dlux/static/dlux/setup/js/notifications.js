/* Setup wizard: which notification settings are open while their switches are on. */
(function (root) {
    'use strict';

    const {
        dependentReason,
        getNamedField,
        setDependentSectionEnabled,
        setNamedFieldDisabled
    } = root.DluxSetupDom;
    const {
        DEPENDENT_FIELDS,
        setNamedFieldReadonly
    } = root.DluxSetup;
    const {
        applySystemSettingsPreview
    } = root.DluxSetupPreview;

    function startNotificationOptions(step, { signal }) {
        const form = step.closest('form');

        const masterToggle = getNamedField(form, 'notifications_enabled');
        const dependentSection = step.querySelector('[data-notifications-dependent]');
        const flashToggle = getNamedField(form, 'notification_flash_enabled');
        const drawerToggle = getNamedField(form, 'notification_drawer_enabled');
        const autoCrudToggle = getNamedField(form, 'notification_auto_crud_enabled');
        const emailToggle = getNamedField(form, 'notification_email_enabled');
        if (!masterToggle && !flashToggle && !drawerToggle && !autoCrudToggle && !emailToggle) {
            return;
        }

        function syncNotificationAvailability() {
            if (!masterToggle || !dependentSection) {
                return;
            }
            setDependentSectionEnabled(form, dependentSection, masterToggle.checked, DEPENDENT_FIELDS.notifications, dependentReason(masterToggle));
        }

        function syncNotificationDependencies() {
            const flashEnabled = !flashToggle || flashToggle.checked;
            const drawerEnabled = !drawerToggle || drawerToggle.checked;
            const autoCrudEnabled = !autoCrudToggle || autoCrudToggle.checked;
            const emailAvailable = emailToggle && !emailToggle.disabled;
            const emailEnabled = Boolean(emailAvailable && emailToggle.checked);

            [
                'notification_flash_position',
                'notification_flash_size',
                'notification_flash_text_size',
                'notification_flash_style',
                'notification_flash_timeout_ms',
                'notification_flash_max_visible',
            ].forEach((name) => setNamedFieldReadonly(form, name, !flashEnabled));
            setNamedFieldReadonly(form, 'notification_badge_enabled', !drawerEnabled);
            [
                'notification_auto_create',
                'notification_auto_update',
                'notification_auto_delete',
            ].forEach((name) => setNamedFieldReadonly(form, name, !autoCrudEnabled));
            setNamedFieldDisabled(form, 'notification_email_default', !emailEnabled);
            applySystemSettingsPreview(form);
        }

        form.addEventListener('change', (event) => {
            const name = event.target && event.target.name;
            if (name === 'notifications_enabled') {
                syncNotificationAvailability();
                syncNotificationDependencies();
            } else if (name && name.startsWith('notification_')) {
                syncNotificationDependencies();
            }
        }, { signal });
        syncNotificationAvailability();
        syncNotificationDependencies();
    }

    root.DluxDom.component('[data-dlux-setup-step="notifications"]', startNotificationOptions);
})(typeof window !== 'undefined' ? window : globalThis);
