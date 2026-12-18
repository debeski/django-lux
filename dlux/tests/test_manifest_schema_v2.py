"""Release manifest schema 2.

Schema 1 published a *conclusion* (`inline_safe`), which freezes the policy in
force on release day into an artifact that outlives it, and split the reasoning
across two fields whose values came from different axes. Schema 2 states facts —
what the migrations do, what the deployment must already provide — and lets the
updater decide admission.

The tests that matter here are the refusals. A manifest is read by updaters older
than itself, so every unknown value has to fail closed; an updater that ignores a
constraint it cannot evaluate is worse than one that refuses the release.
"""
import copy

from django.test import SimpleTestCase

from dlux.updater.manifest import (
    KNOWN_REQUIREMENT_KEYS,
    MIGRATION_EFFECTS,
    SAFE_INLINE_EFFECTS,
    UpdaterError,
    validate_release_manifest,
)

V2 = {
    'schema_version': 2,
    'version': '1.8.0',
    'display': {
        'summary': 'ScanLink distribution moves into DjangoLux.',
        'highlights': ['ScanLink is off until switched on.'],
        'release_url': 'https://github.com/debeski/django-lux/releases/tag/v1.8.0',
    },
    'requires': {
        'updater_schema': '>=1',
        'baked_image': '>=1.7.0',
        'services': {'composer': '>=1.3.8'},
    },
    'migrations': {'effect': 'additive', 'rollback_compatible': True, 'downtime': 'none'},
    'install': {'inline': 'allowed'},
    'rollback': {'supported': True},
}


def _manifest(**overrides):
    manifest = copy.deepcopy(V2)
    for dotted, value in overrides.items():
        section, _, key = dotted.partition('__')
        if key:
            manifest[section][key] = value
        else:
            manifest[section] = value
    return manifest


class NormalisationTests(SimpleTestCase):
    def test_a_v2_manifest_normalises_onto_the_internal_shape(self):
        """Everything downstream keeps consuming one shape, whatever the schema."""
        out = validate_release_manifest(_manifest(), '1.8.0')
        self.assertTrue(out['inline_safe'])
        self.assertEqual(out['migration_policy'], 'backward_compatible')
        self.assertEqual(out['minimum_updater_schema'], 1)

    def test_baked_image_becomes_the_inline_floor(self):
        out = validate_release_manifest(_manifest(), '1.8.0')
        self.assertEqual(out['image_baseline'], '1.7.0')

    def test_a_release_with_no_floor_carries_none(self):
        out = validate_release_manifest(
            _manifest(requires={'updater_schema': '>=1'}), '1.8.0')
        self.assertNotIn('image_baseline', out)

    def test_required_services_survive_normalisation(self):
        """The gap schema 1 had no way to state: Composer is a hard requirement
        from 1.8.0 and the manifest could not say so."""
        out = validate_release_manifest(_manifest(), '1.8.0')
        self.assertEqual(out['required_services'], {'composer': '>=1.3.8'})

    def test_rollback_incompatible_maps_to_the_image_rebuild_policy(self):
        out = validate_release_manifest(
            _manifest(migrations__rollback_compatible=False), '1.8.0')
        self.assertEqual(out['migration_policy'], 'image_rebuild')

    def test_a_v1_manifest_still_validates_unchanged(self):
        v1 = {
            'schema_version': 1, 'version': '1.8.0', 'inline_safe': True,
            'minimum_updater_schema': 1, 'migration_policy': 'backward_compatible',
            'summary': 'x', 'release_url': 'https://github.com/debeski/django-lux/releases/tag/v1.8.0',
        }
        self.assertTrue(validate_release_manifest(v1, '1.8.0')['inline_safe'])


