# Views Package — Re-exports all view functions and classes
# so that `from . import views` and `views.XYZ` in urls.py keeps working.

# System Options / Setup / Service health
from .options import (
    data_reset_execute_view,
    data_reset_preview_view,
    ribbon_tabs_preview_view,
    task_worker_health_view,
    debug_notifications_view,
    email_config_apply_view,
    signin_secret_remove_view,
    email_health_check_view,
    email_send_test_view,
    export_system_settings_view,
    force_password_change_all_view,
    app_settings_group_modal_view,
    app_settings_modal_view,
    options_view,
    system_setup_view,
)
from .search import global_search_view
from .settings_preview import (  # noqa: F401
    system_settings_preview_draft_view,
    system_settings_preview_sample_modal_view,
    system_settings_preview_sample_view,
)
from .scanlink import (
    scanlink_download,
    scanlink_release_upload,
    scanlink_releases_modal,
    scanlink_update_manifest,
)
from .settings_step import settings_step_view  # noqa: F401
from .settings_import import (
    settings_import_preview_view,
    settings_import_review_view,
    settings_import_apply_view,
    settings_import_revert_view,
)

# Authentication & User Management
from .users import (
    CustomLoginView,
    UserListView,
    UserDetailModalView,
    delete_user,
    reset_password,
    session_ended_view,
    session_keepalive_view,
    user_report_modal_view,
    user_report_xlsx_view,
    User,
)
from ..forms import (
    CustomUserCreationForm,
    CustomUserChangeForm,
    CustomUserPermissionsForm,
    UserModalForm,
    UserProfileEditForm,
)

# 2FA
from .twofa import (
    send_otp,
    verify_otp_logic,
    get_2fa_config,
    verify_otp_view,
    setup_totp,
    enable_2fa,
    disable_2fa,
    resend_otp,
    generate_backup_codes,
)

# Section Management
from .sections import (
    core_models_view,
    add_subsection,
    edit_subsection,
    delete_subsection,
    delete_section,
    get_section_details,
    DynamicModalManagerView,
    DynamicModalDeleteView,
)

from .sidebar import toggle_sidebar  # noqa: F401
from .scopes import (
    manage_scopes,
    get_scope_form,
    save_scope,
    delete_scope,
    scope_detail,
    toggle_scope_public_registration_default,
    toggle_scopes,
    toggle_auto_scopes,
)

# Permission Groups / Presets
from .groups import (
    delete_group,
    manage_groups,
    get_group_form,
    save_group,
    group_members,
    save_group_members,
    toggle_group_public_registration_default,
)

# Activity Log
from .activitylog import (
    UserActivityLogView,
    ActivityLogDetailView,
)

# System backup & restore
from .backup import (
    system_backup_create_view,
    system_backup_delete_view,
    system_backup_download_view,
    system_backup_list_status_view,
    system_backup_page,
    system_backup_resume_view,
    system_backup_cancel_view,
    system_backup_chain_download_view,
    system_backup_status_view,
    system_backup_upload_view,
    system_restore_start_view,
    system_restore_list_status_view,
    system_restore_status_view,
)

# Reports
from .reports import (
    reports_backup_download_view,
    reports_backup_start_view,
    reports_backup_status_view,
    reports_backup_zip_view,
    reports_overview_view,
    reports_overview_xlsx_start_view,
    reports_overview_xlsx_view,
    reports_print_view,
)

# Profile
from .overview import account_overview  # noqa: F401
from .profile import initial_user_setup, revoke_profile_session, trust_current_device, user_profile

# Public registration
from .registration import (
    approve_registration_view,
    email_code_consent_view,
    email_code_resend_view,
    email_code_start_view,
    email_code_verify_view,
    pending_registrations_view,
    policy_view,
    register_resend_view,
    register_sent_view,
    register_verify_view,
    register_view,
    reject_registration_view,
)

# Google and Apple sign-in
from .connections import (
    confirm_identity_view,
    confirm_with_provider_view,
    connect_account_view,
    disconnect_account_view,
    open_account_provider_view,
    remove_user_account_view,
    send_identity_code_view,
)
from .client_apps import (
    client_account_view,
    client_authorize_view,
    client_device_view,
    client_link_view,
    client_revoke_view,
    client_token_view,
    link_device_answer_view,
    link_device_view,
)
from .social import (
    social_callback_view,
    social_continue_view,
    social_finish_view,
    social_start_view,
    social_status_view,
)

# Forgot-password / reset flow
from .password_reset import (
    DluxPasswordResetCompleteView,
    DluxPasswordResetConfirmView,
    DluxPasswordResetDoneView,
    DluxPasswordResetView,
)

# Inline DjangoLux updater
from .updater import (
    dlux_update_apply_view,
    dlux_update_check_view,
    dlux_update_channel_view,
    dlux_update_interval_view,
    dlux_ops_run_view,
    dlux_operations_panel_view,
    dlux_ops_state_view,
    dlux_update_skip_view,
    dlux_update_image_view,
    dlux_update_rollback_view,
    dlux_update_run_view,
    dlux_update_runtime_health,
    dlux_update_state_view,
)

# Links: linked apps, their devices, and pairing with a central panel
from .links import (
    client_app_delete_view,
    client_app_form_view,
    client_app_sign_out_view,
    control_panel_cancel_view,
    control_panel_connect_view,
    control_panel_page,
    control_panel_status_view,
    linked_device_rename_view,
    linked_device_sign_out_view,
    links_view,
)

from .assets import (
    asset_manager_delete,
    asset_manager_page,
    asset_manager_prune,
    asset_manager_rename,
    managed_asset_picker_upload,
    managed_image_picker_upload,
)
