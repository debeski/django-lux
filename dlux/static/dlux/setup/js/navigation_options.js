/* Setup wizard: the options of the sidebar and of the navbar, above their editors.
 *
 * They are written into the same hidden fields as the editors' trees
 * (`sidebar_config`, `navbar_config`).
 */
(function (root) {
    'use strict';

    const parseJson = root.dluxParseJson;
    const {
        buildCatalogLookup,
        navbarHierarchyHasNodes,
        normalizeLanguageCode,
        readNavbarBuilderConfig,
        sidebarEntryToNavbarNode
    } = root.DluxSetupModel;
    const {
        dependentReason,
        getNamedField,
        getNamedFieldValue,
        readOtherStepSwitch,
        setDependentFieldEnabled,
        setDependentSectionEnabled,
        setNamedFieldDisabled,
        setNamedFieldValue,
        t
    } = root.DluxSetupDom;
    const {
        applySystemSettingsPreview,
        readBooleanField
    } = root.DluxSetupPreview;

    // A step's master toggle dims and disables its dependent settings instead of
    // hiding them, so the admin can see what enabling it will restore. Kept in one
    // place because the field lists were previously duplicated per call site and
    // drifted (a new field disabled in one copy and live in the other).
    const DEPENDENT_FIELDS = {
        sidebar: [
            'sidebar_audience',
            'sidebar_accent_edge',
            'sidebar_enable_reorder',
            'sidebar_enable_toolbar',
            'sidebar_show_icons',
            'sidebar_show_notification_badges',
            'sidebar_allow_user_density',
            'sidebar_density',
            'sidebar_collapse_mode',
            'sidebar_toggle_icon',
            'sidebar_toggle_position',
        ],
        bottom_bar: [
            'bottom_bar_mode',
            'bottom_bar_places',
            'bottom_bar_source',
        ],
        navbar: [
            'navbar_allow_user_mode_override',
            'navbar_default_mode',
        ],
        notifications: [
            'notification_flash_enabled',
            'notification_flash_position',
            'notification_flash_size',
            'notification_flash_text_size',
            'notification_flash_style',
            'notification_flash_timeout_ms',
            'notification_flash_max_visible',
            'notification_drawer_enabled',
            'notification_badge_enabled',
            'notification_bridge_enabled',
            'notification_email_enabled',
            'notification_email_default',
            'notification_auto_crud_enabled',
            'notification_auto_create',
            'notification_auto_update',
            'notification_auto_delete',
        ],
    };

    function syncSidebarBehaviorConfig(form) {
        const hiddenInput = form.querySelector('input[name="sidebar_config"]');
        if (!hiddenInput) {
            return;
        }
        const parsed = parseJson(hiddenInput.value || '{}', {});
        const nextConfig = parsed && typeof parsed === 'object' ? parsed : {};
        nextConfig.enabled = readBooleanField(form, '[name="sidebar_enabled"]', true);
        nextConfig.audience = getNamedFieldValue(form, 'sidebar_audience') || 'everyone';
        nextConfig.accent_edge = readBooleanField(form, '[name="sidebar_accent_edge"]', false);
        nextConfig.enable_reorder = readBooleanField(form, '[name="sidebar_enable_reorder"]', true);
        nextConfig.show_toolbar = readBooleanField(form, '[name="sidebar_enable_toolbar"]', true);
        nextConfig.show_icons = readBooleanField(form, '[name="sidebar_show_icons"]', true);
        nextConfig.show_notification_badges = readBooleanField(form, '[name="sidebar_show_notification_badges"]', true);
        nextConfig.density = getNamedFieldValue(form, 'sidebar_density') || 'balanced';
        nextConfig.allow_user_density = readBooleanField(form, '[name="sidebar_allow_user_density"]', true);
        nextConfig.collapse_mode = getNamedFieldValue(form, 'sidebar_collapse_mode') || 'icons';
        nextConfig.toggle_icon = getNamedFieldValue(form, 'sidebar_toggle_icon') || 'bi-list';
        nextConfig.toggle_position = getNamedFieldValue(form, 'sidebar_toggle_position') || 'titlebar';
        if (!Array.isArray(nextConfig.entries)) {
            nextConfig.entries = [];
        }
        if (!Object.prototype.hasOwnProperty.call(nextConfig, 'home_url_name')) {
            nextConfig.home_url_name = null;
        }
        hiddenInput.value = JSON.stringify(nextConfig);
    }

    function syncNavbarBehaviorConfig(form) {
        const hiddenInput = form.querySelector('input[name="navbar_config"]');
        if (!hiddenInput) {
            return;
        }
        const config = readNavbarBuilderConfig(parseJson(hiddenInput.value || '{}', {}));
        config.enabled = readBooleanField(form, '[name="navbar_enabled"]', false);
        config.default_mode = getNamedFieldValue(form, 'navbar_default_mode') === 'history' ? 'history' : 'hierarchy';
        config.allow_user_mode_override = readBooleanField(form, '[name="navbar_allow_user_mode_override"]', true);
        hiddenInput.value = JSON.stringify(config);
    }

    // Switched on in the first setup, an empty navbar starts from the sidebar. In a form
    // without the Sidebar step the entries are the ones the server put in the Navbar step.
    // Their names are in the language the setup is shown in, not in the default language.
    function seedNavbarConfigFromSidebar(form, step) {
        const navbarInput = getNamedField(form, 'navbar_config');
        const given = step.querySelector('.dlux-navbar-sidebar-data');
        // A refused form that is being filled again keeps the tree it was sent with.
        if (!navbarInput || !given || form.__dluxPendingSetupState) {
            return;
        }
        const navbarConfig = readNavbarBuilderConfig(parseJson(navbarInput.value || '{}', {}));
        if (!navbarConfig.enabled || navbarHierarchyHasNodes(navbarConfig)) {
            return;
        }
        const sidebarInput = getNamedField(form, 'sidebar_config') || given;
        const sidebarConfig = parseJson(sidebarInput.value || '{}', {});
        const langCode = normalizeLanguageCode(document.documentElement.lang) || 'en';
        const catalog = parseJson(step.querySelector('.dlux-navbar-catalog-data')?.value || '[]', []);
        const catalogLookup = buildCatalogLookup(catalog);
        const nodes = (Array.isArray(sidebarConfig.entries) ? sidebarConfig.entries : [])
            .map((entry, index) => sidebarEntryToNavbarNode(entry, index, langCode, catalogLookup))
            .filter(Boolean);
        if (!nodes.length) {
            return;
        }
        navbarConfig.hierarchy = { nodes };
        navbarInput.value = JSON.stringify(readNavbarBuilderConfig(navbarConfig));
        navbarInput.dispatchEvent(new Event('change', { bubbles: true }));
    }

    // `locked_expanded` has no toggle on desktop, so there is no place and no glyph to choose;
    // both follow the collapse mode on top of the sidebar's own enable switch.
    function syncSidebarToggleAvailability(form) {
        const sidebarEnabledToggle = getNamedField(form, 'sidebar_enabled');
        const sidebarEnabled = !sidebarEnabledToggle || sidebarEnabledToggle.checked;
        const collapseMode = getNamedFieldValue(form, 'sidebar_collapse_mode') || 'icons';
        const lockedExpanded = collapseMode === 'locked_expanded';
        const available = sidebarEnabled && !lockedExpanded;

        const reason = lockedExpanded && sidebarEnabled
            ? t('sidebar_toggle_icon_locked_reason', 'The sidebar is always expanded, so the toggle is not shown on desktop.')
            : dependentReason(sidebarEnabledToggle);
        setNamedFieldDisabled(form, 'sidebar_toggle_icon', !available);
        setNamedFieldDisabled(form, 'sidebar_toggle_position', !available);
        form.querySelectorAll('[data-dlux-icon-picker][data-icon-field="sidebar_toggle_icon"], [data-sidebar-toggle-position]')
            .forEach((part) => setDependentFieldEnabled(part, available, reason));
    }

    // What decides whether the sidebar's toolbar has a tool to show, and what it says about it.
    const TOOLBAR_SWITCHES = new Set([
        'sidebar_enabled',
        'sidebar_enable_toolbar',
        'sidebar_enable_reorder',
        'sidebar_allow_user_density',
        'sidebar_show_notification_badges',
        'sidebar_show_icons',
        'sidebar_accent_edge',
        'allow_user_theme_override',
        'theme_picker_location',
    ]);

    function startSidebarOptions(step, { signal }) {
        const form = step.closest('form');
        const toolbarToggle = getNamedField(form, 'sidebar_enable_toolbar');
        const sidebarEnabledToggle = getNamedField(form, 'sidebar_enabled');
        const showIconsToggle = getNamedField(form, 'sidebar_show_icons');
        const reorderToggle = getNamedField(form, 'sidebar_enable_reorder');
        const allowUserDensityToggle = getNamedField(form, 'sidebar_allow_user_density');
        const toolbarNote = step.querySelector('[data-sidebar-toolbar-note]');
        const sidebarDisabledNote = step.querySelector('[data-sidebar-disabled-note]');
        if (!toolbarToggle || !toolbarNote) {
            return;
        }

        // Without the sidebar or its toolbar the theme picker cannot be placed there, and one
        // that was there is in the titlebar. So once either was off, the picker's place no
        // longer says that the toolbar stays empty, and the switch must open again.
        let toolbarWasGone = false;

        function themePickerMayUseToolbar() {
            const place = getNamedFieldValue(form, 'theme_picker_location') || step.dataset.dluxThemePickerLocation;
            return toolbarWasGone || place === 'sidebar_toolbar';
        }

        // The theme choices belong to the Appearance step.
        function allowedThemeCount() {
            const choices = Array.from(form.querySelectorAll('[data-setup-theme-allowed]'));
            return choices.length
                ? choices.filter((choice) => choice.checked).length
                : Number(step.dataset.dluxAllowedThemeCount) || 0;
        }

        function hasLiveToolbarTool() {
            const themePickerEnabled = readOtherStepSwitch(form, 'allow_user_theme_override', step)
                && allowedThemeCount() > 1
                && themePickerMayUseToolbar();
            const densityPickerEnabled = Boolean(allowUserDensityToggle && allowUserDensityToggle.checked);
            const reorderEnabled = Boolean(reorderToggle && reorderToggle.checked);
            return themePickerEnabled || densityPickerEnabled || reorderEnabled;
        }

        function syncToolbarAvailability() {
            const sidebarEnabled = !sidebarEnabledToggle || sidebarEnabledToggle.checked;
            toolbarWasGone = toolbarWasGone || !sidebarEnabled || !toolbarToggle.checked;
            if (sidebarDisabledNote) {
                sidebarDisabledNote.classList.toggle('d-none', sidebarEnabled);
            }
            setDependentSectionEnabled(
                form,
                step.querySelector('[data-sidebar-dependent]'),
                sidebarEnabled,
                DEPENDENT_FIELDS.sidebar,
                dependentReason(sidebarEnabledToggle),
            );
            syncSidebarToggleAvailability(form);
            const hasToolbarTool = hasLiveToolbarTool();
            const available = sidebarEnabled && hasToolbarTool;
            toolbarToggle.disabled = !available;
            toolbarNote.classList.toggle('d-none', !(available && !toolbarToggle.checked));
            syncSidebarBehaviorConfig(form);
            applySystemSettingsPreview(form);
        }

        function syncCollapseMode() {
            if (!showIconsToggle) {
                syncSidebarToggleAvailability(form);
                syncSidebarBehaviorConfig(form);
                applySystemSettingsPreview(form);
                return;
            }
            if (!showIconsToggle.checked && getNamedFieldValue(form, 'sidebar_collapse_mode') === 'icons') {
                setNamedFieldValue(form, 'sidebar_collapse_mode', 'hidden');
            }
            syncSidebarToggleAvailability(form);
            syncSidebarBehaviorConfig(form);
            applySystemSettingsPreview(form);
        }

        form.addEventListener('change', ({ target }) => {
            if (target.name === 'sidebar_show_icons' || target.name === 'sidebar_collapse_mode') {
                syncCollapseMode();
            }
            if (TOOLBAR_SWITCHES.has(target.name) || target.matches('[data-setup-theme-allowed]')) {
                syncToolbarAvailability();
            } else if (target.name === 'sidebar_density' || target.name === 'sidebar_toggle_position') {
                syncSidebarBehaviorConfig(form);
            }
        }, { signal });
        syncCollapseMode();
        syncToolbarAvailability();
        syncSidebarBehaviorConfig(form);
    }

    function startNavbarOptions(step, { signal }) {
        const form = step.closest('form');
        const enabledToggle = getNamedField(form, 'navbar_enabled');
        const dependentSection = step.querySelector('[data-navbar-dependent]');
        if (!enabledToggle || !dependentSection || !getNamedField(form, 'navbar_config')) {
            return;
        }

        function syncNavbarAvailability() {
            setDependentSectionEnabled(form, dependentSection, enabledToggle.checked, DEPENDENT_FIELDS.navbar, dependentReason(enabledToggle));
            syncNavbarBehaviorConfig(form);
        }

        form.addEventListener('change', ({ target }) => {
            if (target === enabledToggle) {
                syncNavbarAvailability();
                seedNavbarConfigFromSidebar(form, step);
            } else if (target.name === 'navbar_allow_user_mode_override' || target.name === 'navbar_default_mode') {
                syncNavbarBehaviorConfig(form);
            }
        }, { signal });
        syncNavbarAvailability();
    }

    root.DluxDom.component('[data-dlux-setup-step="sidebar"]', startSidebarOptions);
    root.DluxDom.component('[data-dlux-setup-step="navbar"]', startNavbarOptions);

    root.DluxSetup = Object.assign(root.DluxSetup || {}, {
        DEPENDENT_FIELDS
    });
})(typeof window !== 'undefined' ? window : globalThis);