class StackSchemaRequirementTests(SimpleTestCase):
    """`requires.stack_schema`: a release that needs regenerated stack files (1.16's
    `worker` service) is never installed inline onto an older stack."""

    def test_it_normalises_to_an_integer_floor(self):
        out = validate_release_manifest(
            _manifest(requires={**V2['requires'], 'stack_schema': '>=5'}), '1.8.0')
        self.assertEqual(out['minimum_stack_schema'], 5)
        self.assertIn('stack_schema', KNOWN_REQUIREMENT_KEYS)

    def test_a_manifest_without_it_carries_no_floor(self):
        self.assertNotIn('minimum_stack_schema', validate_release_manifest(_manifest(), '1.8.0'))

    def test_a_malformed_floor_is_refused(self):
        with self.assertRaises(UpdaterError):
            validate_release_manifest(
                _manifest(requires={**V2['requires'], 'stack_schema': '>=five'}), '1.8.0')

    def test_the_deployment_stamp_is_read_from_the_environment(self):
        import os
        from unittest import mock

        from dlux.updater.manifest import deployment_stack_schema

        with mock.patch.dict(os.environ, {'DLUX_STACK_SCHEMA': '4'}):
            self.assertEqual(deployment_stack_schema(), 4)
        with mock.patch.dict(os.environ, {'DLUX_STACK_SCHEMA': ''}):
            self.assertIsNone(deployment_stack_schema())


class InlineAdmissionTests(SimpleTestCase):
    def test_the_author_cannot_wave_through_a_destructive_migration(self):
        """`install.inline` is a permission, not an override.

        Both statements must agree: the author allows it AND the migrations are
        actually harmless. This is the whole reason schema 2 records the effect
        rather than trusting a single boolean.
        """
        out = validate_release_manifest(
            _manifest(migrations__effect='destructive'), '1.8.0')
        self.assertFalse(out['inline_safe'])

    def test_forbidding_inline_wins_over_harmless_migrations(self):
        out = validate_release_manifest(_manifest(install={'inline': 'forbidden'}), '1.8.0')
        self.assertFalse(
            out['inline_safe'],
            'a dependency-driven block must survive harmless migrations',
        )

    def test_every_safe_effect_is_a_real_effect(self):
        self.assertTrue(SAFE_INLINE_EFFECTS.issubset(set(MIGRATION_EFFECTS)))

    def test_the_dangerous_effects_are_not_inline(self):
        for effect in set(MIGRATION_EFFECTS) - SAFE_INLINE_EFFECTS:
            with self.subTest(effect=effect):
                out = validate_release_manifest(_manifest(migrations__effect=effect), '1.8.0')
                self.assertFalse(out['inline_safe'])


class FailClosedTests(SimpleTestCase):
    """A manifest outlives the updaters that read it."""

    def test_an_unknown_requirement_is_refused_not_ignored(self):
        """The rule that makes `requires` safely extensible forever.

        A later schema adding `postgres` must make OLDER updaters refuse, not
        silently install while ignoring a constraint they cannot evaluate.
        """
        with self.assertRaises(UpdaterError):
            validate_release_manifest(
                _manifest(requires={**V2['requires'], 'postgres': '>=14'}), '1.8.0')

    def test_an_unknown_migration_effect_is_refused(self):
        with self.assertRaises(UpdaterError):
            validate_release_manifest(
                _manifest(migrations__effect='partitioned_rewrite'), '1.8.0')

    def test_an_unknown_install_mode_is_refused(self):
        with self.assertRaises(UpdaterError):
            validate_release_manifest(_manifest(install={'inline': 'maybe'}), '1.8.0')

    def test_rollback_compatible_must_be_stated_explicitly(self):
        """Defaulting it either way guesses at the operator's safety net."""
        migrations = {'effect': 'additive', 'downtime': 'none'}
        with self.assertRaises(UpdaterError):
            validate_release_manifest(_manifest(migrations=migrations), '1.8.0')

    def test_a_future_schema_is_refused(self):
        with self.assertRaises(UpdaterError):
            validate_release_manifest(_manifest(schema_version=3), '1.8.0')

    def test_python_and_dependencies_are_not_manifest_concerns(self):
        """The wheel declares them in Requires-Python/Requires-Dist and pip
        enforces them; a second copy here could only ever disagree."""
        self.assertNotIn('python', KNOWN_REQUIREMENT_KEYS)
        self.assertNotIn('dependencies', KNOWN_REQUIREMENT_KEYS)


