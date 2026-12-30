from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('dlux', '0039_options_columns')]

    operations = [
        migrations.AddField(
            model_name='systemsettings',
            name='bottom_bar_config',
            field=models.JSONField(blank=True, db_default={}, default=dict, verbose_name='Bottom Bar Configuration'),
        ),
    ]
