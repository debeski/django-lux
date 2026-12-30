"""Compatibility surfaces downstream projects depend on.

The v1.8.0 reorganisation moved most of the package. Everything a project can
reference from outside — a template path, a static path, an import — is pinned
here, so a later cleanup cannot quietly delete a shim that something still uses.

Each entry corresponds to a `docs/deprecation-countdown.md` record. When a shim
is finally removed, delete its assertion here in the same commit.
"""
from dlux.tests.harness import setup_test_environment

setup_test_environment()

import json
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.template import Context, Template
from django.template import TemplateDoesNotExist
from django.template.loader import get_template, render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils.module_loading import import_string

from dlux.context_processors import dlux_context
from dlux.tests.test_options_registry import _TEMPLATES as OPTIONS_CARD_TEMPLATES

PACKAGE = pathlib.Path(__file__).resolve().parents[1]

# Old path -> new path. Kept working by a shim; both must resolve.
TEMPLATE_SHIMS = {
    'dlux/includes/messages.html': 'dlux/notifications/messages.html',
}

STATIC_SHIMS = {
    'dlux/main/css/main.css': 'dlux/base/css/main.css',
    'dlux/main/css/buttons.css': 'dlux/base/css/buttons.css',
    'dlux/main/css/index_cards.css': 'dlux/base/css/index_cards.css',
}

# Templates the six active projects include or extend directly (audited 2026-08-10).
PROJECT_TEMPLATES = [
    'dlux/base.html',
    'dlux/form_base.html',
    'dlux/list_base.html',
    'dlux/forms/assets_head.html',
    'dlux/forms/assets_scripts.html',
    'dlux/helpers/dynamic_modal_form.html',
]

# The project extension namespace: dlux renders these if a project supplies them.
EXTENSION_HOOKS = [
    'dlux/includes/custom_head.html',
    'dlux/includes/custom_scripts.html',
    'dlux/includes/custom_footer.html',
]


class TemplateCompatTests(SimpleTestCase):
    def test_templates_projects_reference_directly_still_resolve(self):
        missing = []
        for name in PROJECT_TEMPLATES:
            try:
                get_template(name)
            except TemplateDoesNotExist:
                missing.append(name)

        self.assertEqual(
            missing, [],
            f'Template(s) removed that active projects include by path: {missing}. '
            'Leave a shim at the old path and record it in docs/deprecation-countdown.md.',
        )

    def test_shimmed_template_paths_resolve_and_match_their_target(self):
        for old, new in TEMPLATE_SHIMS.items():
            with self.subTest(shim=old):
                get_template(old)
                get_template(new)
                self.assertEqual(
                    render_to_string(old, {}).strip(),
                    render_to_string(new, {}).strip(),
                    f'{old} no longer renders the same as {new}.',
                )

    def test_extension_hook_paths_are_unchanged(self):
        """These are project-supplied; dlux must keep looking for these names."""
        base = (PACKAGE / 'templates' / 'dlux' / 'base.html').read_text(encoding='utf-8')
        footer = (PACKAGE / 'templates' / 'dlux' / 'system' / 'footer.html').read_text(encoding='utf-8')
        combined = base + footer
        for hook in EXTENSION_HOOKS:
            with self.subTest(hook=hook):
                self.assertIn(hook, combined)


class FormBaseTemplateTests(SimpleTestCase):
    def _context(self):
        request = RequestFactory().get('/form/')
        request.user = AnonymousUser()
        request.session = {}
        request.resolver_match = SimpleNamespace(url_name='form')
        with patch('dlux.context_processors.is_scope_enabled', return_value=False):
            return {'request': request, **dlux_context(request)}

    def test_form_base_renders_an_opt_in_footer_after_form_content(self):
        html = Template(
            "{% extends 'dlux/form_base.html' %}"
            "{% block form_content %}<form id=\"example-form\">Fields</form>{% endblock %}"
            "{% block form_footer %}<footer class=\"dlux-form-footer\">"
            "<button type=\"submit\" form=\"example-form\">Save</button>"
            "</footer>{% endblock %}"
        ).render(Context(self._context()))

        self.assertLess(html.index('id="example-form"'), html.index('dlux-form-footer'))
        self.assertIn('form="example-form"', html)
        self.assertIn('class="dlux-form-page"', html)

    def test_form_base_footer_has_no_default_output(self):
        html = Template(
            "{% extends 'dlux/form_base.html' %}"
            "{% block form_content %}<form id=\"example-form\">Fields</form>{% endblock %}"
        ).render(Context(self._context()))

        self.assertNotIn('dlux-form-footer', html)

    def test_form_footer_sticks_inside_a_page_local_scroll_boundary(self):
        styles = (PACKAGE / 'static' / 'dlux' / 'forms' / 'css' / 'form_actions.css').read_text(encoding='utf-8')

        self.assertIn('@media (min-width: 768px)', styles)
        self.assertIn('.dlux-form-page {', styles)
        self.assertIn('contain: layout;', styles)
        self.assertIn('position: sticky;', styles)
        self.assertIn('bottom: -1.5rem;', styles)
        self.assertIn('body:has(.dlux-footer) .dlux-form-footer', styles)
        self.assertIn('bottom: calc(1.35rem - 1.5rem);', styles)
        self.assertNotIn('padding-block-end: 8rem;', styles)
        self.assertNotIn('transform: translateY(1.5rem);', styles)