class ImageBaselineAutomationTests(SimpleTestCase):
    """The floor is derived from published history, not carried by hand.

    RELEASING.md made it an authoring convention — "carry image_baseline on every
    subsequent manifest until the next image-required release". It was never
    followed: v1.2.7 shipped image_rebuild and every release from v1.3.0 to
    v1.7.1 omitted the floor, so a box on a pre-1.2.7 image could be offered a
    later inline-safe release and skip the rebuild. Deriving it closes that.
    """

    def test_the_shipped_manifest_declares_the_computed_floor(self):
        import json
        from pathlib import Path
        import dlux
        from dlux.updater.release_check import validate_image_baseline

        manifest = json.loads(
            (Path(dlux.__file__).parent / 'release-manifest.json').read_text(encoding='utf-8')
        )
        self.assertEqual(
            validate_image_baseline(manifest), [],
            'the release manifest floor disagrees with published history',
        )

    def test_a_v1_manifest_forbidding_inline_is_recognised(self):
        from dlux.updater.release_check import _forbids_inline
        self.assertTrue(_forbids_inline({'schema_version': 1, 'inline_safe': False}))
        self.assertFalse(_forbids_inline({'schema_version': 1, 'inline_safe': True}))

    def test_a_v2_manifest_forbidding_inline_is_recognised(self):
        from dlux.updater.release_check import _forbids_inline
        self.assertTrue(
            _forbids_inline({'schema_version': 2, 'install': {'inline': 'forbidden'}}))
        self.assertFalse(
            _forbids_inline({'schema_version': 2, 'install': {'inline': 'allowed'}}))

    def test_a_floor_below_the_computed_one_is_refused(self):
        from dlux.updater.release_check import expected_image_baseline, validate_image_baseline
        expected = expected_image_baseline()
        if not expected:
            self.skipTest('no outstanding image dependency in this history')
        errors = validate_image_baseline(
            {'schema_version': 2, 'requires': {'baked_image': '>=0.0.1'}})
        self.assertTrue(errors, 'a floor below the computed one must be refused')


