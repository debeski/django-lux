"""The Notifications step."""

from crispy_forms.layout import Div, Field, Row
from django import forms

from ...system.normalizers import normalize_notification_config
from ...system.settings_keys import value_at
from ...utils.markup import FinishedHTML
from ..builders import build_settings_toggle_field
from .base import SettingsStep


class NotificationsStep(SettingsStep):
    slug = 'notifications'
    title = 'Notifications'

    notifications_enabled = forms.BooleanField(required=False, initial=True)
    notification_flash_enabled = forms.BooleanField(required=False, initial=True)
    notification_flash_position = forms.ChoiceField(required=False, initial='top_center')
    notification_flash_size = forms.ChoiceField(required=False, initial='balanced')
    notification_flash_style = forms.ChoiceField(required=False, initial='panel')
    notification_flash_text_size = forms.ChoiceField(required=False, initial='md')
    notification_flash_timeout_ms = forms.IntegerField(
        required=False, min_value=0, max_value=60000, initial=3200,
        widget=forms.NumberInput(attrs={'class': 'form-control glass-input'}))
    notification_flash_max_visible = forms.IntegerField(
        required=False, min_value=1, max_value=10, initial=3,
        widget=forms.NumberInput(attrs={'class': 'form-control glass-input'}))
    notification_drawer_enabled = forms.BooleanField(required=False, initial=True)
    notification_badge_enabled = forms.BooleanField(required=False, initial=True)
    notification_bridge_enabled = forms.BooleanField(required=False, initial=False)
    notification_email_enabled = forms.BooleanField(required=False, initial=False)
    notification_email_default = forms.BooleanField(required=False, initial=False)
    notification_auto_crud_enabled = forms.BooleanField(required=False, initial=True)
    notification_auto_create = forms.BooleanField(required=False, initial=True)
    notification_auto_update = forms.ChoiceField(required=False, initial='summary')
    notification_auto_delete = forms.BooleanField(required=False, initial=True)

    # Where each field stands in ``notification_config``. Not every stored key has a control.
    NOTIFICATION_KEYS = {
        'notifications_enabled': ('enabled',),
        'notification_flash_enabled': ('flash', 'enabled'),
        'notification_flash_position': ('flash', 'position'),
        'notification_flash_size': ('flash', 'size'),
        'notification_flash_text_size': ('flash', 'text_size'),
        'notification_flash_style': ('flash', 'style'),
        'notification_flash_timeout_ms': ('flash', 'timeout_ms'),
        'notification_flash_max_visible': ('flash', 'max_visible'),
        'notification_drawer_enabled': ('drawer', 'enabled'),
        'notification_badge_enabled': ('drawer', 'badge_enabled'),
        'notification_bridge_enabled': ('bridge', 'django_messages_enabled'),
        'notification_email_enabled': ('email', 'enabled'),
        'notification_email_default': ('email', 'default'),
        'notification_auto_crud_enabled': ('automatic', 'scoped_model_crud'),
        'notification_auto_create': ('automatic', 'create'),
        'notification_auto_update': ('automatic', 'update'),
        'notification_auto_delete': ('automatic', 'delete'),
    }

    def read(self, row):
        stored = normalize_notification_config(self.context.stored(row, 'notification_config', 'notifications'))
        return {name: value_at(stored, path)[0] for name, path in NotificationsStep.NOTIFICATION_KEYS.items()}

    def set_up(self):
        text = self.text
        self.name_field(
            'notifications_enabled', text('form_sys_notifications_enabled', 'Enable notifications'),
            text('help_sys_notifications_enabled',
                 'Master switch for the entire notification subsystem. When off, flash notices, the titlebar '
                 'drawer/badge, emails, automatic CRUD notifications, and notify(...) are all suppressed.'))
        self.name_field(
            'notification_flash_enabled', text('form_sys_notification_flash_enabled', 'Show flash notices'),
            text('help_sys_notification_flash_enabled', 'Show short-lived notices for user-facing events.'))
        self.name_field(
            'notification_flash_position', text('form_sys_notification_flash_position', 'Flash position'),
            text('help_sys_notification_flash_position',
                 'Sets where flash notices appear on the page. Start and end automatically follow the interface '
                 'direction.'))
        self.offer(
            'notification_flash_position',
            ('top_center', 'bi-align-top', text('notification_position_top_center', 'Top center'),
             text('notification_position_top_center_desc', 'Centred above the page content.')),
            ('top_start', 'bi-box-arrow-in-up-left', text('notification_position_top_start', 'Top start'),
             text('notification_position_top_start_desc', 'Top corner on the reading side.')),
            ('top_end', 'bi-box-arrow-in-up-right', text('notification_position_top_end', 'Top end'),
             text('notification_position_top_end_desc', 'Top corner on the far side.')),
            ('bottom_start', 'bi-box-arrow-in-down-left', text('notification_position_bottom_start', 'Bottom start'),
             text('notification_position_bottom_start_desc', 'Bottom corner on the reading side.')),
            ('bottom_end', 'bi-box-arrow-in-down-right', text('notification_position_bottom_end', 'Bottom end'),
             text('notification_position_bottom_end_desc', 'Bottom corner on the far side.')),
        )
        self.name_field(
            'notification_flash_size', text('form_sys_notification_flash_size', 'Flash size'),
            text('help_sys_notification_flash_size',
                 "Controls each flash notice's width and padding: Compact, Balanced, or Prominent."))
        self.offer(
            'notification_flash_size',
            ('compact', 'bi-arrows-angle-contract', text('notification_size_compact', 'Compact'),
             text('notification_size_compact_desc', 'A slim strip that stays out of the way.')),
            ('balanced', 'bi-square', text('notification_size_balanced', 'Balanced'),
             text('notification_size_balanced_desc', 'The standard flash size.')),
            ('prominent', 'bi-arrows-angle-expand', text('notification_size_prominent', 'Prominent'),
             text('notification_size_prominent_desc', 'A larger flash that is hard to miss.')),
        )
        self.name_field(
            'notification_flash_style', text('form_sys_notification_flash_style', 'Flash style'),
            text('help_sys_notification_flash_style',
                 'How a flash notice looks: with a coloured edge (Accent), as a raised panel (Panel), or plain '
                 '(Flat).'))
        self.offer(
            'notification_flash_style',
            ('accent', 'bi-bookmark-fill', text('ribbon_style_accent', 'Accent'),
             text('notification_style_accent_desc', 'A coloured edge down the side of the notice.')),
            ('panel', 'bi-square-half', text('ribbon_style_panel', 'Panel'),
             text('notification_style_panel_desc', 'A rounded, raised notice.')),
            ('flat', 'bi-dash-lg', text('ribbon_style_flat', 'Flat'),
             text('notification_style_flat_desc', 'A plain notice with a thin border.')),
        )
        self.name_field(
            'notification_flash_text_size', text('form_sys_notification_flash_text_size', 'Flash text size'),
            text('help_sys_notification_flash_text_size', 'Controls the message text size inside flash notices.'))
        self.offer(
            'notification_flash_text_size',
            ('sm', 'S', text('titlebar_size_sm', 'Small'),
             text('notification_text_size_sm_desc', 'Compact flash text.')),
            ('md', 'M', text('titlebar_size_md', 'Medium'),
             text('notification_text_size_md_desc', 'Balanced default flash text.')),
            ('lg', 'L', text('titlebar_size_lg', 'Large'),
             text('notification_text_size_lg_desc', 'Larger flash text.')),
        )
        self.name_field(
            'notification_flash_timeout_ms', text('form_sys_notification_flash_timeout', 'Flash timeout (ms)'),
            text('help_sys_notification_flash_timeout',
                 'Milliseconds before a flash notice closes automatically. Use 0 to keep it visible until dismissed.'))
        self.name_field(
            'notification_flash_max_visible',
            text('form_sys_notification_flash_max_visible', 'Max visible flash notices'),
            text('help_sys_notification_flash_max_visible',
                 'Maximum number of flash notices rendered together (1-10).'))
        self.name_field(
            'notification_drawer_enabled',
            text('form_sys_notification_drawer_enabled', 'Enable titlebar notification drawer'),
            text('help_sys_notification_drawer_enabled',
                 'Store user-facing notifications under the titlebar icon for authenticated users.'))
        self.name_field('notification_badge_enabled', text('form_sys_notification_badge_enabled', 'Show unread badge'))
        self.name_field(
            'notification_bridge_enabled',
            text('form_sys_notification_bridge_enabled', 'Import legacy Django messages'),
            text('help_sys_notification_bridge_enabled',
                 'Drain host-project Django messages into Dlux flash notices when enabled.'))
        self.name_field(
            'notification_email_enabled',
            text('form_sys_notification_email_enabled', 'Enable notification email channel'),
            text('help_sys_notification_email_enabled',
                 'Master gate for notification emails. Requires configured Dlux email delivery; when off, rules and '
                 'notify(..., email=True) cannot send mail.'))
        self.name_field(
            'notification_email_default', text('form_sys_notification_email_default', 'Email by default'),
            text('help_sys_notification_email_default',
                 'After the email channel is allowed, send eligible persisted notifications by email unless a rule '
                 'or notify(...) call overrides delivery.'))
        self.name_field(
            'notification_auto_crud_enabled',
            text('form_sys_notification_auto_crud', 'Enable automatic ScopedModel CRUD notifications'),
            text('help_sys_notification_auto_crud',
                 'Routes ScopedModel changes to authorized watchers and related users. The actor receives only '
                 'configured flash feedback by default.'))
        self.name_field(
            'notification_auto_create', text('form_sys_notification_auto_create', 'Automatic create notifications'),
            text('help_sys_notification_auto_create',
                 'Notify authorized recipients about new ScopedModel records, excluding the actor by default.'))
        self.name_field(
            'notification_auto_update', text('form_sys_notification_auto_update', 'Automatic update mode'),
            text('help_sys_notification_auto_update',
                 'Off suppresses update notifications; Summary sends quiet changed-field summaries to authorized '
                 'recipients; Full keeps richer update metadata.'))
        self.offer(
            'notification_auto_update',
            ('off', 'bi-slash-circle', text('notification_update_off', 'Off'),
             text('notification_update_off_desc', 'No notification when a record is edited.')),
            ('summary', 'bi-card-text', text('notification_update_summary', 'Summary'),
             text('notification_update_summary_desc', 'One line naming the record that changed.')),
            ('full', 'bi-card-list', text('notification_update_full', 'Full'),
             text('notification_update_full_desc', 'Every changed field, listed.')),
        )
        self.name_field(
            'notification_auto_delete', text('form_sys_notification_auto_delete', 'Automatic delete notifications'),
            text('help_sys_notification_auto_delete',
                 'Notify authorized recipients about deleted ScopedModel records, excluding the actor by default.'))
        self._explain_mail_switches()

    def _explain_mail_switches(self):
        names = ('notification_email_enabled', 'notification_email_default')
        mail = self.context.mail_status
        if not mail.get('available'):
            reason = str(mail.get('reason') or '')
            off = reason == 'switched_off'
            reason = self.text(f'email_status_{reason}', reason.replace('_', ' ')) if reason and not off else ''
            for name in names:
                # One that is on can be turned off.
                locked = not self.initial[name]
                self.fields[name].disabled = locked
                self.fields[name].help_text = (self.text(
                    'email_requires_verification_tooltip' if off else 'help_sys_notification_email_unavailable',
                    'Disabled until Dlux email delivery is configured.',
                ) if locked else self.text(
                    'help_sys_notification_email_kept_on',
                    'Nothing is sent until email works. Once turned off and saved, it can be turned on again only '
                    'with working email.',
                )) + (f' ({reason})' if reason else '')
        self.lock_without_mail(*names)

    def draw(self):
        text = self.text
        on = self.initial['notifications_enabled']
        return [
            self._heading(text('notification_settings_title', 'Notifications')),
            Row(build_settings_toggle_field(self, 'notifications_enabled', css_class='col-lg-12'), css_class='g-3 mb-3'),
            FinishedHTML(
                "<div class='dlux-dependent-settings dlux-notifications-dependent-settings"
                f"{'' if on else ' is-disabled'}' aria-disabled='{'false' if on else 'true'}' data-notifications-dependent>"),
            Row(
                *(build_settings_toggle_field(self, name, css_class='col-lg-6') for name in (
                    'notification_flash_enabled', 'notification_drawer_enabled', 'notification_badge_enabled',
                    'notification_bridge_enabled', 'notification_email_enabled', 'notification_email_default',
                    'notification_auto_crud_enabled', 'notification_auto_create', 'notification_auto_delete')),
                css_class='g-3 mb-3',
            ),
            # Six options, so the position takes the whole line.
            Row(Div(Field('notification_flash_position'), css_class='col-12'), css_class='g-3 mb-3'),
            Row(Div(Field('notification_flash_style'), css_class='col-12'), css_class='g-3 mb-3'),
            Row(
                Div(Field('notification_flash_size'), css_class='col-12 col-lg-6'),
                Div(Field('notification_flash_text_size'), css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(Div(Field('notification_auto_update'), css_class='col-12'), css_class='g-3 mb-3'),
            Row(
                Div(Field('notification_flash_timeout_ms'), css_class='col-12 col-lg-6'),
                Div(Field('notification_flash_max_visible'), css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            FinishedHTML('</div>'),
        ]

    def pack(self, cleaned):
        notifications = normalize_notification_config(self.instance.notification_config)
        for name, path in NotificationsStep.NOTIFICATION_KEYS.items():
            if name not in cleaned:
                continue
            *parents, key = path
            group = notifications
            for parent in parents:
                group = group[parent]
            # A selector or number left empty takes the default it starts with.
            group[key] = NotificationsStep.base_fields[name].initial if cleaned[name] in (None, '') else cleaned[name]
        return {'notification_config': normalize_notification_config(notifications)}