class StaticCompatTests(SimpleTestCase):
    def test_the_control_card_styles_stay_for_project_pages(self):
        css = (PACKAGE / 'static' / 'dlux' / 'panel' / 'css' / 'main.css').read_text(encoding='utf-8')
        self.assertIn('.dlux-control-card', css)

    def test_shimmed_static_paths_exist_and_point_at_the_new_file(self):
        for old, new in STATIC_SHIMS.items():
            with self.subTest(shim=old):
                old_path = PACKAGE / 'static' / old
                new_path = PACKAGE / 'static' / new
                self.assertTrue(old_path.exists(), f'{old} shim is gone; projects link it.')
                self.assertTrue(new_path.exists(), f'{new} (shim target) is missing.')
                self.assertIn(
                    pathlib.Path(new).name, old_path.read_text(encoding='utf-8'),
                    f'{old} no longer imports {new}.',
                )


class EmbeddedStringsBlockTests(SimpleTestCase):
    """Some project scripts parse ``#dlux-strings-data``; base_head.js keeps an
    element by that id that serialises ``window.DLUX_STRINGS`` until 1.26.0."""

    def test_base_head_keeps_the_legacy_strings_element(self):
        source = (PACKAGE / 'static' / 'dlux' / 'base' / 'js' / 'base_head.js').read_text(encoding='utf-8')
        self.assertIn("legacyStrings.id = 'dlux-strings-data'", source)
        self.assertIn('JSON.stringify(window.DLUX_STRINGS', source)


class ImportCompatTests(SimpleTestCase):
    def test_the_archive_file_names_were_removed_in_1_10(self):
        """`build_archive_file_field` and `_build_archive_file_widget` are gone; the framework names remain."""
        from dlux import forms

        self.assertFalse(hasattr(forms, 'build_archive_file_field'))
        self.assertFalse(hasattr(forms, '_build_archive_file_widget'))
        self.assertNotIn('build_archive_file_field', forms.__all__)
        self.assertTrue(callable(forms.build_file_field))

    def test_the_old_archive_file_translation_keys_no_longer_apply(self):
        from unittest import mock

        from dlux.widgets import DluxFileInput

        with mock.patch(
            'dlux.translations.get_strings',
            return_value={'archive_file_empty_title': 'Legacy title', 'file_field_upload_action': 'Pick'},
        ):
            context = DluxFileInput().get_context('f', None, {'id': 'id_f'})

        self.assertEqual(context['widget']['empty_title'], 'No file selected')
        self.assertEqual(context['widget']['upload_action'], 'Pick')

    def test_the_archive_file_input_class_no_longer_selects_the_file_template(self):
        from django import forms as django_forms
        from django.template.loader import render_to_string

        class LegacyForm(django_forms.Form):
            doc = django_forms.FileField(
                widget=django_forms.ClearableFileInput(attrs={'class': 'archive-file-input'}),
            )

        html = render_to_string('dlux/forms/crispy_file_field.html', {'field': LegacyForm()['doc']})

        # Without the shim the widget takes the ordinary `form-control` branch.
        self.assertIn('form-control', html)

    def test_relocated_archive_helpers_are_still_importable_from_reports(self):
        """dlux.backup used to get these from dlux.reports; both paths must work."""
        import dlux.reports as reports
        import dlux.utils.archive as archive
        import dlux.utils.common as common

        for name in ('_CursorlessJSONSerializer', '_model_natural_key_fields',
                     '_safe_archive_segment', 'stream_model_into_zip'):
            with self.subTest(name=name):
                self.assertIs(getattr(reports, name), getattr(archive, name))

        from dlux.reports.queries import _iter_queryset_by_pk

        self.assertIs(_iter_queryset_by_pk, common._iter_queryset_by_pk)

    def test_reports_wrappers_keep_the_config_driven_label_default(self):
        """The utils versions default to no resolver; the reports ones must not."""
        import inspect

        from dlux.reports.archive import backup_record_folder, build_relation_schema

        for func in (backup_record_folder, build_relation_schema):
            with self.subTest(func=func.__name__):
                source = inspect.getsource(func)
                self.assertIn(
                    '_backup_label_field', source,
                    f'{func.__name__} stopped applying the reports label resolver — '
                    'record folders would silently change name.',
                )


