"""Migration 0039 lets the release before it go on writing: its rows do not name the new columns."""

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.operations import AddField
from django.test import TestCase

from dlux.models import Profile, SystemSettings

NEW = {'dlux_profile': {'tagline', 'pins'}, 'dlux_systemsettings': {'options_style_rev'}}


class OptionsColumnsTests(TestCase):
    def insert_as_before(self, row):
        """Insert ``row`` anew, naming only the columns that the release before knows."""
        meta = row._meta
        fields = [field for field in meta.concrete_fields if field.column not in NEW[meta.db_table]]
        self.assertEqual(len(fields), len(meta.concrete_fields) - len(NEW[meta.db_table]))
        values = [field.get_db_prep_save(getattr(row, field.attname), connection) for field in fields]
        with connection.cursor() as cursor:
            cursor.execute(f'DELETE FROM {meta.db_table} WHERE id = %s', [row.pk])
            cursor.execute(
                f"INSERT INTO {meta.db_table} ({', '.join(connection.ops.quote_name(field.column) for field in fields)}) "
                f"VALUES ({', '.join(['%s'] * len(fields))})", values)
        return type(row)._base_manager.get(pk=row.pk)

    def test_a_profile_without_the_new_columns(self):
        user = get_user_model().objects.create_user('ada', password='pw-for-tests-only')
        profile = self.insert_as_before(user.profile)
        self.assertEqual((profile.user_id, profile.tagline, profile.pins), (user.pk, '', None))

    def test_settings_without_the_new_column(self):
        row = self.insert_as_before(SystemSettings.load())
        self.assertEqual(row.options_style_rev, 0)

    def test_the_migration_only_adds_columns_the_database_can_fill(self):
        migration = MigrationLoader(None).get_migration('dlux', '0039_options_columns')
        self.assertEqual(
            {(f'dlux_{op.model_name}', op.name) for op in migration.operations},
            {(table, name) for table, names in NEW.items() for name in names})
        for operation in migration.operations:
            self.assertIsInstance(operation, AddField)
            self.assertTrue(operation.field.null or operation.field.has_db_default(), operation.name)

    def test_what_is_stored_comes_back(self):
        profile = get_user_model().objects.create_user('lin', password='pw-for-tests-only').profile
        profile.tagline, profile.pins = 'مرحبا', ['card:theme', 'step:layout']
        profile.save(update_fields=['tagline', 'pins'])
        self.assertEqual(Profile.objects.values_list('tagline', 'pins').get(pk=profile.pk), ('مرحبا', ['card:theme', 'step:layout']))
