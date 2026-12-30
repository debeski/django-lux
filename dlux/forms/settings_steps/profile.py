"""The Profile Page step: one editor that writes ``profile_config``, without the landing page switch of Homepage."""

from crispy_forms.layout import Field
from django import forms
from django.template.loader import render_to_string

from ...system.normalizers import normalize_profile_config
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from .base import SettingsStep, json_object


class ProfileStep(SettingsStep):
    slug = 'profile'
    title = 'Profile Page'

    profile_config = forms.CharField(widget=forms.HiddenInput(), required=False)

    def read(self, row):
        return {'profile_config': _json_dump(
            normalize_profile_config(self.context.stored(row, 'profile_config', 'profile')), ensure_ascii=False)}

    def set_up(self):
        self.name_field('profile_config', self.text('form_sys_profile', 'Profile Page Configuration'))

    def draw(self):
        text = self.text
        return [
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('profile_settings_title', 'Profile Page & Onboarding')}</h6>"),
            FinishedHTML(render_to_string('dlux/setup/profile_builder.html', {
                'profile_config_json': self.initial['profile_config'],
                'page_toggles': [
                    {
                        'key': 'show_completion_widget',
                        'label': text('profile_show_completion', 'Show profile completion widget'),
                        'help': text(
                            'profile_show_completion_help',
                            'A progress meter on the profile page prompting the user to finish setting up their account.'),
                    },
                    {
                        'key': 'show_session_device_cards',
                        'label': text('profile_show_devices', 'Show the list of browsers'),
                        'help': text(
                            'profile_show_devices_help',
                            'Lets people see where they are signed in and sign other browsers out. Linked devices are always shown.'),
                    },
                    {
                        'key': 'show_activity_feed',
                        'label': text('profile_show_activity', 'Show activity feed'),
                        'help': text(
                            'profile_show_activity_help',
                            "A reverse-chronological list of the user's own recent actions on their Overview."),
                    },
                ],
                'nudge_options': [
                    {'key': 'off', 'label': text('nudge_off', 'Off')},
                    {'key': 'subtle', 'label': text('nudge_subtle', 'Subtle')},
                    {'key': 'persistent', 'label': text('nudge_persistent', 'Persistent')},
                ],
                'onboarding_toggles': [
                    {'key': 'theme', 'label': text('options_theme', 'Theme')},
                    {'key': 'language', 'label': text('options_language', 'Language')},
                    {'key': 'fonts', 'label': text('options_font', 'Font')},
                ],
                'nudges_help': text(
                    'profile_security_nudges_help',
                    'Whether the Overview tells people what is missing for the safety of their account, such as two-factor authentication. Off hides it.'),
                'DLUX_STRINGS': self.context.strings,
            })),
            Field('profile_config'),
        ]

    def clean_profile_config(self):
        return normalize_profile_config(json_object(self.cleaned_data.get('profile_config')))

    def pack(self, cleaned):
        profile = dict(cleaned.get('profile_config') or {})
        profile.pop('allow_user_home_url', None)
        return {'profile_config': profile}