class CeleryEraNamesRemovedTests(SimpleTestCase):
    """Removed in 1.18.0 (deprecation countdown, "Celery for project tasks")."""

    def test_the_backup_availability_aliases_are_gone(self):
        from dlux import backup, reports

        self.assertFalse(hasattr(backup, "system_backup_celery_available"))
        self.assertFalse(hasattr(reports, "report_backup_celery_available"))
        self.assertTrue(callable(backup.system_backup_worker_available))
        self.assertTrue(callable(reports.report_backup_worker_available))

    def test_dlux_tasks_module_is_gone_and_task_names_stay(self):
        from dlux import jobs

        self.assertFalse((PACKAGE / "tasks.py").exists())
        self.assertEqual(jobs.build_system_backup.name, "dlux.tasks.build_system_backup")
        self.assertEqual(jobs.ocr_file.name, "dlux.tasks.ocr_file")

    def test_dlux_settings_defines_no_celery_beat_schedule(self):
        from dlux.utils.settings import dlux_settings

        scope = {}
        dlux_settings(scope)
        self.assertNotIn("CELERY_BEAT_SCHEDULE", scope)
        project_beat = {"fleet-prune": {"task": "fleet.prune", "schedule": 86400}}
        scope = {"CELERY_BEAT_SCHEDULE": project_beat}
        dlux_settings(scope)
        self.assertIs(scope["CELERY_BEAT_SCHEDULE"], project_beat)


class OldSettingNamesTests(SimpleTestCase):
    """Accepted until 1.26.0 (deprecation countdown); how they are read is in test_old_names."""

    def test_the_names_of_the_background_switches_are_read(self):
        from dlux.reports.config import report_backups_run_in_background
        from dlux.utils import normalize_backup_config

        self.assertFalse(normalize_backup_config({'use_celery': False})['run_in_background'])
        with override_settings(DLUX_CONFIG={'reports': {'backup_use_celery': False}}):
            self.assertFalse(report_backups_run_in_background())


class OneRemovalReleaseTests(SimpleTestCase):
    """Everything with a removal date goes in one release, so a project plans for it once."""

    def test_the_countdown_and_the_shims_name_it(self):
        from dlux.system.old_names import REMOVED_IN

        countdown = (PACKAGE.parent / 'docs' / 'deprecation-countdown.md').read_text(encoding='utf-8')
        active = countdown.split('\n## Active\n')[1].split('\n## Removed in ')[0]
        named = re.findall(r'(?:remov\w*\s+in|removal\s+in|target|until)\s+(v?\d[\d.]*\d|the next)', active)
        self.assertEqual(set(named), {REMOVED_IN})
        shims = [PACKAGE / 'static' / old for old in STATIC_SHIMS] + [PACKAGE / 'templates' / old for old in TEMPLATE_SHIMS]
        for shim in shims:
            with self.subTest(shim.name):
                self.assertIn(f'removed in {REMOVED_IN}', shim.read_text(encoding='utf-8'))


