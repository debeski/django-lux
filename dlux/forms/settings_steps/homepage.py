"""The Homepage step: where people land after signing in, and the page visitors see."""

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.urls import NoReverseMatch, reverse

from ...system.constants import (
    DEFAULT_HOME_URL,
    DISCOVERY_PROFILE_LANDING,
    MODAL_SIZE_CHOICES,
    PUBLIC_ROOT_META_DESCRIPTION_MAX_LENGTH,
    PUBLIC_ROOT_TITLE_MAX_LENGTH,
)
from ...system.normalizers import normalize_homepage_config
from ...system.old_names import PUBLIC_PAGE_KEYS
from ...themes import get_theme_options
from ...utils import expand_system_config_groups, homepage_settings
from ...widgets import DluxChoiceSelectorWidget
from ..builders import _bind_choice_selector_widget, build_settings_toggle_field
from .base import SettingsStep
from .context import is_new


class HomepageStep(SettingsStep):
    slug = 'homepage'
    title = 'Homepage'

    allow_user_home_url = forms.BooleanField(required=False, initial=False)
    # An address is checked after the page that can be chosen for it.
    home_url_discovered = forms.ChoiceField(
        required=False, choices=(), widget=forms.Select(attrs={'class': 'form-select glass-input'}))
    home_url = forms.CharField(required=False, max_length=255, widget=forms.TextInput(attrs={
        'class': 'form-control glass-input', 'dir': 'ltr', 'placeholder': DEFAULT_HOME_URL}))
    public_root = forms.BooleanField(required=False, initial=False)
    public_root_split_enabled = forms.BooleanField(required=False, initial=False)
    public_root_url_discovered = forms.ChoiceField(
        required=False, choices=(), widget=forms.Select(attrs={'class': 'form-select glass-input'}))
    public_root_url = forms.CharField(required=False, max_length=255, widget=forms.TextInput(attrs={
        'class': 'form-control glass-input', 'dir': 'ltr', 'placeholder': '/'}))
    show_titlebar_on_public = forms.BooleanField(required=False, initial=False)
    public_root_theme = forms.ChoiceField(required=False, widget=forms.HiddenInput())
    public_root_title = forms.CharField(
        required=False, max_length=PUBLIC_ROOT_TITLE_MAX_LENGTH,
        widget=forms.TextInput(attrs={'class': 'form-control glass-input', 'dir': 'auto'}))
    public_root_meta_description = forms.CharField(
        required=False, max_length=PUBLIC_ROOT_META_DESCRIPTION_MAX_LENGTH,
        widget=forms.Textarea(attrs={'class': 'form-control glass-input', 'dir': 'auto', 'rows': 2}))
    public_root_modal_size = forms.ChoiceField(
        required=False, choices=MODAL_SIZE_CHOICES, widget=forms.HiddenInput())

    def read(self, row):
        homepage = homepage_settings(self.context.config) if is_new(row) else normalize_homepage_config(row.homepage_config)
        return {
            'home_url': homepage['default_url'],
            'allow_user_home_url': homepage['allow_user_override'],
            **{name: homepage['public'][key] for name, key in PUBLIC_PAGE_KEYS.items()},
        }

    def set_up(self):
        text, strings = self.text, self.context.strings
        self.name_field(
            'allow_user_home_url', text('profile_allow_user_home_url', 'Allow users to set their landing page'),
            text('help_sys_allow_user_home_url',
                 'Let each user choose their own landing page (from Options) instead of always using the system Home '
                 'URL.'))
        self.name_field(
            'home_url_discovered', text('form_sys_home_url_discovered', 'Select from discovered pages'),
            text('help_sys_home_url_discovered',
                 'Optional: select a discovered page to auto-fill the Home URL, or leave it blank and enter a custom '
                 'URL.'))
        self.name_field(
            'home_url', text('form_sys_home_url', 'Home URL'),
            text('help_sys_home_url',
                 'Choose the main Home URL. It remains the authenticated home destination and login redirect even '
                 'when anonymous public page traffic is split elsewhere.'))
        self.name_field(
            'public_root', text('form_sys_public_root', 'Public Page Access'),
            text('help_sys_public_root',
                 'Allow anonymous (non-logged-in) users to access the public page at the root URL (/). When enabled, '
                 'the system will not force-redirect to login.'))
        self.name_field(
            'public_root_split_enabled',
            text('form_sys_public_root_split_enabled', 'Separate anonymous public page from Home URL'),
            text('help_sys_public_root_split_enabled',
                 'When enabled, anonymous users can be redirected to a separate Public Page URL while authenticated '
                 'users still use the main Home URL.'))
        self.name_field(
            'public_root_url_discovered',
            text('form_sys_public_root_url_discovered', 'Choose anonymous public page from discovered pages'),
            text('help_sys_public_root_url_discovered',
                 'Optional: select a discovered page to auto-fill the anonymous public page destination, or leave it '
                 'blank and enter a custom URL.'))
        self.name_field(
            'public_root_url', text('form_sys_public_root_url', 'Anonymous Public Page URL'),
            text('help_sys_public_root_url',
                 'Optional: when separate public page mode is enabled, anonymous users landing on `/` are redirected '
                 'here instead of the main Home URL.'))
        self.name_field(
            'show_titlebar_on_public', text('form_sys_show_titlebar_on_public', 'Show titlebar on public page'),
            text('help_sys_show_titlebar_on_public',
                 'Show the titlebar to anonymous visitors on the public page. Hidden by default.'))
        self.name_field(
            'public_root_theme', text('form_sys_public_root_theme', 'Public page theme'),
            text('help_sys_public_root_theme',
                 'Theme applied to the public page for anonymous visitors. Leave on the system default to inherit '
                 'the normal theme.'))
        self.name_field(
            'public_root_title', text('form_sys_public_root_title', 'Public page title'),
            text('help_sys_public_root_title',
                 'Optional browser/tab title shown to anonymous visitors on the public page. Leave blank to use the '
                 'system name.'))
        self.name_field(
            'public_root_meta_description',
            text('form_sys_public_root_meta_description', 'Public page meta description'),
            text('help_sys_public_root_meta_description',
                 'Optional meta description tag emitted on the public page for search engines and link previews.'))
        self.name_field(
            'public_root_modal_size', text('form_sys_public_root_modal_size', 'Public modal size'),
            text('help_sys_public_root_modal_size',
                 'Width of the public modal on wide screens. Phones always show it full screen.'))
        self.offer(
            'public_root_modal_size',
            ('compact', 'bi-aspect-ratio', text('modal_size_compact', 'Compact'),
             text('modal_size_compact_desc', 'A narrower dialog for short forms.')),
            ('standard', 'bi-window', text('modal_size_standard', 'Standard'),
             text('modal_size_standard_desc', 'The default extra-large dialog width.')),
            ('wide', 'bi-arrows-angle-expand', text('modal_size_wide', 'Wide'),
             text('modal_size_wide_desc', 'An extra-wide dialog for dense content.')),
        )
        # Like the theme picker, with an empty choice for the theme of the site.
        themes = get_theme_options(strings, (
            self.instance.allowed_themes if self._file_sets('allowed_themes')
            else self.context.config.get('allowed_themes')))
        self.fields['public_root_theme'].choices = (
            ('', text('form_sys_public_root_theme_default', 'Use system default theme')),
            *((theme['slug'], theme['label']) for theme in themes),
        )
        _bind_choice_selector_widget(self.fields['public_root_theme'], DluxChoiceSelectorWidget(
            variant='swatch', attrs={'class': 'dlux-public-page-theme-picker'}, option_meta={
                '': {'icon': 'bi-circle-half'},
                **{theme['slug']: {
                    'preview_class': f"theme-preview dlux-theme-preview dlux-theme-preview--{theme['slug']}",
                } for theme in themes},
            }))
        self._offer_pages()

    def _offer_pages(self):
        from ...discovery import discover_routes_for

        text = self.text
        choices = [('', text('form_sys_home_url_custom', 'Use a custom URL'))]
        about = {'': {'description': text(
            'home_url_custom_desc', 'Keep a custom titlebar home URL instead of a discovered page.')}}
        # A landing page has to open by its address alone.
        for page in discover_routes_for(
            DISCOVERY_PROFILE_LANDING, lang_code=self.context.shown_language, include_system_items=False,
        ):
            name = page.get('url_name')
            try:
                address = reverse(name) if name else ''
            except NoReverseMatch:
                continue
            if not address or address in about:
                continue
            label = str(page.get('label') or page.get('group_label') or name).strip()
            choices.append((address, label))
            about[address] = {
                'description': str(page.get('group_label') or '').strip(),
                'secondary': name,
                'search_text': f'{label} {name} {address}',
            }
        for name in ('home_url', 'public_root_url'):
            field = self.fields[f'{name}_discovered']
            field.choices = choices
            field.widget.option_meta = about
            self.initial[f'{name}_discovered'] = self.initial[name] if self.initial[name] in about else ''

    def draw(self):
        text = self.text
        public, split = self.initial['public_root'], self.initial['public_root_split_enabled']

        def needs_split():
            return self._needs(split, 'col-lg-6 dlux-public-page-split-dependent', data_public_page_split_dependent='true')

        return [
            self._heading(text('root_home_settings_title', 'Home & Public Page Destinations')),
            Row(build_settings_toggle_field(self, 'allow_user_home_url', css_class='col-lg-12'), css_class='g-3 mb-3'),
            Row(
                Div(Field('home_url_discovered'), css_class='col-lg-6'),
                Div(Field('home_url', dir='ltr'), css_class='col-lg-6'),
            ),
            Row(build_settings_toggle_field(self, 'public_root', css_class='col-lg-12'), css_class='g-3 mb-3'),
            Div(
                Row(
                    build_settings_toggle_field(self, 'public_root_split_enabled', css_class='col-lg-12'),
                    css_class='g-3 mb-3',
                ),
                Row(
                    Div(Field('public_root_url_discovered'), **needs_split()),
                    Div(Field('public_root_url', dir='ltr'), **needs_split()),
                ),
                self._heading(text('public_root_identity_settings_title', 'Public Page Identity')),
                Row(
                    build_settings_toggle_field(self, 'show_titlebar_on_public', css_class='col-lg-12'),
                    css_class='g-3 mb-3',
                ),
                Row(Div(Field('public_root_theme'), css_class='col-lg-12'), css_class='g-3 mb-3'),
                Row(
                    Div(Field('public_root_title', dir='auto'), css_class='col-lg-6'),
                    Div(Field('public_root_meta_description', dir='auto'), css_class='col-lg-6'),
                    css_class='g-3 mb-3',
                ),
                Row(Div(Field('public_root_modal_size'), css_class='col'), css_class='g-3 mb-3'),
                **self._needs(public, 'dlux-public-page-dependent', data_public_page_dependent='true'),
            ),
        ]

    def _page_address(self, name, of_the_project, otherwise):
        """What was typed, else the page that was chosen, else what the project names."""
        chosen = f'{name}_discovered'
        value = str(self.cleaned_data.get(name) or self.cleaned_data.get(chosen) or '').strip()
        if not value and not {self.add_prefix(name), self.add_prefix(chosen)} & set(self.data):
            value = self.initial[name]
        return value or of_the_project or otherwise

    def clean_home_url(self):
        return self._page_address('home_url', self._homepage_of_the_project()['default_url'], DEFAULT_HOME_URL)

    def clean_public_root_url(self):
        return self._page_address(
            'public_root_url', self._homepage_of_the_project()['public']['url'],
            self.cleaned_data.get('home_url') or DEFAULT_HOME_URL)

    def _homepage_of_the_project(self):
        return homepage_settings(expand_system_config_groups(self.context.project))

    def clean_public_root_theme(self):
        # Nothing is chosen while the stored theme is not on offer any more; it stays until another one is.
        return self.posted_or_stored('public_root_theme')

    def pack(self, cleaned):
        homepage = normalize_homepage_config({
            'default_url': cleaned.get('home_url'),
            'allow_user_override': bool(cleaned.get('allow_user_home_url')),
            'public': {key: cleaned.get(name) for name, key in PUBLIC_PAGE_KEYS.items()},
        })
        return {
            'homepage_config': homepage,
            # The older, opposite switch of the public page.
            'titlebar_config': {'hide_on_public_unauthenticated_index': not homepage['public']['show_titlebar']},
        }
