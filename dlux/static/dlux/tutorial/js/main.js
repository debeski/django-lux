/* The guided tour. DluxAssets loads this file with driver.js on the first click
 * of a tour button (#start-tour, [data-dlux-start-tour]) and then calls
 * DluxTutorial.start(). Projects add page steps through
 * window.get_custom_tutorial_steps(path). */
(function () {
    const driverFactory = window.driver && window.driver.js && window.driver.js.driver;
    if (typeof driverFactory !== 'function') {
        return;
    }

    const strings = window.DLUX_STRINGS || {};
    const direction = document.documentElement.getAttribute('dir') === 'rtl' ? 'rtl' : 'ltr';
    const sidebarPopoverSide = direction === 'rtl' ? 'left' : 'right';

    function text(key, fallback) {
        const value = strings[key];
        return typeof value === 'string' && value.trim() ? value : fallback;
    }

    function step(element, titleKey, titleFallback, descriptionKey, descriptionFallback, side = 'bottom', align = 'center') {
        return {
            element,
            popover: {
                title: text(titleKey, titleFallback),
                description: text(descriptionKey, descriptionFallback),
                side,
                align,
            },
        };
    }

    function isRendered(element) {
        if (!element || !element.isConnected || element.hidden || element.getClientRects().length === 0) {
            return false;
        }
        const style = window.getComputedStyle(element);
        return style.display !== 'none' && style.visibility !== 'hidden';
    }

    function resolveTarget(target) {
        if (typeof target !== 'string') {
            return isRendered(target) ? target : null;
        }
        // The toggle is in the titlebar or at the sidebar's edge, for a project's own step too.
        const selector = target === '#sidebarToggle' ? '#sidebarToggle, [data-dlux-sidebar-toggle]' : target;
        return Array.from(document.querySelectorAll(selector)).find(isRendered) || null;
    }

    function resolveSteps(steps) {
        const seen = new Set();
        return steps.reduce((resolved, candidate) => {
            const element = resolveTarget(candidate && candidate.element);
            if (element && !seen.has(element)) {
                seen.add(element);
                resolved.push({ ...candidate, element });
            }
            return resolved;
        }, []);
    }

    function shellSteps() {
        return [
            step('#sidebarToggle', 'tut_sidebar_toggle_title', 'Sidebar control', 'tut_sidebar_toggle_desc', 'Open, close, or collapse the navigation from here.'),
            step('#sidebar', 'tut_sidebar_title', 'Sidebar Navigation', 'tut_sidebar_desc', 'Navigate between system sections.', sidebarPopoverSide, 'start'),
            step('.dlux-bottom-bar__places', 'tut_bottom_bar_title', 'Bottom bar', 'tut_bottom_bar_desc', 'The pages used most are one tap away here; More holds the rest.', 'top'),
            step('.titlebar', 'tut_titlebar_title', 'Titlebar', 'tut_titlebar_desc', 'The titlebar keeps global tools available on every page.'),
            step('[data-global-search]', 'tut_global_search_title', 'Global search', 'tut_global_search_desc', 'Search pages, actions, settings, and permitted records from anywhere.'),
            step('[data-dlux-notifications-toggle]', 'tut_notifications_title', 'Notifications', 'tut_notifications_desc', 'Review unread work, progress, and system notices.'),
            step('[data-dlux-theme-cycle], #sidebarThemeIndicator', 'tut_theme_switch_title', 'Theme switcher', 'tut_theme_switch_desc', 'Switch between the themes allowed for your account.'),
            step('[data-dlux-lang-cycle]', 'tut_language_switch_title', 'Language switcher', 'tut_language_switch_desc', 'Change the display language; the page and this tutorial follow it.'),
            step('#dlux-user-dropdown-trigger[role="button"]', 'tut_usermenu_title', 'User menu', 'tut_usermenu_desc', 'Your name in this menu opens your account and the gear your Overview. Help and signing out are here too.'),
            step('.titlebar[data-titlebar-user-hub-style="titlebar_actions"][data-titlebar-actions-grouped="false"] [data-titlebar-actions], #dlux-titlebar-rail[data-titlebar-user-hub-style="titlebar_actions"]', 'tut_user_actions_title', 'Titlebar buttons', 'tut_user_actions_desc', 'Your account, your Overview, help, signing out and the pages you may open are buttons here.'),
            step('.dlux-account-tabs', 'tut_account_tabs_title', 'Your pages', 'tut_account_tabs_desc', 'Your Overview, your account and your preferences stand side by side here, with the management pages that are open to you.'),
        ];
    }

    function genericListSteps() {
        return [
            step('input[name="keyword"], .dlux-filter-form, form[action=""] input[type="search"]', 'tut_search_title', 'Quick Search', 'tut_search_desc', 'Search and narrow the records in this view.', 'right'),
            step('[data-dynamic-modal], .bi-plus-lg', 'tut_add_title', 'Add New', 'tut_add_desc', 'Create a record using the action available in this view.', 'left'),
            step('.dlux-table-shell, .table-responsive-lg, .table-responsive', 'tut_table_title', 'Data Table', 'tut_table_desc', 'Review the records and the actions available to you.', 'top', 'start'),
            step('[data-dlux-table-density-inline]', 'tut_table_controls_title', 'Table controls', 'tut_table_controls_desc', 'Change row density, page size, and move between result pages.'),
        ];
    }

    function pageSteps(path) {
        if (path.includes('/sys/setup/')) {
            return [
                step('.dlux-setup-intro', 'tut_setup_intro_title', 'System setup', 'tut_setup_intro_desc', 'Configure the framework from one guided workspace.'),
                step('[data-dlux-wizard-step-nav]', 'tut_setup_nav_title', 'Setup steps', 'tut_setup_nav_desc', 'Jump between every configuration area; only the active editor is shown.'),
                step('.wizard-step:not(.d-none), .wizard-step[aria-hidden="false"]', 'tut_setup_editor_title', 'Active editor', 'tut_setup_editor_desc', 'Edit this area, preview its result, then continue when ready.'),
                step('[data-dlux-setup-footer]', 'tut_setup_footer_title', 'Setup actions', 'tut_setup_footer_desc', 'Move between steps and save the completed configuration.'),
            ];
        }

        if (path.includes('/sys/options/')) {
            return [
                step('.dlux-options-grid', 'tut_options_overview_title', 'Preferences', 'tut_options_overview_desc', 'Personal preferences and permitted system controls are collected here.'),
                step('.dlux-options-tabs', 'tut_options_tabs_title', 'Sections of Preferences', 'tut_options_tabs_desc', 'Each tab opens one group of settings; choose a tab to see and change them.'),
                step('.dlux-admin-panel-heading', 'tut_options_admin_title', 'Admin panel', 'tut_options_admin_desc', 'System health, updates, backups, configuration, and protected commands live together here.'),
                step('[data-admin-command-launcher]', 'tut_options_admin_commands_title', 'Admin commands', 'tut_options_admin_commands_desc', 'Open the command rail for operations, assets, links to other programs, password enforcement, and data reset.'),
                step('.dlux-admin-tile--status', 'tut_options_info_title', 'System information', 'tut_options_info_desc', 'Review storage, runtime versions, and service health.'),
                step('[data-dlux-updater]', 'tut_options_updates_title', 'Application updates', 'tut_options_updates_desc', 'Check, review, apply, and roll back verified DjangoLux releases.'),
                step('.dlux-admin-tile--backup', 'tut_options_backups_title', 'Backup and restore', 'tut_options_backups_desc', 'See backup policy and open the full recovery workspace.'),
                step('.dlux-admin-panel-settings', 'tut_options_system_settings_title', 'System settings', 'tut_options_system_settings_desc', 'Open focused editors for branding, security, layout, integrations, and configuration import or export.'),
                step('.dlux-option-row .dlux-pin-toggle, .dlux-options-panel > .dlux-pin-toggle', 'pins_pin', 'Pin to Overview', 'tut_options_pin_desc', 'Press the pin beside a setting or an action you use often, and it stands on your Overview too.'),
                step('[data-options-card-handle]', 'tut_options_card_order_title', 'Reorder options', 'tut_options_card_order_desc', 'Drag option cards into the order that works best for you.'),
                step('[data-options-card="accessibility"]', 'tut_options_access_title', 'Accessibility', 'tut_options_access_desc', 'Adjust contrast, colour, text size, and animation.'),
                step('[data-options-card="landing-page"]', 'tut_options_landing_title', 'Landing page', 'tut_options_landing_desc', 'Choose where your account opens after sign-in.'),
                step('.dlux-theme-preview', 'tut_options_theme_title', 'Themes and colours', 'tut_options_theme_desc', 'Choose an allowed theme and apply it immediately.'),
                step('.dlux-language-picker', 'tut_options_lang_title', 'Language settings', 'tut_options_lang_desc', 'Switch the interface and tutorial to another enabled language.'),
                step('[data-options-card="typography"]', 'tut_options_typography_title', 'Typography', 'tut_options_typography_desc', 'Select an allowed interface font.'),
                step('[data-options-card="table-density"]', 'tut_options_table_density_title', 'Table density', 'tut_options_table_density_desc', 'Control the spacing used by data tables.'),
                step('[data-options-card="form-density"]', 'tut_options_form_density_title', 'Form density', 'tut_options_form_density_desc', 'Control the spacing used by form fields.'),
                step('[data-options-card="modal-size"]', 'tut_options_modal_size_title', 'Modal size', 'tut_options_modal_size_desc', 'Choose the working width of pop-up dialogs.'),
                step('[data-options-card="navbar-mode"]', 'tut_options_navbar_title', 'Navigation mode', 'tut_options_navbar_desc', 'Choose hierarchy navigation or recently visited pages.'),
                step('[data-options-card="sidebar-density"]', 'tut_options_sidebar_density_title', 'Sidebar density', 'tut_options_sidebar_density_desc', 'Control spacing in the sidebar navigation.'),
                step('[data-options-card="autofill"]', 'tut_options_assisted_title', 'Assisted entry', 'tut_options_assisted_desc', 'Control related-record autofill and reuse of your last submitted values.'),
                step('[data-options-card="scanlink"]', 'tut_options_scanlink_title', 'ScanLink', 'tut_options_scanlink_desc', 'Check the desktop scanner helper and install an available release.'),
                step('.dlux-options-reset-footer', 'tut_options_reset_title', 'Reset preferences', 'tut_options_reset_desc', 'Restore dismissed prompts or return personal display preferences to their defaults.'),
            ];
        }

        if (path.includes('/sys/backup/')) {
            return [
                step('.dlux-backup-hero', 'tut_backup_create_title', 'Create a backup', 'tut_backup_create_desc', 'Choose full or data-only scope and optionally protect the archive with a passphrase.'),
                step('.dlux-backup-notice.alert-info', 'tut_backup_policy_title', 'Backup policy', 'tut_backup_policy_desc', 'Review scheduling, target, retention, stall detection, and retry policy.'),
                step('#sysbackup-table-body', 'tut_backup_history_title', 'Backup history', 'tut_backup_history_desc', 'Track progress, download completed archives, retry failures, or select a backup to restore.'),
                step('.dlux-backup-upload-form', 'tut_backup_upload_title', 'Import an archive', 'tut_backup_upload_desc', 'Upload an external DLB archive so it can be validated and restored.'),
                step('#sysrestore-table-body', 'tut_backup_restore_history_title', 'Restore history', 'tut_backup_restore_history_desc', 'Review recent recovery attempts and their progress.'),
                step('#sysrestore-panel:not(.d-none)', 'tut_backup_restore_title', 'Restore confirmation', 'tut_backup_restore_desc', 'Confirm the source, credentials, and replacement acknowledgement before recovery starts.'),
            ];
        }

        if (path.includes('/sys/reports/')) {
            return [
                step('.dlux-report-exports', 'tut_reports_exports_title', 'Report exports', 'tut_reports_exports_desc', 'Print the current report, export XLSX, or build a permission-filtered backup ZIP.'),
                step('.dlux-report-period-row', 'tut_reports_period_title', 'Period and search', 'tut_reports_period_desc', 'Choose a reporting window and narrow results by user, model, action, or number.'),
                step('[data-report-choice-panel="models"]', 'tut_reports_models_title', 'Included models', 'tut_reports_models_desc', 'Choose which permitted models contribute totals and exported data.'),
                step('[data-report-choice-panel="operations"]', 'tut_reports_operations_title', 'Included operations', 'tut_reports_operations_desc', 'Choose which activity operations are calculated in every output.'),
                step('.dlux-report-builder-submit', 'tut_reports_apply_title', 'Apply report scope', 'tut_reports_apply_desc', 'Rebuild the overview from the selected filters or reset them.'),
                step('.dlux-report-stats', 'tut_reports_stats_title', 'Summary metrics', 'tut_reports_stats_desc', 'Compare totals, period change, and per-day or per-user averages.'),
                step('.dlux-report-table-grid', 'tut_reports_breakdown_title', 'Report breakdowns', 'tut_reports_breakdown_desc', 'Inspect activity grouped by user, model, operation, and day.'),
                step('.dlux-report-users', 'tut_reports_users_title', 'User drill-down', 'tut_reports_users_desc', 'Open an authorised user report for deeper activity details.'),
            ];
        }

        if (path.includes('/sys/registrations/')) {
            return [
                step('.table-responsive', 'tut_registrations_table_title', 'Pending registrations', 'tut_registrations_table_desc', 'Review verified public sign-ups waiting for an administrator.'),
                step('form[action*="/approve/"] button, form[action*="/reject/"] button', 'tut_registrations_actions_title', 'Approval actions', 'tut_registrations_actions_desc', 'Approve an account or reject and remove the pending registration.'),
            ];
        }

        if (path.includes('/sys/users/')) {
            return [
                ...genericListSteps(),
                step('button[data-dynamic-modal]', 'tut_users_add_btn_title', 'Add user', 'tut_users_add_btn_desc', 'Create an account and configure its access.'),
                step('#btn-manage-scopes', 'tut_users_scopes_title', 'Scope management', 'tut_users_scopes_desc', 'Define which data each department or scope can see.'),
                step('#btn-manage-groups', 'tut_users_groups_title', 'Group management', 'tut_users_groups_desc', 'Build reusable permission groups and manage their members.'),
                step('#autoScopeContainer, #toggleScopes', 'tut_users_scope_toggles_title', 'Scope controls', 'tut_users_scope_toggles_desc', 'Enable scope enforcement and optional automatic scope assignment.'),
                step('.dlux-staff-tier-badge, .badge-role, .badge', 'tut_users_roles_title', 'User roles', 'tut_users_roles_desc', 'Badges distinguish management tiers and delegated access.'),
                step('.dlux-table-body tr, .table tbody tr', 'tut_users_row_title', 'User details and actions', 'tut_users_row_desc', 'Open a row to inspect the user and the actions permitted for your account.'),
            ];
        }

        if (path.includes('/sys/logs/')) {
            return [
                step('.dlux-ribbon-tabs', 'tut_logs_tabs_title', 'Log categories', 'tut_logs_tabs_desc', 'Move between user, system, security, and other configured activity categories.'),
                ...genericListSteps(),
                step('.dlux-table-body tr, .table tbody tr', 'tut_logs_row_title', 'Activity details', 'tut_logs_row_desc', 'Open a row to see what changed and the available audit context.'),
            ];
        }

        if (path.includes('/sys/sections/')) {
            return [
                step('#sectionTabs', 'tut_sections_tabs_title', 'Section types', 'tut_sections_tabs_desc', 'Switch between the section models configured by the project.'),
                step('.card form.dlux-form', 'tut_sections_form_title', 'Section editor', 'tut_sections_form_desc', 'Create or update the selected section and its linked subsections.'),
                ...genericListSteps(),
                step('.dlux-table-shell, .table', 'tut_sections_list_title', 'Sections list', 'tut_sections_list_desc', 'Review the entries defined for the selected section type.'),
            ];
        }

        if (path.includes('/accounts/profile/')) {
            return [
                step('.dlux-account-sections', 'options_tab_account', 'Account', 'tut_account_sections_desc', 'Move between your own data, the safety of your account and your devices.'),
                step('.info-value', 'tut_profile_details_title', 'Personal information', 'tut_profile_details_desc', 'Review your account identity, contact details, role, and sign-in history.', 'right'),
                step('.action-btn[data-dynamic-modal]', 'tut_profile_actions_title', 'Profile actions', 'tut_profile_actions_desc', 'Open your user report, edit your data and your signature, or change your password.', 'left'),
                step('.security-method-row', 'tut_profile_2fa_title', 'Security settings', 'tut_profile_2fa_desc', 'Manage available two-factor methods and backup codes.'),
                step('.profile-session-list', 'tut_profile_sessions_title', 'Signed-in devices', 'tut_profile_sessions_desc', 'Review active sessions, trust this device, or sign out another session.'),
            ];
        }

        if (path.includes('/accounts/overview/')) {
            return [
                step('[data-overview-part="attention"]', 'overview_attention', 'Needs attention', 'tut_overview_attention_desc', 'What you should look at stands here, each with a link to where it is done.'),
                step('[data-overview-part="pins"]', 'pins_title', 'Pinned', 'tut_overview_pins_desc', 'Settings and actions you pinned. Drag them into your order, or press the pin to take one away.'),
                step('[data-overview-part="sign-ins"]', 'overview_sign_ins', 'Sign-ins', 'tut_overview_sign_ins_desc', 'When and where you signed in, now and last.'),
                step('[data-overview-part="site"]', 'overview_site_health', 'Site health', 'tut_overview_site_desc', 'Whether the services of this site answer.'),
                step('[data-overview-part="totals"]', 'tut_profile_stats_title', 'Your totals', 'tut_profile_stats_desc', 'See quick totals for your activity.'),
                step('.activity-timeline', 'tut_profile_activity_title', 'Recent activity', 'tut_profile_activity_desc', 'Review your recent work and system interactions.'),
            ];
        }

        if (resolveTarget('input[name="keyword"]') && resolveTarget('.table, .dlux-table-shell')) {
            return genericListSteps();
        }

        return [
            step('#mainContent', 'tut_maincontent_title', 'Workspace', 'tut_maincontent_desc', 'This is where the current page and its available actions appear.', 'top'),
        ];
    }

    function getTutorialSteps() {
        const path = window.location.pathname;
        let candidates = [...shellSteps(), ...pageSteps(path)];

        if (typeof window.get_custom_tutorial_steps === 'function') {
            try {
                const customSteps = window.get_custom_tutorial_steps(path);
                if (Array.isArray(customSteps)) {
                    candidates = candidates.concat(customSteps);
                }
            } catch (error) {
                console.error('Error in custom tutorial steps hook:', error);
            }
        }

        return resolveSteps(candidates);
    }

    function start() {
        // Grouped titlebar actions live in a rail that is closed by default, so
        // their steps would resolve to nothing. Open it for the tour and put it
        // back the way it was on the way out.
        const actionRail = window.__dluxTitlebarRail;
        const reopenRail = !!(actionRail && actionRail.isGrouped() && !actionRail.isOpen());
        if (reopenRail) {
            actionRail.open({ tour: true });
        }
        const releaseRail = () => {
            if (reopenRail && actionRail) {
                actionRail.close();
            }
        };

        const steps = getTutorialSteps();

        if (steps.length === 0) {
            console.warn('No tutorial steps found for this page.');
            releaseRail();
            return;
        }

        let currentIndex = 0;

        let controls = document.getElementById('tutorial-controls');
        if (!controls) {
            controls = document.createElement('div');
            controls.id = 'tutorial-controls';
            controls.dir = direction;
            controls.lang = document.documentElement.lang || '';

            const progress = document.createElement('span');
            progress.id = 'tut-progress';
            progress.className = 'tut-progress';

            const actions = document.createElement('div');
            actions.className = 'tut-actions';

            const makeButton = (id, className, label) => {
                const button = document.createElement('button');
                button.type = 'button';
                button.id = id;
                button.className = `tut-btn ${className}`;
                button.textContent = label;
                return button;
            };

            actions.append(
                makeButton('tut-prev', 'tut-btn-prev', text('tut_btn_prev', 'Previous')),
                makeButton('tut-next', 'tut-btn-next', text('tut_btn_next', 'Next')),
                makeButton('tut-skip', 'tut-btn-skip', text('tut_btn_skip', 'Skip')),
            );
            controls.append(progress, actions);
            document.body.appendChild(controls);
        }
        controls.style.display = 'flex';

        // The library measures by the window alone and does not know the bar at its lower edge.
        const keepAboveControls = (popover) => {
            const note = popover?.wrapper;
            if (!note) return;
            note.style.transform = '';
            const box = note.getBoundingClientRect();
            let lift = box.bottom + 10 - (window.innerHeight - controls.offsetHeight * window.DluxDom.zoom());
            if (lift <= 0) return;
            // Lifted onto what it explains, it goes above that instead, where there is room.
            const shown = document.querySelector('.driver-active-element')?.getBoundingClientRect();
            if (shown && box.left < shown.right && box.right > shown.left && box.top - lift < shown.bottom
                && shown.top - 20 - box.height >= 10) {
                lift = box.bottom - (shown.top - 20);
            }
            note.style.transform = `translateY(${-Math.min(lift, Math.max(0, box.top - 10))}px)`;
        };
        const placeAgain = () => window.requestAnimationFrame(() => keepAboveControls(driverObj.getState('popover')));
        window.addEventListener('resize', placeAgain);
        const finish = () => {
            window.removeEventListener('resize', placeAgain);
            controls.style.display = 'none';
            releaseRail();
            driverObj.destroy();
        };

        const driverObj = driverFactory({
            showProgress: false,
            showButtons: [],
            steps: steps,
            onHighlightStarted: (element) => {
                // Title and tabs of a ribbon that stays have gone with the page.
                const ribbon = element?.closest('[data-dlux-ribbon-part]')?.closest('.dlux-ribbon-header');
                if (ribbon) window.DluxRibbonSticky?.toStart(ribbon);
                currentIndex = driverObj.getActiveIndex() || 0;
                updateControls();
            },
            onPopoverRendered: keepAboveControls,
            onDestroyStarted: finish,
            onCloseClick: finish,
        });

        document.getElementById('tut-next').onclick = () => {
            if (currentIndex === steps.length - 1) {
                finish();
            } else {
                driverObj.moveNext();
            }
        };
        document.getElementById('tut-prev').onclick = () => driverObj.movePrevious();
        document.getElementById('tut-skip').onclick = finish;

        function updateControls() {
            const total = steps.length;
            const isLast = currentIndex === total - 1;
            const isFirst = currentIndex === 0;

            const ofText = text('tut_of', 'of');
            document.getElementById('tut-progress').innerText = `${currentIndex + 1} ${ofText} ${total}`;
            
            const nextBtn = document.getElementById('tut-next');
            const prevBtn = document.getElementById('tut-prev');

            nextBtn.innerText = isLast ? text('tut_btn_finish', 'Finish') : text('tut_btn_next', 'Next');
            prevBtn.disabled = isFirst;
        }
        
        driverObj.drive();
    }

    window.DluxTutorial = { start };
}());