class OnDemandAssetCompatTests(SimpleTestCase):
    """Shims for assets that stopped loading on every page (docs/deprecation-countdown.md:
    `pdfjsLib` before PDF.js loads, `destroy()` on a PDF.js document, `dlux/tutorial/main.html`)."""

    def test_pdfjslib_stand_in_is_set_up_by_the_pdf_assets(self):
        assets = (PACKAGE / 'templates' / 'dlux/pdf/assets.html').read_text(encoding='utf-8')
        self.assertIn('dlux/pdf/js/pdfjs.js', assets)
        shim = (PACKAGE / 'static' / 'dlux/pdf/js/pdfjs.js').read_text(encoding='utf-8')
        # Project scripts call window.pdfjsLib.getDocument({data}).promise
        self.assertIn('if (!window.pdfjsLib) {', shim)
        self.assertIn('getDocument: function (source)', shim)
        self.assertIn('promise: promise', shim)
        self.assertIn('GlobalWorkerOptions', shim)
        # paper.js then calls pdf.destroy(), which PDF.js 6 no longer has.
        self.assertIn("if (typeof pdf.destroy !== 'function') pdf.destroy = function () { return task.destroy(); };", shim)

    def test_tutorial_template_still_resolves_and_renders_nothing(self):
        html = render_to_string('dlux/tutorial/main.html', {'request': SimpleNamespace(csp_nonce='n')})
        self.assertEqual(html.strip(), '')

    def test_locked_toggle_dimming_still_loads_on_every_page(self):
        # Project forms render server-locked build_settings_toggle_field() cards.
        toggle_css = (PACKAGE / 'static' / 'dlux/helpers/toggle/css/main.css').read_text(encoding='utf-8')
        self.assertIn('.dlux-dependent-settings.is-disabled,', toggle_css)
        base = (PACKAGE / 'templates' / 'dlux/base.html').read_text(encoding='utf-8')
        self.assertIn('dlux/helpers/toggle/css/main.css', base)

    def test_settings_globals_still_load_with_settings_markup(self):
        from dlux.lazy_assets import ASSET_BUNDLES
        settings = ASSET_BUNDLES['settings']
        for path in ('dlux/setup/js/dom.js', 'dlux/helpers/inspector/js/main.js', 'dlux/helpers/icon_picker/js/main.js'):
            with self.subTest(path=path):
                self.assertIn(path, settings['js'])
        for selector in ('form.dlux-system-setup-form', '[data-dlux-icon-picker]', '[data-dlux-assets~="settings"]'):
            with self.subTest(selector=selector):
                self.assertIn(selector, settings['selector'])


class SingletonCacheKeyTests(TestCase):
    """Projects invalidate the cached System Settings row with
    ``cache.delete("SystemSettings")``, in migrations after a raw update and in
    their tests. The key must stay the class name."""

    def test_deleting_the_class_name_key_invalidates_the_row(self):
        from django.core.cache import cache
        from dlux.models import SystemSettings

        row = SystemSettings.load()
        row.home_url = "/before/"
        row.save()
        SystemSettings.objects.filter(pk=1).update(home_url="/migrated/")
        cache.delete("SystemSettings")
        self.assertEqual(SystemSettings.load().home_url, "/migrated/")


class SwitchedPagesTests(TestCase):
    """Projects set ``sidebar_exclude`` to an object whose truth follows a setting of theirs."""

    def setUp(self):
        from django.core.cache import cache
        from django.urls import resolve
        from dlux.models import SystemSettings

        cache.clear()
        self.addCleanup(cache.clear)
        SystemSettings.load().save()
        hidden = self.hidden = []

        class Switch:
            def __bool__(self):
                return bool(hidden)

        view = resolve('/sys/users/').func
        patched = patch.object(getattr(view, 'view_class', view), 'sidebar_exclude', Switch(), create=True)
        patched.start()
        self.addCleanup(patched.stop)

    def listed(self):
        from dlux.discovery import discover_sidebar_catalog
        return any(item['url_name'] == 'manage_users' for item in discover_sidebar_catalog(include_system_items=True))

    def test_a_saved_project_setting_reaches_the_list_of_pages_at_once(self):
        from dlux.options import write_app_system_config

        for hidden in (False, True, False):
            self.hidden[:] = [1] if hidden else []
            write_app_system_config('shop', {'cars': not hidden})
            self.assertEqual(self.listed(), not hidden)

    def test_the_public_function_clears_the_list_of_pages(self):
        from dlux.discovery import bump_sidebar_cache_version

        for hidden in (False, True, False):
            self.hidden[:] = [1] if hidden else []
            bump_sidebar_cache_version()
            self.assertEqual(self.listed(), not hidden)


