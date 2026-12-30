# Imports of the required python modules and libraries
######################################################
from django.urls import path, re_path
from . import views, api
from django.contrib.auth import views as auth_views
from .views.public import font_stylesheet, home_icon, home_manifest, joined_stylesheet, page_stylesheet
from .views.jobs import dlux_job_download_view, dlux_job_status_view
from .views.strings import strings_script
from .views.weather import weather_current, weather_location_result, weather_locations
from .files import media as media_views
from .files import views as file_views
from .ocr import views as ocr_views

# app_name = 'dlux'

urlpatterns = [
    path('fonts/<slug:slug>.css', font_stylesheet, name='font_stylesheet'),
    re_path(r'^sys/api/styles/(?P<version>[0-9a-f]{16})\.css$', page_stylesheet, name='dlux_page_styles'),
    re_path(
        r'^sys/api/styles/(?P<tokens>(?:[0-9a-f]{6}){1,60})\.(?P<signed>[0-9a-f]{16})\.(?P<version>[0-9a-f]{16})\.css$',
        joined_stylesheet, name='dlux_joined_styles',
    ),
    re_path(
        r'^sys/api/strings/(?P<lang>[A-Za-z0-9_-]{1,16})\.(?P<version>[0-9a-f]{16})\.js$',
        strings_script, name='dlux_strings',
    ),
    re_path(
        r'^sys/api/home-screen/(?P<version>[0-9a-f]{16})/(?P<language>[A-Za-z0-9_-]{1,16})\.webmanifest$',
        home_manifest, name='dlux_home_manifest',
    ),
    re_path(
        r'^sys/api/home-screen/(?P<version>[0-9a-f]{16})/(?P<name>[a-z0-9-]{1,20})\.png$', home_icon, name='dlux_home_icon',
    ),
    path('sys/api/weather/', weather_current, name='weather_current'),
    path('sys/api/weather/locations/', weather_locations, name='weather_locations'),
    path('sys/api/weather/locations/<str:token>/', weather_location_result, name='weather_location_result'),
    # Auth URLs (Django defaults - no prefix needed when mounted at root)
    path('accounts/login/', views.CustomLoginView.as_view(), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('accounts/session-ended/', views.session_ended_view, name='session_ended'),
    path('accounts/session-keepalive/', views.session_keepalive_view, name='session_keepalive'),
    path('accounts/register/', views.register_view, name='register'),
    path('policies/<str:kind>/', views.policy_view, name='policy_page'),
    path('accounts/register/sent/', views.register_sent_view, name='register_sent'),
    path('accounts/register/verify/<str:token>/', views.register_verify_view, name='register_verify'),
    path('accounts/register/resend/', views.register_resend_view, name='register_resend'),
    path('accounts/email-code/', views.email_code_start_view, name='email_code_start'),
    path('accounts/email-code/verify/', views.email_code_verify_view, name='email_code_verify'),
    path('accounts/email-code/resend/', views.email_code_resend_view, name='email_code_resend'),
    path('accounts/email-code/consent/', views.email_code_consent_view, name='email_code_consent'),
    # Google and Apple sign-in for public users (docs/social-signin.md)
    path('accounts/social/<str:provider>/start/', views.social_start_view, name='social_start'),
    path('accounts/social/<str:provider>/callback/', views.social_callback_view, name='social_callback'),
    path('accounts/social/<str:provider>/continue/', views.social_continue_view, name='social_continue'),
    path('accounts/social/<str:provider>/status/', views.social_status_view, name='social_status'),
    path('accounts/social/<str:provider>/finish/', views.social_finish_view, name='social_finish'),

    # Apps that sign in through the browser (docs/client-apps.md)
    path('accounts/apps/authorize/', views.client_authorize_view, name='client_authorize'),
    path('accounts/apps/token/', views.client_token_view, name='client_token'),
    path('accounts/apps/revoke/', views.client_revoke_view, name='client_revoke'),
    path('accounts/apps/link/', views.client_link_view, name='client_link'),
    path('accounts/profile/link-device/', views.link_device_view, name='link_device'),
    path('accounts/profile/link-device/<str:handle>/', views.link_device_answer_view, name='link_device_answer'),
    path('sys/api/account/', views.client_account_view, name='client_account'),
    path('sys/api/device/', views.client_device_view, name='client_device'),

    # Forgot-password / reset flow (Dlux login-style, gated by forgot_password_enabled)
    path('accounts/password-reset/', views.DluxPasswordResetView.as_view(), name='password_reset'),
    path('accounts/password-reset/sent/', views.DluxPasswordResetDoneView.as_view(), name='password_reset_done'),
    path('accounts/reset/<uidb64>/<token>/', views.DluxPasswordResetConfirmView.as_view(), name='password_reset_confirm'),
    path('accounts/reset/done/', views.DluxPasswordResetCompleteView.as_view(), name='password_reset_complete'),
    path('accounts/overview/', views.account_overview, name='account_overview'),
    path('accounts/profile/', views.user_profile, name='user_profile'),
    path('accounts/welcome/', views.initial_user_setup, name='initial_user_setup'),
    path('accounts/profile/sessions/<str:session_key>/revoke/', views.revoke_profile_session, name='revoke_profile_session'),
    path('accounts/profile/device/trust/', views.trust_current_device, name='trust_current_device'),
    # Google and Apple accounts on the profile (docs/social-signin.md, Connected accounts)
    path('accounts/profile/connect/<str:provider>/', views.connect_account_view, name='connect_account'),
    path('accounts/profile/connect/<str:provider>/open/', views.open_account_provider_view, name='open_account_provider'),
    path('accounts/profile/disconnect/<int:pk>/', views.disconnect_account_view, name='disconnect_account'),
    path('accounts/devices/<int:pk>/sign-out/', views.linked_device_sign_out_view, name='linked_device_sign_out'),
    path('accounts/devices/<int:pk>/rename/', views.linked_device_rename_view, name='linked_device_rename'),
    path('accounts/confirm/', views.confirm_identity_view, name='confirm_identity'),
    path('accounts/confirm/code/', views.send_identity_code_view, name='send_identity_code'),
    path('accounts/confirm/<str:provider>/', views.confirm_with_provider_view, name='confirm_with_provider'),
    path('accounts/profile/edit/<str:pk>/modal/', views.DynamicModalManagerView.as_view(
        model=views.User,
        form_class=views.UserProfileEditForm,
        show_table=False,
    ), name='modal_profile_edit'),
    
    # System URLs (all prefixed with sys/)
    # path('sys/', views.dashboard, name='sys_dashboard'),
    path('sys/setup/', views.system_setup_view, name='system_setup'),
    path('sys/settings/export/', views.export_system_settings_view, name='system_settings_export'),
    # Options-page config import: review a diff, then apply only what is ticked.
    # Distinct from the first-launch import, which fills an empty form.
    path('sys/settings/import/preview/', views.settings_import_preview_view, name='system_settings_import_preview'),
    path('sys/settings/import/review/', views.settings_import_review_view, name='system_settings_import_review'),
    path('sys/settings/import/apply/', views.settings_import_apply_view, name='system_settings_import_apply'),
    path('sys/settings/import/revert/', views.settings_import_revert_view, name='system_settings_import_revert'),
    path('sys/settings/step/<slug:step>/', views.settings_step_view, name='settings_step'),
    path('sys/settings/email/health/', views.email_health_check_view, name='email_health_check'),
    path('sys/settings/email/apply/', views.email_config_apply_view, name='email_config_apply'),
    path('sys/settings/signin/<str:provider>/remove-secret/', views.signin_secret_remove_view, name='signin_secret_remove'),
    path('sys/settings/preview/draft/', views.system_settings_preview_draft_view, name='system_settings_preview_draft'),
    path('sys/settings/preview/modal-content/', views.system_settings_preview_sample_modal_view, name='system_settings_preview_sample_modal'),
    path('sys/settings/preview/sample/<str:kind>/', views.system_settings_preview_sample_view, name='system_settings_preview_sample'),
    path('sys/settings/email/send-test/', views.email_send_test_view, name='email_send_test'),
    path('sys/users/', views.UserListView.as_view(), name='manage_users'),
    path('sys/registrations/', views.pending_registrations_view, name='pending_registrations'),
    path('sys/registrations/<int:pk>/approve/', views.approve_registration_view, name='approve_registration'),
    path('sys/registrations/<int:pk>/reject/', views.reject_registration_view, name='reject_registration'),

    # User Modal CRUD (dedicated route with custom form)
    path('sys/modals/users/', views.DynamicModalManagerView.as_view(
        model=views.User,
        form_class=views.CustomUserCreationForm,
        show_table=False,
    ), name='modal_user'),
    path('sys/modals/users/<str:pk>/', views.DynamicModalManagerView.as_view(
        model=views.User,
        form_class=views.CustomUserChangeForm,
        show_table=False,
    ), name='modal_user_edit'),
    path('sys/modals/users/<str:pk>/permissions/', views.DynamicModalManagerView.as_view(
        model=views.User,
        form_class=views.CustomUserPermissionsForm,
        show_table=False,
    ), name='modal_user_permissions'),
    # User Detail Modal
    path('sys/users/<int:pk>/modal/', views.UserDetailModalView.as_view(), name='user_detail_modal'),
    path('sys/users/<int:user_pk>/accounts/<int:pk>/remove/', views.remove_user_account_view, name='remove_user_account'),
    path('sys/users/<int:pk>/report/', views.user_report_modal_view, name='user_report_modal'),
    path('sys/users/<int:pk>/report.xlsx', views.user_report_xlsx_view, name='user_report_xlsx'),
    # User Reset Password
    path('sys/reset_password/<int:pk>/', views.reset_password, name='reset_password'),
    # User Activity Log URLs
    path('sys/logs/', views.UserActivityLogView.as_view(), name='user_activity_log'),
    path('sys/logs/<int:pk>/details/', views.ActivityLogDetailView.as_view(), name='user_activity_log_detail'),
    # Reports URLs
    path('sys/reports/', views.reports_overview_view, name='reports_overview'),
    path('sys/reports/export.xlsx', views.reports_overview_xlsx_view, name='reports_overview_xlsx'),
    path('sys/reports/export/start/', views.reports_overview_xlsx_start_view, name='reports_overview_xlsx_start'),
    path('sys/api/jobs/<str:token>/', dlux_job_status_view, name='dlux_job_status'),
    path('sys/api/jobs/<str:token>/download/', dlux_job_download_view, name='dlux_job_download'),
    path('sys/reports/print/', views.reports_print_view, name='reports_print'),
    path('sys/reports/backup.zip', views.reports_backup_zip_view, name='reports_backup_zip'),
    path('sys/reports/backup/start/', views.reports_backup_start_view, name='reports_backup_start'),
    path('sys/reports/backup/<str:token>/status/', views.reports_backup_status_view, name='reports_backup_status'),
    path('sys/reports/backup/<str:token>/download/', views.reports_backup_download_view, name='reports_backup_download'),
    # System Backup & Restore URLs (superuser only)
    path('sys/backup/', views.system_backup_page, name='system_backup_page'),
    path('sys/backup/create/', views.system_backup_create_view, name='system_backup_create'),
    path('sys/backup/upload/', views.system_backup_upload_view, name='system_backup_upload'),
    path('sys/backup/status/', views.system_backup_list_status_view, name='system_backup_list_status'),
    path('sys/backup/restore/', views.system_restore_start_view, name='system_restore_start'),
    path('sys/backup/restore/status/', views.system_restore_list_status_view, name='system_restore_list_status'),
    path('sys/backup/restore/<str:token>/status/', views.system_restore_status_view, name='system_restore_status'),
    path('sys/backup/<str:token>/status/', views.system_backup_status_view, name='system_backup_status'),
    path('sys/backup/<str:token>/download/', views.system_backup_download_view, name='system_backup_download'),
    path('sys/backup/<str:token>/download-chain/', views.system_backup_chain_download_view, name='system_backup_chain_download'),
    path('sys/backup/<str:token>/delete/', views.system_backup_delete_view, name='system_backup_delete'),
    path('sys/backup/<str:token>/resume/', views.system_backup_resume_view, name='system_backup_resume'),
    path('sys/backup/<str:token>/cancel/', views.system_backup_cancel_view, name='system_backup_cancel'),
    # Scope Management URLs
    path('sys/scopes/manage/', views.manage_scopes, name='manage_scopes'),
    path('sys/scopes/form/', views.get_scope_form, name='get_scope_form'),
    path('sys/scopes/form/<int:pk>/', views.get_scope_form, name='get_scope_form'),
    path('sys/scopes/save/', views.save_scope, name='save_scope'),
    path('sys/scopes/save/<int:pk>/', views.save_scope, name='save_scope'),
    path('sys/scopes/delete/<int:pk>/', views.delete_scope, name='delete_scope'),
    path('sys/scopes/<int:pk>/detail/', views.scope_detail, name='scope_detail'),
    path('sys/scopes/<int:pk>/public-registration-default/', views.toggle_scope_public_registration_default, name='toggle_scope_public_registration_default'),
    path('sys/scopes/toggle/', views.toggle_scopes, name='toggle_scopes'),
    path('sys/scopes/toggle-auto/', views.toggle_auto_scopes, name='toggle_auto_scopes'),
    # Permission Group / Preset Management URLs
    path('sys/groups/manage/', views.manage_groups, name='manage_groups'),
    path('sys/groups/form/', views.get_group_form, name='get_group_form'),
    path('sys/groups/form/<int:pk>/', views.get_group_form, name='get_group_form'),
    path('sys/groups/save/', views.save_group, name='save_group'),
    path('sys/groups/save/<int:pk>/', views.save_group, name='save_group'),
    path('sys/groups/<int:pk>/delete/', views.delete_group, name='delete_group'),
    path('sys/groups/<int:pk>/members/', views.group_members, name='group_members'),
    path('sys/groups/<int:pk>/members/save/', views.save_group_members, name='save_group_members'),
    path('sys/groups/<int:pk>/public-registration-default/', views.toggle_group_public_registration_default, name='toggle_group_public_registration_default'),
    # Sections Management URLs
    path('sys/options/', views.options_view, name='options_view'),
    path('sys/assets/upload/', views.managed_asset_picker_upload, name='managed_asset_picker_upload'),
    path('sys/files/convert/', file_views.convert_to_pdf, name='dlux_files_convert'),
    path('sys/files/media-access/', media_views.media_access, name='dlux_media_access'),
    path('sys/files/<str:app_label>/<str:model_name>/<str:pk>/<str:field_name>/source/', file_views.document_file_source, name='dlux_document_file_source'),
    path('sys/files/<str:app_label>/<str:model_name>/<str:pk>/<str:field_name>/download/', file_views.document_file_download, name='dlux_document_file_download'),
    path('sys/files/<str:app_label>/<str:model_name>/<str:pk>/<str:field_name>/edit/', file_views.document_file_edit, name='dlux_document_file_edit'),
    path('sys/files/<str:app_label>/<str:model_name>/<str:pk>/<str:field_name>/history/', file_views.document_file_history, name='dlux_document_file_history'),
    path('sys/files/<str:app_label>/<str:model_name>/<str:pk>/<str:field_name>/text/', ocr_views.document_file_text, name='dlux_document_file_text'),
    path('sys/files/<str:app_label>/<str:model_name>/<str:pk>/<str:field_name>/history/<int:version>/download/', file_views.document_file_version, name='dlux_document_file_version'),
    # Pre-1.9 route, kept so a cached page or an unchanged template still posts somewhere real.
    path('sys/setup/assets/upload/', views.managed_asset_picker_upload, name='managed_image_picker_upload'),
    # Links: apps that sign in, their sign-ins, the central panel
    path('sys/links/', views.links_view, name='manage_links'),
    path('sys/links/apps/add/', views.client_app_form_view, name='client_app_add'),
    path('sys/links/apps/<int:pk>/', views.client_app_form_view, name='client_app_edit'),
    path('sys/links/apps/<int:pk>/delete/', views.client_app_delete_view, name='client_app_delete'),
    path('sys/links/apps/<int:pk>/sign-out/', views.client_app_sign_out_view, name='client_app_sign_out'),
    path('sys/assets/', views.asset_manager_page, name='manage_assets'),
    path('sys/assets/delete/<int:pk>/', views.asset_manager_delete, name='manage_assets_delete'),
    path('sys/assets/rename/<int:pk>/', views.asset_manager_rename, name='manage_assets_rename'),
    path('sys/assets/prune/', views.asset_manager_prune, name='manage_assets_prune'),
    # ScanLink installer distribution. The manifest is what the tray app polls;
    # the download view is the only route to the bytes, which are stored as
    # protected managed assets and are not reachable over MEDIA_URL.
    path('scanlink/update.json', views.scanlink_update_manifest, name='scanlink_update_manifest'),
    path('scanlink/download/<int:pk>/', views.scanlink_download, name='scanlink_download'),
    path('scanlink/releases/upload/', views.scanlink_release_upload, name='scanlink_release_upload'),
    path('scanlink/releases/', views.scanlink_releases_modal, name='scanlink_releases_modal'),
    path('sys/options/app-settings/<str:namespace>/', views.app_settings_modal_view, name='dlux_app_settings_modal'),
    path('sys/options/app-settings-group/<str:group_id>/', views.app_settings_group_modal_view, name='dlux_app_settings_group_modal'),
    path('sys/api/task-worker-health/', views.task_worker_health_view, name='task_worker_health'),
    path('sys/api/ribbon-tabs/', views.ribbon_tabs_preview_view, name='ribbon_tabs_preview'),
    path('sys/admin/force-password-change-all/', views.force_password_change_all_view, name='dlux_force_pass_change_all'),
    path('sys/admin/data-reset/preview/', views.data_reset_preview_view, name='dlux_data_reset_preview'),
    path('sys/admin/data-reset/execute/', views.data_reset_execute_view, name='dlux_data_reset_execute'),
    path('search/', views.global_search_view, name='global_search'),
    path('sys/debug/notifications/', views.debug_notifications_view, name='debug_notifications'),
    path('sys/sections/', views.core_models_view, name='manage_sections'),
    path('sys/subsection/add/', views.add_subsection, name='add_subsection'),
    path('sys/subsection/edit/<int:pk>/', views.edit_subsection, name='edit_subsection'),
    path('sys/subsection/delete/<int:pk>/', views.delete_subsection, name='delete_subsection'),
    path('sys/section/delete/', views.delete_section, name='delete_section'),
    path('sys/section/details/', views.get_section_details, name='get_section_details'),
    # 2FA URLs
    path('sys/2fa/verify/enable/', views.verify_otp_view, {'intent': 'enable'}, name='verify_otp_enable'), # Maps to generic enable if needed, or specific
    path('sys/2fa/verify/login/', views.verify_otp_view, {'intent': 'login'}, name='verify_otp_login'),
    path('sys/2fa/verify/', views.verify_otp_view, name='verify_otp_generic'),
    path('sys/2fa/enable/', views.enable_2fa, name='enable_2fa'),
    path('sys/2fa/setup/totp/', views.setup_totp, name='setup_totp'),
    path('sys/2fa/disable/', views.disable_2fa, name='disable_2fa'),
    path('sys/2fa/backup-codes/generate/', views.generate_backup_codes, name='generate_backup_codes'),
    path('sys/2fa/resend/<str:intent>/', views.resend_otp, name='resend_otp'), # Generic resend
    path('sys/2fa/resend/', views.resend_otp, {'intent': 'login'}, name='resend_otp_login'),
    # Sidebar Toggle URL
    path('sys/toggle-sidebar/', views.toggle_sidebar, name='toggle_sidebar'),
    # Autofill API
    path('sys/api/last-entry/<str:app_label>/<str:model_name>/', api.get_last_entry, name='api_get_last_entry'),
    # model details API
    path('sys/api/details/<str:app_label>/<str:model_name>/empty_schema/', api.get_model_details, {'pk': 'empty_schema'}, name='api_get_empty_schema'),
    path('sys/api/details/<str:app_label>/<str:model_name>/<int:pk>/', api.get_model_details, name='api_get_model_details'),
    # The order of a model's records, from a list that waits for "Save order"
    path('sys/api/order/<str:app_label>/<str:model_name>/', api.save_order, name='dlux_save_order'),
    # preferences API
    path('sys/api/second-label/', api.suggest_second_label, name='second_label_suggestion'),
    path('sys/api/settings/tables/automatic-labels/', api.add_automatic_labels, name='automatic_labels'),
    path('sys/api/settings/tables/label-records/', api.look_at_label_records, name='label_records'),
    path('sys/api/settings/tables/file-name/', api.file_name_example, name='file_name_example'),
    path('sys/api/preferences/tables/columns/', api.user_table_columns, name='user_table_columns'),
    path('sys/api/preferences/update/', api.update_preferences, name='update_preferences'),
    path('sys/api/preferences/reset/', api.reset_preferences, name='reset_preferences'),
    path('sys/api/preferences/pins/', api.update_pins, name='update_pins'),
    path('sys/api/preferences/dialogs/reset/', api.reset_dialog_prompts, name='reset_dialog_prompts'),
    path('sys/api/preferences/app/<str:namespace>/', api.update_app_preference, name='update_app_preference'),
    # System-level app-owned config (superuser only)
    path('sys/api/system-config/app/<str:namespace>/', api.update_app_system_config, name='update_app_system_config'),
    # notifications API
    path('sys/api/notifications/', api.notifications_list, name='notifications_list'),
    path('sys/api/notifications/read-all/', api.notifications_mark_all_read, name='notifications_read_all'),
    path('sys/api/notifications/clear-all/', api.notifications_clear_all, name='notifications_clear_all'),
    path('sys/api/notifications/<int:pk>/read/', api.notification_mark_read, name='notification_mark_read'),
    path('sys/api/notifications/<int:pk>/dismiss/', api.notification_dismiss, name='notification_dismiss'),
    # Generated-Compose DjangoLux updater
    path('sys/api/dlux-update/runtime-health/', views.dlux_update_runtime_health, name='dlux_update_runtime_health'),
    path('sys/api/dlux-update/state/', views.dlux_update_state_view, name='dlux_update_state'),
    path('sys/api/dlux-update/check/', views.dlux_update_check_view, name='dlux_update_check'),
    path('sys/api/dlux-update/skip/', views.dlux_update_skip_view, name='dlux_update_skip'),
    path('sys/api/dlux-update/channel/', views.dlux_update_channel_view, name='dlux_update_channel'),
    path('sys/api/dlux-update/interval/', views.dlux_update_interval_view, name='dlux_update_interval'),
    path('sys/api/dlux-ops/state/', views.dlux_ops_state_view, name='dlux_ops_state'),
    path('sys/api/dlux-ops/run/', views.dlux_ops_run_view, name='dlux_ops_run'),
    path('sys/operations/', views.dlux_operations_panel_view, name='dlux_operations_panel'),
    path('sys/api/dlux-update/apply/', views.dlux_update_apply_view, name='dlux_update_apply'),
    path('sys/api/dlux-update/image/', views.dlux_update_image_view, name='dlux_update_image'),
    path('sys/api/dlux-update/rollback/', views.dlux_update_rollback_view, name='dlux_update_rollback'),
    path('sys/api/dlux-update/runs/<str:token>/', views.dlux_update_run_view, name='dlux_update_run'),
    # Pairing with a central panel (part of the Links window; the first address leads there)
    path('sys/control-panel/', views.control_panel_page, name='control_panel'),
    path('sys/control-panel/connect/', views.control_panel_connect_view, name='control_panel_connect'),
    path('sys/control-panel/cancel/', views.control_panel_cancel_view, name='control_panel_cancel'),
    path('sys/api/control-panel/status/', views.control_panel_status_view, name='control_panel_status'),
    # Dynamic Modal CRUD
    path('sys/modals/manager/<str:app_label>/<str:model_name>/<str:pk>/', views.DynamicModalManagerView.as_view(), name='modal_manager'),
    path('sys/modals/delete/<str:app_label>/<str:model_name>/<int:pk>/', views.DynamicModalDeleteView.as_view(), name='modal_delete'),
]
