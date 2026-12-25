"""The generated CSP is nonce-only, and older projects have to follow.

New projects send ``script-src 'self' 'nonce-…'``. An older project keeps its own
settings, so system check ``dlux.W201`` is an error while its policy still allows
``'unsafe-inline'`` or ``'unsafe-eval'``.
"""
import re
from io import StringIO

from django.core import checks
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.test import SimpleTestCase, TestCase, override_settings

from dlux.scaffold._shared import TEMPLATES_ROOT
from dlux.security_checks import check_script_src_nonce_only

# csp.constants values; django-csp is a project dependency, not one of DjangoLux's.
SELF = "'self'"
UNSAFE_INLINE = "'unsafe-inline'"
UNSAFE_EVAL = "'unsafe-eval'"
NONCE = type("Nonce", (), {"__repr__": lambda self: "csp.constants.NONCE"})()


def policy(**directives):
    return {"DIRECTIVES": {"default-src": [SELF], **directives}}


class ScriptSrcCheckTests(SimpleTestCase):
    def ids(self):
        return [message.id for message in check_script_src_nonce_only()]

    @override_settings(CONTENT_SECURITY_POLICY=policy(**{"script-src": [SELF, UNSAFE_INLINE, UNSAFE_EVAL]}))
    def test_the_old_generated_policy_is_an_error(self):
        [error] = check_script_src_nonce_only()
        self.assertEqual(error.id, "dlux.W201")
        self.assertIsInstance(error, checks.Error)
        self.assertIn('CONTENT_SECURITY_POLICY["DIRECTIVES"]["script-src"]', error.msg)
        self.assertIn("'unsafe-inline', 'unsafe-eval'", error.msg)
        self.assertIn("[SELF, NONCE]", error.hint)
        self.assertIn('SILENCED_SYSTEM_CHECKS = ["dlux.W201"]', error.hint)

    @override_settings(CONTENT_SECURITY_POLICY=policy(**{"script-src": [SELF, NONCE]}))
    def test_a_nonce_only_policy_passes(self):
        self.assertEqual(self.ids(), [])

    @override_settings(CONTENT_SECURITY_POLICY=policy(**{"script-src": f"{SELF} {UNSAFE_EVAL}"}))
    def test_a_string_value_is_read_too(self):
        [error] = check_script_src_nonce_only()
        self.assertIn("'unsafe-eval'", error.msg)
        self.assertNotIn("'unsafe-inline'", error.msg)

    @override_settings(CONTENT_SECURITY_POLICY={"DIRECTIVES": {"default-src": [SELF, UNSAFE_INLINE]}})
    def test_default_src_counts_when_script_src_is_missing(self):
        [error] = check_script_src_nonce_only()
        self.assertIn('["default-src"]', error.msg)

    @override_settings(CONTENT_SECURITY_POLICY=None, CSP_SCRIPT_SRC=(SELF, UNSAFE_INLINE))
    def test_django_csp_3_settings_are_read(self):
        [error] = check_script_src_nonce_only()
        self.assertIn("CSP_SCRIPT_SRC", error.msg)

    def test_no_policy_no_error(self):
        self.assertEqual(self.ids(), [])

    @override_settings(CONTENT_SECURITY_POLICY=policy(**{"script-src": [SELF, UNSAFE_INLINE]}))
    def test_runs_with_the_security_checks(self):
        ids = [message.id for message in checks.run_checks(tags=[checks.Tags.security])]
        self.assertIn("dlux.W201", ids)


@override_settings(CONTENT_SECURITY_POLICY=policy(**{"script-src": [SELF, UNSAFE_INLINE]}))
class ManagementCommandTests(TestCase):
    def test_a_weak_policy_stops_the_command(self):
        with self.assertRaisesMessage(SystemCheckError, "dlux.W201"):
            call_command("check", stdout=StringIO(), stderr=StringIO())

    @override_settings(SILENCED_SYSTEM_CHECKS=["dlux.W201"])
    def test_silencing_the_id_lets_it_run(self):
        out = StringIO()
        call_command("check", stdout=out, stderr=out)
        self.assertNotIn("unsafe-inline", out.getvalue())


class GeneratedPolicyTests(SimpleTestCase):
    def setUp(self):
        self.settings_source = (TEMPLATES_ROOT / "project" / "package" / "settings.py.tmpl").read_text(
            encoding="utf-8"
        )

    def test_script_src_is_self_and_nonce(self):
        script_src = re.search(r'^\s*"script-src": (\[.*\]),$', self.settings_source, re.MULTILINE)
        self.assertIsNotNone(script_src)
        self.assertEqual(script_src.group(1), "[SELF, NONCE]")
        self.assertIn("from csp.constants import NONCE, NONE, SELF\n", self.settings_source)
        self.assertNotIn("UNSAFE_EVAL", self.settings_source)

    def test_style_src_allows_no_inline_style(self):
        style_src = re.search(r'^\s*"style-src": (\[.*\]),$', self.settings_source, re.MULTILINE)
        self.assertIsNotNone(style_src)
        self.assertEqual(style_src.group(1), "[SELF]")
        self.assertNotIn("UNSAFE_INLINE", self.settings_source)

    def test_the_generated_policy_passes_the_check(self):
        block = re.search(r'"DIRECTIVES": \{\n(.*?)\n    \}', self.settings_source, re.S).group(1)
        script_src = [line for line in block.splitlines() if '"script-src"' in line][0]
        constants = {"SELF": SELF, "NONCE": NONCE, "UNSAFE_INLINE": UNSAFE_INLINE, "UNSAFE_EVAL": UNSAFE_EVAL}
        sources = [constants[name] for name in re.findall(r"[A-Z_]+", script_src.split(":", 1)[1])]
        with override_settings(CONTENT_SECURITY_POLICY=policy(**{"script-src": sources})):
            self.assertEqual(check_script_src_nonce_only(), [])