class UserPagesCompatTests(TestCase):
    """What projects use of Options, the profile and the pages beside them.

    Some draw their own bottom bar and link these names, one posts its own password
    form to the profile address, and several put cards on Options."""

    ROUTES = {
        'user_profile': '/accounts/profile/',
        'options_view': '/sys/options/',
        'manage_users': '/sys/users/',
        'user_activity_log': '/sys/logs/',
        'reports_overview': '/sys/reports/',
    }

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache
        from dlux.models import SystemSettings

        cache.clear()
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        self.row = row
        self.user = get_user_model().objects.create_user('sara', 'sara@example.com', 'old-Pass-9137')
        self.client.force_login(self.user)

    def _set_options_style(self, style):
        from django.core.cache import cache

        self.row.layout_config = {**(self.row.layout_config or {}), 'options_style': style}
        self.row.options_style_rev = 1
        self.row.save()
        cache.clear()
        self.client.force_login(self.user)

    def test_the_pages_keep_their_names_and_addresses(self):
        for name, path in self.ROUTES.items():
            with self.subTest(name):
                self.assertEqual(reverse(name), path)

    def test_the_profile_answers_at_its_own_address(self):
        page = self.client.get('/accounts/profile/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="mainContent"')

    def test_the_only_current_page_with_an_icon_is_the_projects_own(self):
        # A project counts this text on the profile page to find its own bar's open entry.
        page = self.client.get('/accounts/profile/').content.decode()
        self.assertEqual(page.count('aria-current="page"><i class="bi'), 0)

    def test_the_profile_address_takes_the_password_form(self):
        answer = self.client.post('/accounts/profile/', {
            'old_password': 'old-Pass-9137',
            'new_password1': 'new-Pass-5528',
            'new_password2': 'new-Pass-5528',
        })
        self.assertEqual(answer.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('new-Pass-5528'))

    def test_a_forced_password_change_leaves_the_profile_open(self):
        profile = self.user.profile
        profile.preferences = {**(profile.preferences or {}), 'force_password_change': True}
        profile.save(update_fields=['preferences'])
        self.assertRedirects(
            self.client.get('/sys/options/'), '/accounts/profile/?force_password_change=1', fetch_redirect_response=False)
        self.assertEqual(self.client.get('/accounts/profile/?force_password_change=1').status_code, 200)

    @override_settings(TEMPLATES=OPTIONS_CARD_TEMPLATES)
    def test_a_projects_card_is_in_the_first_answer_in_every_style(self):
        from dlux import options

        options.clear_registry()
        self.addCleanup(options.clear_registry)
        options.register_card(
            id='shop.layout', title='Layout', template_name='options_test_card.html',
            context_builder=lambda request: {'greeting': 'CARD-BODY'})
        for style in ('cards', 'tabs', 'compact'):
            self._set_options_style(style)
            with self.subTest(style):
                page = self.client.get('/sys/options/')
                self.assertContains(page, 'data-options-card="shop.layout"', count=1)
                self.assertContains(page, 'CARD-BODY', count=1)

    def test_scripts_hear_when_options_is_ready(self):
        script = (PACKAGE / 'static/dlux/system/js/options.js').read_text(encoding='utf-8')
        self.assertIn("'dlux:options-ready'", script)
        self.assertIn('dlux-option-', script)

    def test_the_page_keeps_the_hooks_projects_style_and_point_at(self):
        page = self.client.get('/sys/options/').content.decode()
        for hook in ('id="sidebarToggle"', 'id="sidebar"', 'id="mainContent"', 'data-titlebar-height'):
            with self.subTest(hook):
                self.assertEqual(page.count(hook), 1)
        self.assertRegex(page, r'class="titlebar[ "]')

    def test_the_sidebar_is_drawn_from_the_keys_a_project_filters(self):
        # A project wraps dlux_context and takes switched-off modules out of these.
        request = RequestFactory().get('/')
        request.user = self.user
        request.session = {}
        context = dlux_context(request)
        for key in ('sidebar_entries', 'sidebar_tree_state', 'sidebar_auto_items', 'sidebar_extra_groups'):
            with self.subTest(key):
                self.assertIn(key, context)
        for key in ('entries', 'auto_items', 'extra_groups'):
            with self.subTest(f'sidebar.{key}'):
                self.assertIn(key, context['sidebar'])