class DisplayLimitGateTests(SimpleTestCase):
    """Release notes the Updates card would cut fail the release, not the reader.

    `bounded_highlights()` trims published notes silently, which is right at
    runtime. At release time the trim hid four highlights cut mid-word in the
    first 1.15.4b2 manifest; only the bare check's JSON output showed it.
    """

    def _display(self, **display):
        return _manifest(display={**V2['display'], **display})

    def test_the_shipped_manifest_fits_the_updates_card(self):
        import json
        from pathlib import Path
        import dlux
        from dlux.updater.release_check import validate_display_limits

        manifest = json.loads(
            (Path(dlux.__file__).parent / 'release-manifest.json').read_text(encoding='utf-8')
        )
        self.assertEqual(validate_display_limits(manifest), [])

    def test_the_shipped_notes_talk_about_the_screen(self):
        """The card is read by the site's people; what a developer needs is in the changelog."""
        import json
        import re
        from pathlib import Path
        import dlux

        display = json.loads(
            (Path(dlux.__file__).parent / 'release-manifest.json').read_text(encoding='utf-8')
        )['display']
        developer = re.compile(
            r'`|\w_\w|\b(?:Django|Python|Composer|ScanLink) \d|\b(?:migrations?|inline|schema|pairs? with|API|CSS|CSP|btn-\w+)\b', re.I)
        found = {text: developer.search(text)[0]
                 for text in (display['summary'], *display['highlights']) if developer.search(text)}
        self.assertEqual(found, {})

    def test_a_highlight_over_the_limit_is_refused(self):
        from dlux.updater.manifest import HIGHLIGHT_LENGTH
        from dlux.updater.release_check import validate_display_limits

        fits = 'x' * HIGHLIGHT_LENGTH
        self.assertEqual(validate_display_limits(self._display(highlights=[f'  {fits}\n'])), [])
        errors = validate_display_limits(self._display(highlights=['short', fits + 'y']))
        self.assertEqual(len(errors), 1)
        self.assertIn('display.highlights[1]', errors[0])
        self.assertIn(f'{HIGHLIGHT_LENGTH + 1} characters', errors[0])

    def test_more_highlights_than_the_card_shows_are_refused(self):
        from dlux.updater.manifest import HIGHLIGHTS_LIMIT
        from dlux.updater.release_check import validate_display_limits

        self.assertEqual(
            validate_display_limits(self._display(highlights=['x'] * HIGHLIGHTS_LIMIT)), [])
        errors = validate_display_limits(self._display(highlights=['x'] * (HIGHLIGHTS_LIMIT + 1)))
        self.assertEqual(len(errors), 1)
        self.assertIn(f'{HIGHLIGHTS_LIMIT + 1} entries', errors[0])

    def test_a_summary_over_the_limit_is_refused(self):
        from dlux.updater.manifest import SUMMARY_LIMIT
        from dlux.updater.release_check import validate_display_limits

        self.assertEqual(validate_display_limits(self._display(summary='s' * SUMMARY_LIMIT)), [])
        errors = validate_display_limits(self._display(summary='s' * (SUMMARY_LIMIT + 1)))
        self.assertEqual(len(errors), 1)
        self.assertIn('display.summary', errors[0])

    def test_a_highlight_that_is_not_text_is_refused(self):
        from dlux.updater.release_check import validate_display_limits

        errors = validate_display_limits(self._display(highlights=['One.', 7]))
        self.assertEqual(errors, ['display.highlights[1] must be text.'])

    def test_a_v1_manifest_is_checked_at_the_top_level(self):
        from dlux.updater.manifest import HIGHLIGHT_LENGTH
        from dlux.updater.release_check import validate_display_limits

        errors = validate_display_limits(
            {'schema_version': 1, 'summary': 'x', 'highlights': ['x' * (HIGHLIGHT_LENGTH + 1)]})
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith('highlights[0] '))

    def test_the_runtime_guard_still_trims_instead_of_refusing(self):
        """A deployment reading notes keeps the old behaviour: shorten, never refuse."""
        from dlux.updater.manifest import HIGHLIGHT_LENGTH, HIGHLIGHTS_LIMIT

        out = validate_release_manifest(
            self._display(highlights=['x' * 400] * (HIGHLIGHTS_LIMIT + 4)), '1.8.0')
        self.assertEqual(len(out['highlights']), HIGHLIGHTS_LIMIT)
        self.assertTrue(all(len(item) == HIGHLIGHT_LENGTH for item in out['highlights']))

    def test_every_release_check_form_fails_before_anything_else_runs(self):
        import contextlib
        import io
        from unittest import mock
        from dlux.updater import release_check
        from dlux.updater.manifest import HIGHLIGHT_LENGTH

        raw = release_check._local_manifest()
        raw['display'] = {**raw['display'], 'highlights': ['x' * (HIGHLIGHT_LENGTH + 1)]}
        for argv in ([], ['--base-tag', 'v0.0.1'], ['--classify']):
            with self.subTest(argv=argv):
                stderr = io.StringIO()
                with (
                    mock.patch.object(release_check, '_local_manifest', return_value=raw),
                    mock.patch.object(
                        release_check.subprocess, 'run',
                        side_effect=AssertionError('the gate must refuse before git runs'),
                    ),
                    contextlib.redirect_stderr(stderr),
                ):
                    self.assertEqual(release_check.main(argv), 1)
                self.assertIn('::error::display.highlights[0]', stderr.getvalue())
