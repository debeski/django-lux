"""The parts DjangoLux's own texts are split into for the translation table.

`PARTS` lists them in the order the table offers them. A part has names: ``sidebar``
takes the key ``sidebar`` and every key that begins with ``sidebar_``. Of several names
that fit, the longest decides, so ``form_scope`` can leave the part that has ``form``.

What only says which kind of text a key is does not count: ``form_sys_sidebar_audience``
goes where ``sidebar`` goes. A text of a new component needs a name here; one that no
name fits goes into `GENERAL`, whatever its kind, and
`dlux/tests/test_translation_parts.py` keeps that small.

The label of a part is the text ``translation_part_<id>``.
"""

from functools import lru_cache

GENERAL = 'general'

#: Kinds of settings texts. What is left names the component.
SETTING_KINDS = ('form_sys_', 'help_sys_', 'label_systemsettings_', 'system_settings_', 'error_sys_')

#: Kinds of other texts, looked past only when the whole key fits no part.
TEXT_KINDS = ('err_', 'msg_', 'btn_', 'form_', 'help_', 'label_')

PARTS = (
    ('signin', (
        'login', 'logout', 'forgot_password', 'password_reset', 'back_to_login',
        'social', 'signin', 'captcha', 'session_ended', 'session_timeout', 'username',
    )),
    ('security', (
        'security', 'password', 'passwords', '2fa', 'twofa', 'totp', 'otp', 'email_2fa', 'backup_codes',
        'identity', 'current_password', 'strong_password', 'enforce',
        'force_pass', 'force_password', 'client_ip', 'inactivity', 'prevent', 'purge',
        'form_old_password', 'form_new_password', 'form_confirm_new_password', 'form_password',
        'form_disconnect_providers', 'form_sign_out', 'form_email_code',
        'help_password', 'help_disconnect_providers', 'help_sign_out',
        'btn_send_code', 'btn_resend_code', 'btn_generate_new', 'btn_view_generate', 'btn_download_txt',
        'btn_close_reload', 'btn_change_password', 'btn_confirm_password_change',
        'msg_confirm_generate_backup', 'msg_confirm_add_totp', 'msg_confirm_disable_2fa',
        'msg_code_sent', 'msg_providers_unlinked', 'err_already_enabled', 'err_failed_send_otp',
        'err_unable_send_code', 'err_unable_save_totp',
    )),
    ('registration', (
        'registration', 'register', 'pending_registrations', 'no_pending_registrations', 'public_registration',
        'consent', 'privacy', 'terms', 'policy', 'honeypot', 'error_consent_needs_policy', 'verification',
        'check_email', 'seconds_unit', 'create_account', 'btn_resend_link', 'btn_approve', 'btn_reject',
        'msg_public_form_rate_limited', 'msg_verification_email',
    )),
    ('public', (
        'homepage', 'home', 'root_home', 'public', 'greeting', 'contact_admin',
    )),
    ('titlebar', ('titlebar', 'show_titlebar', 'btn_home', 'search', 'global_search', 'selector')),
    ('sidebar', ('sidebar',)),
    ('bottom_bar', ('bottom_bar', 'menu_badge')),
    ('navbar', ('navbar', 'move_up', 'move_down')),
    ('ribbon', ('ribbon', 'choice_chain', 'choice_rail', 'choice_tiered')),
    ('options', (
        'options', 'overview', 'pins', 'reset', 'accessibility', 'high_contrast', 'grayscale', 'invert', 'large_text',
        'no_animations', 'assist', 'option_not_changed', 'err_unable_update_preferences',
    )),
    ('appearance', (
        'appearance', 'theme', 'themes', 'typography', 'font', 'default_font', 'default_fonts', 'default_theme',
        'allowed', 'allow_user_font', 'allow_user_theme', 'error_default_theme_not_allowed',
    )),
    ('tables', (
        'table', 'tables', 'tbl', 'row', 'personal_columns', 'filter', 'edges', 'card_edges', 'zebra', 'sticky',
        'resizable', 'default_table', 'show_audit', 'show_soft', 'record_visibility', 'actions', 'sortable', 'download',
        'err_download', 'err_export', 'list', 'no_items', 'label_created', 'label_updated', 'label_deleted',
    )),
    ('forms', (
        'forms', 'form_density', 'default_form', 'layout', 'inplace_navigation', 'short_button', 'modal', 'default_modal', 'lookup', 'unsaved',
        'autofill', 'entry_clipboard', 'file_field', 'icon', 'delete', 'related_none', 'related_records',
        'confirm', 'msg_form_error', 'save_record_gone', 'blank_choice', 'err_cannot_delete_related', 'loading', 'yes',
    )),
    ('branding', ('branding', 'system_name', 'system_names', 'logo', 'favicon', 'footer', 'asset', 'assets')),
    ('languages', (
        'language', 'languages', 'lang', 'default_lang', 'allow_user_language', 'apply_language', 'translation',
        'translations', 'second_label',
    )),
    ('settings', (
        'settings', 'system_setup', 'setup', 'tree', 'preview', 'extras', 'app_settings', 'btn_preview',
        'system_settings_btn', 'system_settings_title', 'system_settings_desc', 'system_settings_extra',
        'system_settings_project_settings', 'system_settings_export', 'system_settings_import',
        'form_sys_import_config', 'help_sys_import_config',
    )),
    ('profile', (
        'profile', 'stats', 'timeline', 'nudge', 'onboarding', 'initial_user_setup',
        'back_to_profile', 'no_activity_recorded', 'btn_edit_profile', 'form_profile_pic', 'btn_update_data',
        'help_email_current_password', 'help_email_no_password', 'form_tagline', 'help_tagline', 'allow_user_home', 'msg_picture',
    )),
    ('devices', (
        'link', 'links', 'linked', 'client', 'connect', 'connected', 'disconnect', 'disconnected', 'device',
        'signed_in_devices', 'session', 'active_sessions', 'no_active_sessions', 'current_session',
        'trust', 'trusted', 'provider', 'control_link', 'account_connect', 'account_disconnect',
        'remove_account', 'msg_confirm_sign_out_session', 'msg_confirm_trust', 'msg_devices', 'sign_out',
    )),
    ('users', (
        'user', 'manage_users', 'add_user', 'edit_user', 'delete_user', 'back_to_users',
        'form_firstname', 'form_lastname', 'form_email', 'form_phone', 'form_is_active', 'form_is_staff',
        'form_assigned_home_url', 'form_force_password', 'help_username', 'help_email', 'help_phone',
        'help_is_active', 'help_is_staff', 'help_assigned_home_url', 'help_force_password',
        'account', 'regular_user', 'badge', 'role', 'staff', 'tier', 'perm', 'permission', 'permissions', 'can',
        'group', 'add_group', 'edit_group', 'manage_groups', 'edit_permissions',
        'scope', 'add_scope', 'edit_scope', 'manage_scopes', 'enable_scopes', 'enable_auto_scopes',
        'cannot_disable_scopes', 'reset_password', 'date_joined', 'yes_activate', 'question_mark',
        'err_no_edit_permission', 'err_no_delete_permission', 'err_cannot', 'err_reset_own_password',
        'err_staff_needs_password', 'tbl_2fa_status', 'tbl_online', 'tbl_staff_tier', 'tbl_user_is_active',
    )),
    ('sections', ('model', 'app', 'subsection', 'subsections', 'manage_sections', 'manage_records')),
    ('reports', ('reports', 'user_report')),
    ('activity', (
        'activity', 'log', 'logging', 'action', 'audit', 'no_details', 'view_details',
        'error_loading_details', 'label_id', 'label_user', 'label_timestamp', 'label_changes',
        'label_previous_value', 'label_new_value', 'label_related_object',
    )),
    ('notifications', (
        'notification', 'notifications', 'notif', 'notify', 'account_notice', 'clear_all_notifications',
        'mark_all_read', 'dismiss',
    )),
    ('email', ('email',)),
    ('backups', ('backup', 'backups', 'sysbackup')),
    ('restore', ('sysrestore', 'restore', 'data_reset')),
    ('updates', (
        'dlux_update', 'dlux_release', 'dlux_version', 'composer', 'python_version', 'django_version', 'drf_version',
        'notif_app_updated',
    )),
    ('system', (
        'dlux_ops', 'admin_panel', 'admin_commands', 'system_info', 'service', 'status', 'api', 'cache', 'db',
        'database', 'storage', 'memory', 'tasks', 'os', 'server_time',
    )),
    ('documents', ('pdf', 'files', 'ocr', 'scan', 'scanlink', 'decrypter')),
    ('weather', ('weather',)),
    ('tours', ('tut', 'tour')),
    (GENERAL, ()),
)

_PART_BY_NAME = {name: part for part, names in PARTS for name in names}


def _longest_name(key):
    """The longest name that is ``key`` or begins it, whole words only."""
    while key and key not in _PART_BY_NAME:
        key = key.rpartition('_')[0]
    return key


def name_of(key):
    """The name in `PARTS` that decides where ``key`` goes, or ''."""
    for kind in SETTING_KINDS:
        if key.startswith(kind) and (name := _longest_name(key[len(kind):])):
            return name
    return _longest_name(key) or next(
        (_longest_name(key[len(kind):]) for kind in TEXT_KINDS if key.startswith(kind)), '')


@lru_cache(maxsize=None)
def part_of(key):
    """The id of the part a text of DjangoLux belongs to."""
    return _PART_BY_NAME.get(name_of(key), GENERAL)