class SettingsWindowCompatTests(TestCase):
    """Projects put a subclass of the modal view on DjangoLux's own address, and load
    the settings helpers on every page."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache
        from dlux.models import SystemSettings

        cache.clear()
        self.row = SystemSettings.load()
        self.row.is_configured = True
        self.row.save()
        self.root = get_user_model().objects.create_superuser('root', 'root@example.com', 'pw-12345-x')

    def test_the_settings_windows_keep_their_addresses(self):
        self.assertEqual(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]), '/sys/modals/manager/dlux/SystemSettings/1/')
        self.assertEqual(
            reverse('dlux_app_settings_modal', args=['shop.settings']), '/sys/options/app-settings/shop.settings/')
        self.assertEqual(
            reverse('dlux_app_settings_group_modal', args=['shop']), '/sys/options/app-settings-group/shop/')

    def test_a_projects_subclass_draws_and_saves_one_step(self):
        from dlux.models import SystemSettings
        from dlux.system.constants import SETUP_STEP_TABLES
        from dlux.views import DynamicModalManagerView

        seen = []

        class ProjectView(DynamicModalManagerView):
            def get(self, request, *args, **kwargs):
                seen.append('get')
                return super().get(request, *args, **kwargs)

            def post(self, request, *args, **kwargs):
                seen.append('post')
                return super().post(request, *args, **kwargs)

        view = ProjectView.as_view()
        address = f'/sys/modals/manager/dlux/SystemSettings/1/?step={SETUP_STEP_TABLES}'
        answers = []
        for request in (RequestFactory().get(address), RequestFactory().post(address, {'zebra_striping': 'on'})):
            request.user = self.root
            request.session = {}
            request.resolver_match = None
            answers.append(view(request, app_label='dlux', model_name='SystemSettings', pk='1'))
        window, saved = (json.loads(answer.content) for answer in answers)
        self.assertEqual(seen, ['get', 'post'])
        self.assertRegex(window['html'], r'''data-dlux-settings-toggle-field=['"]zebra_striping['"]''')
        self.assertTrue(saved.get('success'), saved)
        self.assertTrue(SystemSettings.objects.get(pk=1).layout_config['zebra_striping'])

    def test_the_settings_helpers_load_alone(self):
        script = (PACKAGE / 'static/dlux/setup/js/dom.js').read_text(encoding='utf-8')
        self.assertIn('DluxSetupDom = ', script)
        for name in ('dependentReason', 'setDependentFieldEnabled'):
            with self.subTest(name):
                self.assertRegex(script, rf'(?m)^\s+{name},$')

    def test_the_names_projects_import_stay(self):
        # Not promised anywhere, but projects' pages and tests import them.
        for path in (
            'dlux.forms.SystemSettingsForm',
            'dlux.forms._bind_choice_selector_widget',
            'dlux.views.twofa._verify_totp_code',
            'dlux.discovery.routes._discover_routes_uncached',
            'dlux.discovery.routes._profile_allows',
            'dlux.options._REGISTRY',
            'dlux.options._SETTINGS_REGISTRY',
            'dlux.options.app_settings_form_prefix',
            'dlux.options.get_visible_cards',
            'dlux.options.get_visible_app_settings_tiles',
        ):
            with self.subTest(path):
                import_string(path)


class ArchiveFormClassNamesTests(SimpleTestCase):
    """The `archive-*` form class names are gone; the `dlux-*` ones carry the styles
    (docs/deprecation-countdown.md#archive-form-class-names)."""

    GONE = ('archive-form-', 'archive-document-form', 'archive-checkbox-field')

    def test_nothing_in_the_package_names_them(self):
        for folder in ('static/dlux', 'templates'):
            for path in sorted((PACKAGE / folder).rglob('*')):
                if path.suffix not in ('.css', '.js', '.html'):
                    continue
                text = path.read_text(encoding='utf-8')
                for name in self.GONE:
                    with self.subTest(file=path.name, name=name):
                        self.assertNotIn(name, text)

    def test_the_dlux_names_are_styled(self):
        css = ''.join(path.read_text(encoding='utf-8') for path in (PACKAGE / 'static' / 'dlux' / 'forms' / 'css').glob('*.css'))
        for name in ('.dlux-form-cards', '.dlux-form-card', '.dlux-form-card-icon', '.dlux-document-form', '.dlux-checkbox-field'):
            with self.subTest(name):
                self.assertRegex(css, re.escape(name) + r'[ ,:{]')
